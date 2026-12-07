"""
ZIP-Backup & Wiederherstellung für LUKB-Morgeninfo.
Sichert `data/imports/*.json`, `assets/macro_charts/*` und `assets/logos/*`
und baut beim Wiederherstellen den SQLite-Suchindex konsistent neu auf.
"""

from __future__ import annotations

import io
import json
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Literal

from config import ASSETS_DIR, IMPORTS_DIR
from schemas.morgeninfo import MorgeninfoDocument
from services.author_mapping import (
    AuthorMappingEntry,
    _author_mapping_file_path,
    load_author_mappings,
    save_author_mappings,
)
from services.company_mapping import _mapping_file_path, load_mappings, save_mappings, CompanyMappingEntry
from services.renderer import invalidate_assets_cache
from services.search_index import sync_index


def _iter_files(directory: Path) -> list[Path]:
    if not directory.exists():
        return []
    return sorted(p for p in directory.rglob("*") if p.is_file())


def export_backup_zip(
    *,
    imports_dir: Path | None = None,
    assets_dir: Path | None = None,
) -> bytes:
    """Exportiert alle importierten JSONs, Makro-Charts und Logos als ZIP-Bytes."""
    target_imports = (imports_dir or IMPORTS_DIR).resolve()
    target_assets = (assets_dir or ASSETS_DIR).resolve()
    macro_dir = target_assets / "macro_charts"
    logos_dir = target_assets / "logos"

    import_files = sorted(target_imports.glob("*.json")) if target_imports.exists() else []
    macro_files = _iter_files(macro_dir)
    logo_files = _iter_files(logos_dir)

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        manifest = {
            "schema_version": "1.0",
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "imports_count": len(import_files),
            "macro_charts_count": len(macro_files),
            "logos_count": len(logo_files),
        }
        zf.writestr("manifest.json", json.dumps(manifest, indent=2))

        for jf in import_files:
            zf.write(jf, arcname=f"imports/{jf.name}")

        for mf in macro_files:
            rel = mf.relative_to(macro_dir).as_posix()
            zf.write(mf, arcname=f"assets/macro_charts/{rel}")

        for lf in logo_files:
            rel = lf.relative_to(logos_dir).as_posix()
            zf.write(lf, arcname=f"assets/logos/{rel}")

        mapping_file = _mapping_file_path(target_imports)
        if mapping_file.exists():
            zf.write(mapping_file, arcname="company_mappings.json")

        author_mapping_file = _author_mapping_file_path(target_imports)
        if author_mapping_file.exists():
            zf.write(author_mapping_file, arcname="author_mappings.json")

    return buf.getvalue()


def _safe_rel_path(raw_name: str, prefix: str) -> Path | None:
    if not raw_name.startswith(prefix):
        return None
    sub = raw_name[len(prefix) :]
    if not sub or sub.endswith("/"):
        return None
    pure = PurePosixPath(sub)
    if pure.is_absolute() or ".." in pure.parts:
        return None
    return Path(*pure.parts)


def import_backup_zip(
    zip_bytes: bytes,
    *,
    mode: Literal["merge", "replace"] = "merge",
    imports_dir: Path | None = None,
    assets_dir: Path | None = None,
) -> dict[str, int]:
    """
    Stellt ein Backup-ZIP wieder her und synchronisiert den SQLite-Suchindex.
    - `merge`: bestehende Dateien bleiben erhalten, gleiche IDs/Assets werden aktualisiert.
    - `replace`: bestehende JSONs in `imports_dir` werden vorab entfernt.
    """
    target_imports = (imports_dir or IMPORTS_DIR).resolve()
    target_assets = (assets_dir or ASSETS_DIR).resolve()
    macro_dir = target_assets / "macro_charts"
    logos_dir = target_assets / "logos"

    target_imports.mkdir(parents=True, exist_ok=True)
    macro_dir.mkdir(parents=True, exist_ok=True)
    logos_dir.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(io.BytesIO(zip_bytes), mode="r") as zf:
        infos = [info for info in zf.infolist() if not info.is_dir()]

        staged_imports: list[tuple[str, bytes]] = []
        staged_macros: list[tuple[Path, bytes]] = []
        staged_logos: list[tuple[Path, bytes]] = []
        staged_mappings: list[CompanyMappingEntry] | None = None
        staged_author_mappings: list[AuthorMappingEntry] | None = None
        skipped = 0

        for info in infos:
            name = info.filename.replace("\\", "/")
            if name == "manifest.json":
                continue

            if name == "company_mappings.json":
                try:
                    raw_m = json.loads(zf.read(info).decode("utf-8"))
                    if isinstance(raw_m, list):
                        staged_mappings = [CompanyMappingEntry.model_validate(item) for item in raw_m]
                except Exception:
                    skipped += 1
                continue

            if name == "author_mappings.json":
                try:
                    raw_am = json.loads(zf.read(info).decode("utf-8"))
                    if isinstance(raw_am, list):
                        staged_author_mappings = [AuthorMappingEntry.model_validate(item) for item in raw_am]
                except Exception:
                    skipped += 1
                continue

            rel_imp = _safe_rel_path(name, "imports/")
            if rel_imp is not None and len(rel_imp.parts) == 1 and rel_imp.suffix.lower() == ".json":
                raw = zf.read(info)
                try:
                    doc = MorgeninfoDocument.model_validate_json(raw.decode("utf-8"))
                    safe_id = "".join(c for c in doc.id if c.isalnum() or c in ("-", "_"))
                    if not safe_id:
                        skipped += 1
                        continue
                    staged_imports.append((f"{safe_id}.json", doc.model_dump_json(indent=2).encode("utf-8")))
                except Exception:
                    skipped += 1
                continue

            rel_macro = _safe_rel_path(name, "assets/macro_charts/")
            if rel_macro is not None:
                staged_macros.append((rel_macro, zf.read(info)))
                continue

            rel_logo = _safe_rel_path(name, "assets/logos/")
            if rel_logo is not None:
                staged_logos.append((rel_logo, zf.read(info)))
                continue

            skipped += 1

        if mode == "replace":
            for old_json in target_imports.glob("*.json"):
                try:
                    old_json.unlink()
                except OSError:
                    pass

        for fname, content in staged_imports:
            (target_imports / fname).write_bytes(content)

        for rel_path, content in staged_macros:
            dest = (macro_dir / rel_path).resolve()
            if macro_dir in dest.parents:
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(content)

        for rel_path, content in staged_logos:
            dest = (logos_dir / rel_path).resolve()
            if logos_dir in dest.parents:
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(content)

        if staged_mappings is not None:
            if mode == "replace":
                save_mappings(staged_mappings, base_dir=target_imports)
            else:
                existing_maps = {m.id: m for m in load_mappings(base_dir=target_imports)}
                for m in staged_mappings:
                    existing_maps[m.id] = m
                save_mappings(list(existing_maps.values()), base_dir=target_imports)

        if staged_author_mappings is not None:
            if mode == "replace":
                save_author_mappings(staged_author_mappings, base_dir=target_imports)
            else:
                existing_amaps = {m.id: m for m in load_author_mappings(base_dir=target_imports)}
                for m in staged_author_mappings:
                    existing_amaps[m.id] = m
                save_author_mappings(list(existing_amaps.values()), base_dir=target_imports)

    sync_index(target_imports, force=True)
    invalidate_assets_cache()

    return {
        "imports": len(staged_imports),
        "macro_charts": len(staged_macros),
        "logos": len(staged_logos),
        "skipped": skipped,
    }
