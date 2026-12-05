"""
Filter- und Kompositions-Service für LUKB-Morgeninfo.
Erlaubt das Zusammensetzen eines MorgeninfoDocuments (für PDF-Export & Vorschau)
nach Datum (Einzelausgabe), Autor oder Unternehmen über einen konfigurierbaren
Zeitraum (z. B. letzte 30, 90 oder 180 Tage).
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import threading
from typing import Any

from config import IMPORTS_DIR
from database.repository import parse_flexible_date
from schemas.morgeninfo import (
    CompanyCommentBlock,
    ImportSourceMetadata,
    MacroNewsBlock,
    MorgeninfoDocument,
)
from services.storage import load_import


_INDEX_LOCK = threading.Lock()
_DOC_INDEX_CACHE: dict[tuple[str, str], tuple[int, date | None, MorgeninfoDocument, list[tuple[str, Any, str]]]] = {}


def _safe_slug(val: str) -> str:
    slug = "".join(c if c.isalnum() else "_" for c in (val or "").strip().lower()).strip("_")
    return slug or "filter"


def _get_cached_docs_with_index(
    days: int = 30,
    *,
    ref_date: date | None = None,
    base_dir: Path | None = None,
) -> list[tuple[MorgeninfoDocument, list[tuple[str, Any, str]]]]:
    """
    Lädt alle Importe im Zeitfenster aus dem mtime-basierten In-Memory-Cache inkl.
    vorberechnetem Kleinschreibungs-Suchtext pro Block (< 1 ms für Schlagwort-Suche).
    """
    target_dir = (base_dir or IMPORTS_DIR).resolve()
    if not target_dir.exists():
        return []

    ref = ref_date or date.today()
    cutoff = ref - timedelta(days=days) if days > 0 else None

    entries: list[tuple[str, str, MorgeninfoDocument, list[tuple[str, Any, str]]]] = []
    for json_file in target_dir.glob("*.json"):
        try:
            mtime_ns = json_file.stat().st_mtime_ns
        except OSError:
            continue

        cache_key = (str(target_dir), json_file.name)
        with _INDEX_LOCK:
            cached = _DOC_INDEX_CACHE.get(cache_key)

        if cached is not None and cached[0] == mtime_ns:
            pub_dt, doc, block_index = cached[1], cached[2], cached[3]
        else:
            try:
                doc = load_import(json_file.stem, base_dir=target_dir)
            except Exception:
                continue
            pub_dt = parse_flexible_date(doc.source.publication_date)
            block_index: list[tuple[str, Any, str]] = []
            for comp in doc.part2_companies:
                searchable = " ".join(
                    [
                        comp.company_name,
                        comp.isin,
                        comp.rating,
                        comp.headline,
                        comp.author,
                        comp.full_text,
                    ]
                ).lower()
                block_index.append(("company", comp, searchable))
            for macro in doc.part3_macro_news:
                searchable = " ".join(
                    [
                        macro.headline,
                        macro.author,
                        macro.full_text,
                    ]
                ).lower()
                block_index.append(("macro", macro, searchable))

            with _INDEX_LOCK:
                _DOC_INDEX_CACHE[cache_key] = (mtime_ns, pub_dt, doc, block_index)

        if cutoff is not None and pub_dt is not None and pub_dt < cutoff:
            continue
        entries.append((doc.source.publication_date, doc.id, doc, block_index))

    entries.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return [(doc, idx_list) for _, _, doc, idx_list in entries]


def load_imports_in_window(
    days: int = 30,
    *,
    ref_date: date | None = None,
    base_dir: Path | None = None,
) -> list[MorgeninfoDocument]:
    """
    Lädt alle gespeicherten Importe, deren `publication_date` innerhalb der letzten
    `days` Tage (bis einschliesslich `ref_date`) liegt, sortiert nach Datum absteigend.
    """
    return [
        doc
        for doc, _ in _get_cached_docs_with_index(days=days, ref_date=ref_date, base_dir=base_dir)
    ]


def _sort_items(items: list[dict[str, Any]], label_key: str, sort_by: str) -> list[dict[str, Any]]:
    if sort_by == "alpha_desc":
        return sorted(items, key=lambda x: x[label_key].lower(), reverse=True)
    if sort_by == "count_desc":
        return sorted(items, key=lambda x: (-int(x["count"]), x[label_key].lower()))
    if sort_by == "count_asc":
        return sorted(items, key=lambda x: (int(x["count"]), x[label_key].lower()))
    return sorted(items, key=lambda x: x[label_key].lower())


def list_available_authors(
    days: int = 30,
    *,
    sort_by: str = "alpha_asc",
    ref_date: date | None = None,
    base_dir: Path | None = None,
) -> list[dict[str, Any]]:
    """Listet alle im Zeitraum gefundenen Autoren inkl. Beitragsanzahl."""
    docs = load_imports_in_window(days=days, ref_date=ref_date, base_dir=base_dir)
    counts: dict[str, dict[str, Any]] = {}

    for doc in docs:
        for block in list(doc.part2_companies) + list(doc.part3_macro_news):
            author = (block.author or "").strip()
            if not author:
                continue
            key = author.lower()
            if key not in counts:
                counts[key] = {"author": author, "count": 0}
            counts[key]["count"] += 1

    return _sort_items(list(counts.values()), "author", sort_by)


def list_available_companies(
    days: int = 30,
    *,
    sort_by: str = "alpha_asc",
    ref_date: date | None = None,
    base_dir: Path | None = None,
) -> list[dict[str, Any]]:
    """Listet alle im Zeitraum gefundenen Unternehmen/Instrumente inkl. ISIN & Anzahl."""
    docs = load_imports_in_window(days=days, ref_date=ref_date, base_dir=base_dir)
    grouped: dict[str, dict[str, Any]] = {}

    for doc in docs:
        for comp in doc.part2_companies:
            isin = (comp.isin or "").strip().upper()
            name = (comp.company_name or "").strip()
            key = isin if isin else name.lower()
            if not key:
                continue
            if key not in grouped:
                grouped[key] = {
                    "key": key,
                    "company_name": name or isin,
                    "isin": isin,
                    "count": 0,
                }
            grouped[key]["count"] += 1

    return _sort_items(list(grouped.values()), "company_name", sort_by)


def compose_document_by_author(
    author: str,
    days: int = 30,
    *,
    ref_date: date | None = None,
    base_dir: Path | None = None,
) -> MorgeninfoDocument | None:
    """Setzt ein MorgeninfoDocument aus allen Beiträgen eines Autors im Zeitraum zusammen."""
    target = (author or "").strip().lower()
    if not target:
        return None

    docs = load_imports_in_window(days=days, ref_date=ref_date, base_dir=base_dir)
    companies: list[CompanyCommentBlock] = []
    macros: list[MacroNewsBlock] = []
    dates_seen: list[str] = []
    display_author = author.strip()

    for doc in docs:
        doc_matched = False
        for comp in doc.part2_companies:
            if (comp.author or "").strip().lower() == target:
                display_author = comp.author.strip()
                c_copy = comp.model_copy(deep=True)
                c_copy.order = len(companies) + 1
                c_copy.id = f"comp_{c_copy.order:02d}"
                c_copy.publication_date = doc.source.publication_date
                companies.append(c_copy)
                doc_matched = True
        for macro in doc.part3_macro_news:
            if (macro.author or "").strip().lower() == target:
                display_author = macro.author.strip()
                m_copy = macro.model_copy(deep=True)
                m_copy.order = len(macros) + 1
                m_copy.id = f"macro_{m_copy.order:02d}"
                m_copy.publication_date = doc.source.publication_date
                macros.append(m_copy)
                doc_matched = True
        if doc_matched and doc.source.publication_date:
            dates_seen.append(doc.source.publication_date)

    if not companies and not macros:
        return None

    pub_date = max(dates_seen) if dates_seen else (ref_date or date.today()).isoformat()
    return MorgeninfoDocument(
        id=f"autor_{_safe_slug(display_author)}_{days}d",
        source=ImportSourceMetadata(
            filename=f"Filter: Autor {display_author} (letzte {days} Tage)",
            sha256="composed",
            page_count=1,
            publication_date=pub_date,
            pdf_created_at="",
            imported_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        ),
        part2_companies=companies,
        part3_macro_news=macros,
    )


def compose_document_by_company(
    company_key: str,
    days: int = 30,
    *,
    ref_date: date | None = None,
    base_dir: Path | None = None,
) -> MorgeninfoDocument | None:
    """Setzt ein MorgeninfoDocument aus allen Kommentaren zu einem Unternehmen/ISIN im Zeitraum zusammen."""
    target = (company_key or "").strip().lower()
    if not target:
        return None

    docs = load_imports_in_window(days=days, ref_date=ref_date, base_dir=base_dir)
    companies: list[CompanyCommentBlock] = []
    dates_seen: list[str] = []
    display_name = company_key.strip()

    for doc in docs:
        for comp in doc.part2_companies:
            isin = (comp.isin or "").strip().lower()
            name = (comp.company_name or "").strip().lower()
            if target in (isin, name):
                display_name = comp.company_name.strip() or comp.isin.strip()
                c_copy = comp.model_copy(deep=True)
                c_copy.order = len(companies) + 1
                c_copy.id = f"comp_{c_copy.order:02d}"
                c_copy.publication_date = doc.source.publication_date
                companies.append(c_copy)
                if doc.source.publication_date:
                    dates_seen.append(doc.source.publication_date)

    if not companies:
        return None

    pub_date = max(dates_seen) if dates_seen else (ref_date or date.today()).isoformat()
    return MorgeninfoDocument(
        id=f"unternehmen_{_safe_slug(display_name)}_{days}d",
        source=ImportSourceMetadata(
            filename=f"Filter: {display_name} (letzte {days} Tage)",
            sha256="composed",
            page_count=1,
            publication_date=pub_date,
            pdf_created_at="",
            imported_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        ),
        part2_companies=companies,
        part3_macro_news=[],
    )


def compose_document_by_keyword(
    keyword: str,
    days: int = 30,
    *,
    ref_date: date | None = None,
    base_dir: Path | None = None,
) -> MorgeninfoDocument | None:
    """
    Durchsucht den In-Memory-Volltextindex aller Ausgaben im Zeitraum nach einem
    Schlagwort (z. B. 'SNB', 'Fed') und setzt alle Treffer als MorgeninfoDocument zusammen.
    Mehrere Wörter werden als UND-Verknüpfung (alle Begriffe müssen vorkommen) ausgewertet.
    """
    terms = [t.strip().lower() for t in (keyword or "").split() if t.strip()]
    if not terms:
        return None

    indexed_docs = _get_cached_docs_with_index(days=days, ref_date=ref_date, base_dir=base_dir)
    companies: list[CompanyCommentBlock] = []
    macros: list[MacroNewsBlock] = []
    dates_seen: list[str] = []

    for doc, block_index in indexed_docs:
        doc_matched = False
        for kind, blk, searchable in block_index:
            if not all(term in searchable for term in terms):
                continue
            if kind == "company":
                c_copy = blk.model_copy(deep=True)
                c_copy.order = len(companies) + 1
                c_copy.id = f"comp_{c_copy.order:02d}"
                c_copy.publication_date = doc.source.publication_date
                companies.append(c_copy)
                doc_matched = True
            else:
                m_copy = blk.model_copy(deep=True)
                m_copy.order = len(macros) + 1
                m_copy.id = f"macro_{m_copy.order:02d}"
                m_copy.publication_date = doc.source.publication_date
                macros.append(m_copy)
                doc_matched = True
        if doc_matched and doc.source.publication_date:
            dates_seen.append(doc.source.publication_date)

    if not companies and not macros:
        return None

    clean_kw = " ".join((keyword or "").split())
    pub_date = max(dates_seen) if dates_seen else (ref_date or date.today()).isoformat()
    return MorgeninfoDocument(
        id=f"schlagwort_{_safe_slug(clean_kw)}_{days}d",
        source=ImportSourceMetadata(
            filename=f"Schlagwort: «{clean_kw}» (letzte {days} Tage)",
            sha256="composed",
            page_count=1,
            publication_date=pub_date,
            pdf_created_at="",
            imported_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        ),
        part2_companies=companies,
        part3_macro_news=macros,
    )
