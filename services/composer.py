"""
Filter- und Kompositions-Service für LUKB-Morgeninfo.
Nutzt den SQLite-Metadaten- & FTS5-Index (`services/search_index.py`) für
Millisekunden-Abfragen bei Hunderten Ausgaben.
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
from services.search_index import (
    query_authors,
    query_blocks_by_author,
    query_blocks_by_company,
    query_blocks_by_keyword,
    query_blocks_filtered,
    query_companies,
)
from services.storage import list_imports, load_import


def _safe_slug(val: str) -> str:
    slug = "".join(c if c.isalnum() else "_" for c in (val or "").strip().lower()).strip("_")
    return slug or "filter"


def _cutoff_iso(days: int, ref_date: date | None) -> str | None:
    if days <= 0:
        return None
    ref = ref_date or date.today()
    return (ref - timedelta(days=days)).isoformat()


def load_imports_in_window(
    days: int = 30,
    *,
    ref_date: date | None = None,
    base_dir: Path | None = None,
) -> list[MorgeninfoDocument]:
    """Lädt alle gespeicherten Importe innerhalb des Zeitfensters (sortiert nach Datum absteigend)."""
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
    sort_by: str = "alpha_asc",
    ref_date: date | None = None,
    base_dir: Path | None = None,
) -> list[dict[str, Any]]:
    """Listet alle im Zeitraum gefundenen Autoren inkl. Beitragsanzahl über SQLite."""
    return query_authors(
        _cutoff_iso(days, ref_date),
        sort_by=sort_by,
        base_dir=base_dir,
    )


def list_available_companies(
    days: int = 30,
    *,
    sort_by: str = "alpha_asc",
    ref_date: date | None = None,
    base_dir: Path | None = None,
) -> list[dict[str, Any]]:
    """Listet alle im Zeitraum gefundenen Unternehmen/Instrumente inkl. ISIN & Anzahl über SQLite."""
    return query_companies(
        _cutoff_iso(days, ref_date),
        sort_by=sort_by,
        base_dir=base_dir,
    )


def _hydrate_blocks(
    rows: list[dict[str, Any]],
) -> tuple[list[CompanyCommentBlock], list[MacroNewsBlock], list[str]]:
    companies: list[CompanyCommentBlock] = []
    macros: list[MacroNewsBlock] = []
    dates_seen: list[str] = []

    for r in rows:
        pub_dt = str(r.get("publication_date") or "")
        if pub_dt:
            dates_seen.append(pub_dt)
        if r.get("kind") == "company":
            c = CompanyCommentBlock.model_validate_json(r["block_json"])
            c.order = len(companies) + 1
            c.id = f"comp_{c.order:02d}"
            c.publication_date = pub_dt
            companies.append(c)
        else:
            m = MacroNewsBlock.model_validate_json(r["block_json"])
            m.order = len(macros) + 1
            m.id = f"macro_{m.order:02d}"
            m.publication_date = pub_dt
            macros.append(m)

    return companies, macros, dates_seen


def compose_document_by_author(
    author: str,
    days: int = 30,
    *,
    ref_date: date | None = None,
    base_dir: Path | None = None,
) -> MorgeninfoDocument | None:
    """Setzt ein MorgeninfoDocument aus allen Beiträgen eines Autors im Zeitraum zusammen."""
    clean_author = (author or "").strip()
    if not clean_author:
        return None

    rows = query_blocks_by_author(clean_author, _cutoff_iso(days, ref_date), base_dir=base_dir)
    if not rows:
        return None

    companies, macros, dates_seen = _hydrate_blocks(rows)
    display_author = (
        (companies[0].author if companies else "")
        or (macros[0].author if macros else "")
        or clean_author
    )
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
    clean_key = (company_key or "").strip()
    if not clean_key:
        return None

    rows = query_blocks_by_company(clean_key, _cutoff_iso(days, ref_date), base_dir=base_dir)
    if not rows:
        return None

    companies, _, dates_seen = _hydrate_blocks(rows)
    display_name = (
        (companies[0].company_name or companies[0].isin)
        if companies
        else clean_key
    )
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
    """Durchsucht den SQLite-FTS5-Index nach einem Schlagwort und setzt Treffer als MorgeninfoDocument zusammen."""
    terms = [t.strip().lower() for t in (keyword or "").split() if t.strip()]
    if not terms:
        return None

    rows = query_blocks_by_keyword(terms, _cutoff_iso(days, ref_date), base_dir=base_dir)
    if not rows:
        return None

    companies, macros, dates_seen = _hydrate_blocks(rows)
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


def compose_document_filtered(
    *,
    publication_date: str | None = None,
    author: str | None = None,
    company_key: str | None = None,
    keyword: str = "",
    days: int = 0,
    ref_date: date | None = None,
    base_dir: Path | None = None,
) -> MorgeninfoDocument | None:
    """Komponiert ein MorgeninfoDocument aus der Kombination aller aktiven Filter."""
    pub = (publication_date or "").strip()
    auth = (author or "").strip()
    comp = (company_key or "").strip()
    terms = [t.strip().lower() for t in (keyword or "").split() if t.strip()]

    rows = query_blocks_filtered(
        publication_date=pub if pub and pub != "__all__" else None,
        author=auth if auth and auth != "__all__" else None,
        company_key=comp if comp and comp != "__all__" else None,
        terms=terms,
        cutoff_iso=_cutoff_iso(days, ref_date),
        base_dir=base_dir,
    )
    if not rows:
        return None

    companies, macros, dates_seen = _hydrate_blocks(rows)
    parts: list[str] = []
    if pub and pub != "__all__":
        parts.append(f"Datum {pub}")
    if auth == "__none__":
        parts.append("Ohne Autor")
    elif auth and auth != "__all__":
        parts.append(f"Autor {auth}")
    if comp and comp != "__all__":
        disp_comp = (companies[0].company_name or companies[0].isin) if companies else comp
        parts.append(f"Unternehmen {disp_comp}")
    if terms:
        parts.append(f"Keyword «{' '.join((keyword or '').split())}»")

    label = " · ".join(parts) if parts else "Filter"
    pub_date = max(dates_seen) if dates_seen else (ref_date or date.today()).isoformat()
    return MorgeninfoDocument(
        id=f"filter_{_safe_slug(label)}",
        source=ImportSourceMetadata(
            filename=f"Filter: {label}",
            sha256="composed",
            page_count=1,
            publication_date=pub_date,
            pdf_created_at="",
            imported_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        ),
        part2_companies=companies,
        part3_macro_news=macros,
    )
