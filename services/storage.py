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
from services.search_index import (
    delete_doc_from_index,
    query_docs_meta,
    upsert_doc_in_index,
)


def _doc_path(doc_id: str, base_dir: Path | None = None) -> Path:
    target_dir = base_dir or IMPORTS_DIR
    safe_id = "".join(c for c in doc_id if c.isalnum() or c in ("-", "_"))
    if not safe_id:
        raise ValueError("Ungültige Dokument-ID")
    return target_dir / f"{safe_id}.json"


def save_import(doc: MorgeninfoDocument, base_dir: Path | None = None) -> Path:
    """Speichert ein MorgeninfoDocument als formatierte JSON-Datei und aktualisiert den Suchindex."""
    target_dir = base_dir or IMPORTS_DIR
    target_dir.mkdir(parents=True, exist_ok=True)
    path = _doc_path(doc.id, target_dir)
    path.write_text(doc.model_dump_json(indent=2), encoding="utf-8")
    try:
        upsert_doc_in_index(doc, path.stat().st_mtime_ns, base_dir=target_dir)
    except Exception:
        pass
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
    """Listet alle gespeicherten Importe blitzschnell aus dem SQLite-Metadatenindex."""
    return query_docs_meta(base_dir=base_dir)


def delete_import(doc_id: str, base_dir: Path | None = None) -> bool:
    """Löscht ein gespeichertes JSON-Dokument und entfernt es aus dem Suchindex."""
    path = _doc_path(doc_id, base_dir)
    if path.exists():
        path.unlink()
        try:
            delete_doc_from_index(doc_id, base_dir=base_dir)
        except Exception:
            pass
        return True
    return False
