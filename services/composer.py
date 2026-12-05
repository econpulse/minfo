"""
Filter- und Kompositions-Service für LUKB-Morgeninfo.
Erlaubt das Zusammensetzen eines MorgeninfoDocuments (für PDF-Export & Vorschau)
nach Datum (Einzelausgabe), Autor oder Unternehmen über einen konfigurierbaren
Zeitraum (z. B. letzte 30, 90 oder 180 Tage).
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from database.repository import parse_flexible_date
from schemas.morgeninfo import (
    CompanyCommentBlock,
    ImportSourceMetadata,
    MacroNewsBlock,
    MorgeninfoDocument,
)
from services.storage import list_imports, load_import


def _safe_slug(val: str) -> str:
    slug = "".join(c if c.isalnum() else "_" for c in (val or "").strip().lower()).strip("_")
    return slug or "filter"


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
    ref = ref_date or date.today()
    cutoff = ref - timedelta(days=days) if days > 0 else None

    docs: list[MorgeninfoDocument] = []
    for meta in list_imports(base_dir=base_dir):
        pub_dt = parse_flexible_date(meta.get("publication_date"))
        if cutoff is not None and pub_dt is not None and pub_dt < cutoff:
            continue
        try:
            docs.append(load_import(meta["id"], base_dir=base_dir))
        except Exception:
            continue
    return docs


def list_available_authors(
    days: int = 30,
    *,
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

    return sorted(counts.values(), key=lambda x: x["author"].lower())


def list_available_companies(
    days: int = 30,
    *,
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

    return sorted(grouped.values(), key=lambda x: x["company_name"].lower())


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
