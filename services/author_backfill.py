"""
Service zum Ermitteln und Nachtragen fehlender Autoren in importierten Morgeninfo-JSONs.
"""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path
from typing import Any

from services.search_index import (
    query_authors,
    query_missing_author_blocks,
    query_top_author_by_company,
    query_top_macro_author,
)
from services.storage import load_import, save_import


def get_missing_authors_overview(base_dir: Path | None = None) -> dict[str, Any]:
    """
    Liefert alle Artikel ohne Autor getrennt nach Unternehmen (Teil 2) und Fokus & Makro (Teil 3),
    inklusive smarter Autoren-Vorschläge und der vollständigen Autoren-Auswahlliste.
    """
    missing = query_missing_author_blocks(base_dir=base_dir)
    top_by_company = query_top_author_by_company(base_dir=base_dir)
    top_macro = query_top_macro_author(base_dir=base_dir)
    all_authors = [
        str(a["author"])
        for a in query_authors(cutoff_iso=None, sort_by="alpha_asc", base_dir=base_dir)
        if str(a.get("author") or "").strip()
    ]

    companies: list[dict[str, Any]] = []
    macros: list[dict[str, Any]] = []

    for item in missing:
        if item["kind"] == "company":
            comp_key = str(item.get("company_key") or "")
            item["suggested_author"] = top_by_company.get(comp_key, "")
            companies.append(item)
        else:
            item["suggested_author"] = top_macro
            macros.append(item)

    return {
        "companies": companies,
        "macros": macros,
        "all_authors": all_authors,
    }


def assign_authors_in_imports(
    assignments: list[dict[str, Any]],
    *,
    base_dir: Path | None = None,
) -> tuple[int, list[str]]:
    """
    Schreibt ausgewählte Autoren in die jeweiligen Import-JSON-Dateien und aktualisiert den Suchindex.
    Einträge mit leerem `author` werden bewusst übersprungen (offen gelassen).
    Gibt `(anzahl_aktualisierter_bloecke, aktualisierte_doc_ids)` zurück.
    """
    by_doc: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for entry in assignments:
        doc_id = str(entry.get("doc_id") or "").strip()
        author = str(entry.get("author") or "").strip()
        if not doc_id or not author:
            continue
        by_doc[doc_id].append(entry)

    updated_count = 0
    updated_docs: list[str] = []

    for doc_id, entries in by_doc.items():
        doc = load_import(doc_id, base_dir=base_dir)
        doc_changed = False

        for entry in entries:
            kind = str(entry.get("kind") or "")
            try:
                order = int(entry.get("order") or 0)
            except (TypeError, ValueError):
                order = 0
            author = str(entry.get("author") or "").strip()
            if not author or order <= 0:
                continue

            blocks = doc.part2_companies if kind == "company" else doc.part3_macro_news
            for blk in blocks:
                if blk.order == order:
                    blk.author = author
                    doc_changed = True
                    updated_count += 1
                    break

        if doc_changed:
            save_import(doc, base_dir=base_dir)
            updated_docs.append(doc_id)

    return updated_count, updated_docs
