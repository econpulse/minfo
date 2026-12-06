"""
Unternehmens- & ISIN-Mapping für LUKB-Morgeninfo.
Verknüpft unterschiedliche ISINs (z. B. nach Aktiensplit, Spin-off, Domizilwechsel)
sowie historische Namensänderungen (mit oder ohne ISIN-Wechsel) auf ein kanonisches Unternehmen.
"""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Iterable

from pydantic import BaseModel, Field

from config import DATA_DIR, IMPORTS_DIR


class CompanyMappingEntry(BaseModel):
    """Einzelne kanonische Unternehmens-Zuordnung."""

    id: str = Field(..., description="Stabile Mapping-ID")
    canonical_name: str = Field(..., description="Aktueller/kanonischer Unternehmensname")
    primary_isin: str = Field(default="", description="Aktuelle/führende ISIN")
    isins: list[str] = Field(default_factory=list, description="Alle verknüpften ISINs (inkl. historischer)")
    aliases: list[str] = Field(default_factory=list, description="Historische/abweichende Unternehmensnamen")
    note: str = Field(default="", description="Optionale Notiz (z. B. Aktiensplit 2026)")


def _mapping_file_path(base_dir: Path | None = None) -> Path:
    target = (base_dir or IMPORTS_DIR).resolve()
    if target == IMPORTS_DIR.resolve():
        return (DATA_DIR / "company_mappings.json").resolve()
    return (target / "company_mappings.json").resolve()


def _normalize_isins(primary_isin: str, isins: Iterable[str]) -> tuple[str, list[str]]:
    prim = (primary_isin or "").strip().upper()
    seen: set[str] = set()
    out: list[str] = []
    for raw in [prim, *list(isins)]:
        val = (raw or "").strip().upper()
        if val and val not in seen:
            seen.add(val)
            out.append(val)
    if not prim and out:
        prim = out[0]
    return prim, out


