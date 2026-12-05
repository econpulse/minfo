"""
JSON-Persistenz für importierte LUKB-Morgeninfo-Dokumente (Phase 1 ohne Datenbank).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from config import IMPORTS_DIR
from schemas.morgeninfo import MorgeninfoDocument
from services.pdf_importer import extract_author_from_paragraphs


def _doc_path(doc_id: str, base_dir: Path | None = None) -> Path:
    target_dir = base_dir or IMPORTS_DIR
    safe_id = "".join(c for c in doc_id if c.isalnum() or c in ("-", "_"))
    if not safe_id:
        raise ValueError("Ungültige Dokument-ID")
    return target_dir / f"{safe_id}.json"


def save_import(doc: MorgeninfoDocument, base_dir: Path | None = None) -> Path:
    """Speichert ein MorgeninfoDocument als formatierte JSON-Datei."""
    target_dir = base_dir or IMPORTS_DIR
    target_dir.mkdir(parents=True, exist_ok=True)
    path = _doc_path(doc.id, target_dir)
    path.write_text(doc.model_dump_json(indent=2), encoding="utf-8")
    return path


def load_import(doc_id: str, base_dir: Path | None = None) -> MorgeninfoDocument:
    """Lädt und validiert ein gespeichertes MorgeninfoDocument."""
    path = _doc_path(doc_id, base_dir)
    if not path.exists():
        raise FileNotFoundError(f"Import '{doc_id}' nicht gefunden")
    doc = MorgeninfoDocument.model_validate_json(path.read_text(encoding="utf-8"))
    for comp in doc.part2_companies:
        if not comp.author:
            comp.author = extract_author_from_paragraphs(comp.paragraphs)
    for macro in doc.part3_macro_news:
        if not macro.author:
            macro.author = extract_author_from_paragraphs(macro.paragraphs)
    return doc


def list_imports(base_dir: Path | None = None) -> list[dict[str, Any]]:
    """Listet alle gespeicherten Importe (sortiert nach Publikationsdatum & Importzeit absteigend)."""
    target_dir = base_dir or IMPORTS_DIR
    if not target_dir.exists():
        return []

    items: list[dict[str, Any]] = []
    for json_file in target_dir.glob("*.json"):
        try:
            raw = json.loads(json_file.read_text(encoding="utf-8"))
            source = raw.get("source") or {}
            items.append(
                {
                    "id": str(raw.get("id") or json_file.stem),
                    "filename": str(source.get("filename") or json_file.name),
                    "publication_date": str(source.get("publication_date") or ""),
                    "pdf_created_at": str(source.get("pdf_created_at") or ""),
                    "imported_at": str(source.get("imported_at") or ""),
                    "company_count": len(raw.get("part2_companies") or []),
                    "macro_count": len(raw.get("part3_macro_news") or []),
                }
            )
        except Exception:
            continue

    items.sort(
        key=lambda item: (item["publication_date"], item["imported_at"], item["id"]),
        reverse=True,
    )
    return items


def delete_import(doc_id: str, base_dir: Path | None = None) -> bool:
    """Löscht ein gespeichertes JSON-Dokument."""
    path = _doc_path(doc_id, base_dir)
    if path.exists():
        path.unlink()
        return True
    return False