def _normalize_aliases(canonical_name: str, aliases: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    canon_low = (canonical_name or "").strip().lower()
    if canon_low:
        seen.add(canon_low)
    for raw in aliases:
        val = " ".join((raw or "").split()).strip()
        if val and val.lower() not in seen:
            seen.add(val.lower())
            out.append(val)
    return out


def load_mappings(base_dir: Path | None = None) -> list[CompanyMappingEntry]:
    """Lädt alle gespeicherten Unternehmens-/ISIN-Mappings."""
    path = _mapping_file_path(base_dir)
    if not path.exists():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return []
    if not isinstance(raw, list):
        return []
    entries: list[CompanyMappingEntry] = []
    for item in raw:
        try:
            entries.append(CompanyMappingEntry.model_validate(item))
        except Exception:
            continue
    return entries


def save_mappings(entries: list[CompanyMappingEntry], base_dir: Path | None = None) -> Path:
    """Speichert die Mapping-Liste formatiert auf Disk."""
    path = _mapping_file_path(base_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = [e.model_dump() for e in entries]
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return path


def upsert_mapping(
    *,
    canonical_name: str,
    primary_isin: str = "",
    isins: Iterable[str] = (),
    aliases: Iterable[str] = (),
    note: str = "",
    mapping_id: str | None = None,
    base_dir: Path | None = None,
) -> CompanyMappingEntry:
    """Erstellt oder aktualisiert ein Unternehmens-/ISIN-Mapping."""
    clean_name = " ".join((canonical_name or "").split()).strip()
    if not clean_name:
        raise ValueError("Kanonischer Unternehmensname darf nicht leer sein.")
    prim, norm_isins = _normalize_isins(primary_isin, isins)
    norm_aliases = _normalize_aliases(clean_name, aliases)
    clean_note = (note or "").strip()

    entries = load_mappings(base_dir=base_dir)
    target_id = (mapping_id or "").strip() or f"map_{uuid.uuid4().hex[:8]}"
    new_entry = CompanyMappingEntry(
        id=target_id,
        canonical_name=clean_name,
        primary_isin=prim,
        isins=norm_isins,
        aliases=norm_aliases,
        note=clean_note,
    )

    updated = False
    for idx, existing in enumerate(entries):
        if existing.id == target_id:
            entries[idx] = new_entry
            updated = True
            break
    if not updated:
        entries.append(new_entry)

    save_mappings(entries, base_dir=base_dir)
    return new_entry


def delete_mapping(mapping_id: str, base_dir: Path | None = None) -> bool:
    """Löscht ein Mapping anhand seiner ID."""
    entries = load_mappings(base_dir=base_dir)
    filtered = [e for e in entries if e.id != mapping_id]
    if len(filtered) == len(entries):
        return False
    save_mappings(filtered, base_dir=base_dir)
    return True


def _find_matching_entry(
    isin: str,
    company_name: str,
    entries: list[CompanyMappingEntry],
) -> CompanyMappingEntry | None:
    clean_isin = (isin or "").strip().upper()
    clean_name_low = " ".join((company_name or "").split()).strip().lower()

    if clean_isin:
        for entry in entries:
            if clean_isin == entry.primary_isin.upper() or clean_isin in {i.upper() for i in entry.isins}:
                return entry

    if clean_name_low:
        for entry in entries:
            if clean_name_low == entry.canonical_name.strip().lower():
                return entry
            if clean_name_low in {a.strip().lower() for a in entry.aliases}:
                return entry

    return None


def resolve_canonical_company(
    isin: str,
    company_name: str,
    *,
    mappings: list[CompanyMappingEntry] | None = None,
    base_dir: Path | None = None,
) -> tuple[str, str, str]:
    """
    Löst `(isin, company_name)` auf `(canonical_key, canonical_name, primary_isin)` auf.
    Ohne passendes Mapping wird `(isin or name.lower(), name or isin, isin)` zurückgegeben.
    """
    clean_isin = (isin or "").strip().upper()
    clean_name = " ".join((company_name or "").split()).strip()
    entries = mappings if mappings is not None else load_mappings(base_dir=base_dir)

    entry = _find_matching_entry(clean_isin, clean_name, entries)
    if entry is None:
        key = clean_isin if clean_isin else clean_name.lower()
        return key, (clean_name or clean_isin), clean_isin

    prim_isin = entry.primary_isin.strip().upper() or (entry.isins[0].upper() if entry.isins else clean_isin)
    canon_name = entry.canonical_name.strip() or clean_name or prim_isin
    canon_key = prim_isin if prim_isin else canon_name.lower()
    return canon_key, canon_name, prim_isin


def get_linked_isins(
    isin: str,
    company_name: str = "",
    *,
    mappings: list[CompanyMappingEntry] | None = None,
    base_dir: Path | None = None,
) -> list[str]:
    """Gibt alle verknüpften ISINs (primäre ISIN zuerst) für Zeitreihen-/Logo-Fallbacks zurück."""
    clean_isin = (isin or "").strip().upper()
    entries = mappings if mappings is not None else load_mappings(base_dir=base_dir)
    entry = _find_matching_entry(clean_isin, company_name, entries)
    if entry is None:
        return [clean_isin] if clean_isin else []

    ordered: list[str] = []
    seen: set[str] = set()
    for cand in [entry.primary_isin, clean_isin, *entry.isins]:
        val = (cand or "").strip().upper()
        if val and val not in seen:
            seen.add(val)
            ordered.append(val)
    return ordered


def find_mapping_candidates(base_dir: Path | None = None) -> list[dict[str, object]]:
    """
    Analysiert `blocks_meta` (`block_json`) auf ungemappte Inkonsistenzen:
    1. Gleicher Unternehmensname mit unterschiedlichen ISINs (`same_name_diff_isin`)
    2. Gleiche ISIN mit unterschiedlichen Unternehmensnamen (`same_isin_diff_name`)
    Bereits über `company_mappings.json` zusammengeführte Gruppen werden ausgeblendet.
    """
    from collections import defaultdict
    from services.search_index import _DB_LOCK, _connect, sync_index

    db_path = sync_index(base_dir)
    with _DB_LOCK:
        conn = _connect(db_path)
        try:
            rows = conn.execute(
                """
                SELECT publication_date, block_json
                FROM blocks_meta
                WHERE kind = 'company'
                ORDER BY publication_date DESC, doc_id DESC, block_order ASC
                """
            ).fetchall()
        finally:
            conn.close()

    by_name: dict[str, dict[str, object]] = defaultdict(lambda: {"names": [], "isins": [], "latest_isin": "", "latest_name": ""})
    by_isin: dict[str, dict[str, object]] = defaultdict(lambda: {"names": [], "latest_name": ""})

    for r in rows:
        try:
            payload = json.loads(r["block_json"])
        except Exception:
            continue
        raw_name = " ".join(str(payload.get("company_name") or "").split()).strip()
        raw_isin = str(payload.get("isin") or "").strip().upper()

        if raw_name and raw_isin:
            name_key = raw_name.lower()
            rec_n = by_name[name_key]
            if not rec_n["latest_name"]:
                rec_n["latest_name"] = raw_name
            if not rec_n["latest_isin"]:
                rec_n["latest_isin"] = raw_isin
            if raw_name not in rec_n["names"]:
                rec_n["names"].append(raw_name)
            if raw_isin not in rec_n["isins"]:
                rec_n["isins"].append(raw_isin)

            rec_i = by_isin[raw_isin]
            if not rec_i["latest_name"]:
                rec_i["latest_name"] = raw_name
            if raw_name not in rec_i["names"]:
                rec_i["names"].append(raw_name)

    mappings = load_mappings(base_dir=base_dir)
    candidates: list[dict[str, object]] = []

    for _, rec in by_name.items():
        isins_list: list[str] = rec["isins"]  # type: ignore[assignment]
        if len(isins_list) < 2:
            continue
        resolved_keys = {
            resolve_canonical_company(isin_v, str(rec["latest_name"]), mappings=mappings)[0]
            for isin_v in isins_list
        }
        if len(resolved_keys) <= 1:
            continue
        canon_name = str(rec["latest_name"])
        prim_isin = str(rec["latest_isin"])
        candidates.append(
            {
                "kind": "same_name_diff_isin",
                "kind_label": "Gleicher Name, verschiedene ISINs",
                "canonical_name": canon_name,
                "primary_isin": prim_isin,
                "isins": isins_list,
                "names": rec["names"],
                "aliases": [],
            }
        )

    for isin_val, rec in by_isin.items():
        names_list: list[str] = rec["names"]  # type: ignore[assignment]
        if len(names_list) < 2:
            continue
        # Prüfen, ob schon explizit ein Mapping existiert, das diese Namen abdeckt
        existing_entry = _find_matching_entry(isin_val, str(rec["latest_name"]), mappings)
        if existing_entry is not None:
            covered = {existing_entry.canonical_name.lower(), *(a.lower() for a in existing_entry.aliases)}
            if all(n.lower() in covered for n in names_list):
                continue
        canon_name = str(rec["latest_name"])
        aliases = [n for n in names_list if n.lower() != canon_name.lower()]
        candidates.append(
            {
                "kind": "same_isin_diff_name",
                "kind_label": "Gleiche ISIN, verschiedene Namen",
                "canonical_name": canon_name,
                "primary_isin": isin_val,
                "isins": [isin_val],
                "names": names_list,
                "aliases": aliases,
            }
        )

    return candidates
