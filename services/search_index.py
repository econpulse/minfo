"""
SQLite-Metadaten- & FTS5-Volltextindex für LUKB-Morgeninfo.
Ersetzt wiederholte Disk-Scans über Hunderte JSON-Dateien durch Millisekunden-Abfragen
für Ausgabenliste, Autoren-/Unternehmens-Filter, Sortierung und Schlagwort-Suche.
"""

from __future__ import annotations

import json
import re
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

from config import DATA_DIR, IMPORTS_DIR
from schemas.morgeninfo import MorgeninfoDocument
from services.pdf_importer import extract_author_from_paragraphs

_DB_LOCK = threading.RLock()
_INITIALIZED_DBS: set[str] = set()
_LAST_SYNC_TS: dict[str, float] = {}
_SYNC_TTL_SEC = 2.0
_FTS_TOKEN_RE = re.compile(r"[0-9A-Za-zÀ-ÖØ-öø-ÿ_]+")


def _resolve_imports_dir(base_dir: Path | None) -> Path:
    return (base_dir or IMPORTS_DIR).resolve()


def _index_db_path(base_dir: Path | None = None) -> Path:
    target = _resolve_imports_dir(base_dir)
    if target == IMPORTS_DIR.resolve():
        return (DATA_DIR / "morgeninfo_index.db").resolve()
    return (target / ".morgeninfo_index.db").resolve()


def _connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=30.0)
    conn.row_factory = sqlite3.Row
    key = str(db_path)
    if key not in _INITIALIZED_DBS:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute("PRAGMA busy_timeout=5000;")
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS docs_meta (
                doc_id TEXT PRIMARY KEY,
                filename TEXT NOT NULL DEFAULT '',
                publication_date TEXT NOT NULL DEFAULT '',
                pdf_created_at TEXT NOT NULL DEFAULT '',
                imported_at TEXT NOT NULL DEFAULT '',
                company_count INTEGER NOT NULL DEFAULT 0,
                macro_count INTEGER NOT NULL DEFAULT 0,
                mtime_ns INTEGER NOT NULL DEFAULT 0
            );
            CREATE INDEX IF NOT EXISTS idx_docs_pub_date ON docs_meta(publication_date DESC, imported_at DESC);

            CREATE TABLE IF NOT EXISTS blocks_meta (
                block_uid TEXT PRIMARY KEY,
                doc_id TEXT NOT NULL,
                kind TEXT NOT NULL,
                block_order INTEGER NOT NULL,
                publication_date TEXT NOT NULL DEFAULT '',
                company_key TEXT NOT NULL DEFAULT '',
                company_name TEXT NOT NULL DEFAULT '',
                isin TEXT NOT NULL DEFAULT '',
                author TEXT NOT NULL DEFAULT '',
                author_lower TEXT NOT NULL DEFAULT '',
                headline TEXT NOT NULL DEFAULT '',
                searchable_lower TEXT NOT NULL DEFAULT '',
                block_json TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_blocks_doc ON blocks_meta(doc_id);
            CREATE INDEX IF NOT EXISTS idx_blocks_pub_kind ON blocks_meta(kind, publication_date DESC);
            CREATE INDEX IF NOT EXISTS idx_blocks_author ON blocks_meta(author_lower, publication_date DESC);
            CREATE INDEX IF NOT EXISTS idx_blocks_company ON blocks_meta(company_key, publication_date DESC);

            CREATE VIRTUAL TABLE IF NOT EXISTS blocks_fts USING fts5(
                block_uid UNINDEXED,
                doc_id UNINDEXED,
                searchable_text
            );
            """
        )
        _INITIALIZED_DBS.add(key)
    return conn


def _upsert_doc_rows(conn: sqlite3.Connection, doc: MorgeninfoDocument, mtime_ns: int) -> None:
    src = doc.source
    conn.execute(
        """
        INSERT INTO docs_meta (
            doc_id, filename, publication_date, pdf_created_at, imported_at,
            company_count, macro_count, mtime_ns
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(doc_id) DO UPDATE SET
            filename=excluded.filename,
            publication_date=excluded.publication_date,
            pdf_created_at=excluded.pdf_created_at,
            imported_at=excluded.imported_at,
            company_count=excluded.company_count,
            macro_count=excluded.macro_count,
            mtime_ns=excluded.mtime_ns
        """,
        (
            doc.id,
            src.filename,
            src.publication_date,
            src.pdf_created_at,
            src.imported_at,
            len(doc.part2_companies),
            len(doc.part3_macro_news),
            mtime_ns,
        ),
    )

    conn.execute("DELETE FROM blocks_meta WHERE doc_id = ?", (doc.id,))
    conn.execute("DELETE FROM blocks_fts WHERE doc_id = ?", (doc.id,))

    meta_rows: list[tuple[Any, ...]] = []
    fts_rows: list[tuple[str, str, str]] = []

    for comp in doc.part2_companies:
        if not comp.author:
            comp.author = extract_author_from_paragraphs(comp.paragraphs)
        uid = f"{doc.id}:comp:{comp.order}:{comp.id}"
        isin = (comp.isin or "").strip().upper()
        name = (comp.company_name or "").strip()
        comp_key = isin if isin else name.lower()
        author = (comp.author or "").strip()
        searchable = " ".join(
            [name, isin, comp.rating, comp.headline, author, comp.full_text]
        ).strip()
        meta_rows.append(
            (
                uid,
                doc.id,
                "company",
                comp.order,
                src.publication_date,
                comp_key,
                name or isin,
                isin,
                author,
                author.lower(),
                comp.headline,
                searchable.lower(),
                comp.model_dump_json(),
            )
        )
        fts_rows.append((uid, doc.id, searchable))

    for macro in doc.part3_macro_news:
        if not macro.author:
            macro.author = extract_author_from_paragraphs(macro.paragraphs)
        uid = f"{doc.id}:macro:{macro.order}:{macro.id}"
        author = (macro.author or "").strip()
        searchable = " ".join([macro.headline, author, macro.full_text]).strip()
        meta_rows.append(
            (
                uid,
                doc.id,
                "macro",
                macro.order,
                src.publication_date,
                "",
                "",
                "",
                author,
                author.lower(),
                macro.headline,
                searchable.lower(),
                macro.model_dump_json(),
            )
        )
        fts_rows.append((uid, doc.id, searchable))

    if meta_rows:
        conn.executemany(
            """
            INSERT INTO blocks_meta (
                block_uid, doc_id, kind, block_order, publication_date,
                company_key, company_name, isin, author, author_lower,
                headline, searchable_lower, block_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            meta_rows,
        )
        conn.executemany(
            "INSERT INTO blocks_fts (block_uid, doc_id, searchable_text) VALUES (?, ?, ?)",
            fts_rows,
        )


def upsert_doc_in_index(doc: MorgeninfoDocument, mtime_ns: int, base_dir: Path | None = None) -> None:
    db_path = _index_db_path(base_dir)
    with _DB_LOCK:
        conn = _connect(db_path)
        try:
            with conn:
                _upsert_doc_rows(conn, doc, mtime_ns)
            _LAST_SYNC_TS[str(db_path)] = time.monotonic()
        finally:
            conn.close()


def delete_doc_from_index(doc_id: str, base_dir: Path | None = None) -> None:
    db_path = _index_db_path(base_dir)
    with _DB_LOCK:
        conn = _connect(db_path)
        try:
            with conn:
                conn.execute("DELETE FROM docs_meta WHERE doc_id = ?", (doc_id,))
                conn.execute("DELETE FROM blocks_meta WHERE doc_id = ?", (doc_id,))
                conn.execute("DELETE FROM blocks_fts WHERE doc_id = ?", (doc_id,))
            _LAST_SYNC_TS[str(db_path)] = time.monotonic()
        finally:
            conn.close()


def sync_index(base_dir: Path | None = None, *, force: bool = False) -> Path:
    """
    Synchronisiert den SQLite-Index inkrementell mit den JSON-Dateien auf Disk.
    Unveränderte Dateien werden anhand `mtime_ns` übersprungen.
    """
    target_dir = _resolve_imports_dir(base_dir)
    db_path = _index_db_path(target_dir)
    now = time.monotonic()

    with _DB_LOCK:
        if not force and (now - _LAST_SYNC_TS.get(str(db_path), 0.0)) < _SYNC_TTL_SEC:
            if db_path.exists():
                return db_path

        conn = _connect(db_path)
        try:
            disk_files: dict[str, tuple[Path, int]] = {}
            if target_dir.exists():
                for jf in target_dir.glob("*.json"):
                    try:
                        disk_files[jf.stem] = (jf, jf.stat().st_mtime_ns)
                    except OSError:
                        continue

            existing_rows = conn.execute("SELECT doc_id, mtime_ns FROM docs_meta").fetchall()
            db_mtimes = {str(r["doc_id"]): int(r["mtime_ns"]) for r in existing_rows}

            removed_ids = [doc_id for doc_id in db_mtimes if doc_id not in disk_files]
            changed_files = [
                (doc_id, path, mtime_ns)
                for doc_id, (path, mtime_ns) in disk_files.items()
                if db_mtimes.get(doc_id) != mtime_ns
            ]

            if removed_ids or changed_files:
                with conn:
                    for doc_id in removed_ids:
                        conn.execute("DELETE FROM docs_meta WHERE doc_id = ?", (doc_id,))
                        conn.execute("DELETE FROM blocks_meta WHERE doc_id = ?", (doc_id,))
                        conn.execute("DELETE FROM blocks_fts WHERE doc_id = ?", (doc_id,))
                    for doc_id, jf, mtime_ns in changed_files:
                        try:
                            raw_text = jf.read_text(encoding="utf-8")
                            doc = MorgeninfoDocument.model_validate_json(raw_text)
                            _upsert_doc_rows(conn, doc, mtime_ns)
                        except Exception:
                            continue

            _LAST_SYNC_TS[str(db_path)] = now
            return db_path
        finally:
            conn.close()


def query_docs_meta(base_dir: Path | None = None) -> list[dict[str, Any]]:
    db_path = sync_index(base_dir)
    with _DB_LOCK:
        conn = _connect(db_path)
        try:
            rows = conn.execute(
                """
                SELECT doc_id, filename, publication_date, pdf_created_at, imported_at,
                       company_count, macro_count
                FROM docs_meta
                ORDER BY publication_date DESC, imported_at DESC, doc_id DESC
                """
            ).fetchall()
            return [
                {
                    "id": str(r["doc_id"]),
                    "filename": str(r["filename"]),
                    "publication_date": str(r["publication_date"]),
                    "pdf_created_at": str(r["pdf_created_at"]),
                    "imported_at": str(r["imported_at"]),
                    "company_count": int(r["company_count"]),
                    "macro_count": int(r["macro_count"]),
                }
                for r in rows
            ]
        finally:
            conn.close()


def _order_sql(label_col: str, sort_by: str) -> str:
    if sort_by == "alpha_desc":
        return f"LOWER({label_col}) DESC"
    if sort_by == "count_desc":
        return f"cnt DESC, LOWER({label_col}) ASC"
    if sort_by == "count_asc":
        return f"cnt ASC, LOWER({label_col}) ASC"
    return f"LOWER({label_col}) ASC"


def query_authors(
    cutoff_iso: str | None = None,
    *,
    sort_by: str = "alpha_asc",
    base_dir: Path | None = None,
) -> list[dict[str, Any]]:
    db_path = sync_index(base_dir)
    where = "WHERE author != ''"
    params: list[Any] = []
    if cutoff_iso:
        where += " AND (publication_date = '' OR publication_date >= ?)"
        params.append(cutoff_iso)

    order = _order_sql("MIN(author)", sort_by)
    sql = f"""
        SELECT MIN(author) AS author, COUNT(*) AS cnt
        FROM blocks_meta
        {where}
        GROUP BY author_lower
        ORDER BY {order}
    """
    with _DB_LOCK:
        conn = _connect(db_path)
        try:
            rows = conn.execute(sql, params).fetchall()
            return [{"author": str(r["author"]), "count": int(r["cnt"])} for r in rows]
        finally:
            conn.close()


def query_companies(
    cutoff_iso: str | None = None,
    *,
    sort_by: str = "alpha_asc",
    base_dir: Path | None = None,
) -> list[dict[str, Any]]:
    db_path = sync_index(base_dir)
    where = "WHERE kind = 'company' AND company_key != ''"
    params: list[Any] = []
    if cutoff_iso:
        where += " AND (publication_date = '' OR publication_date >= ?)"
        params.append(cutoff_iso)

    order = _order_sql("MIN(company_name)", sort_by)
    sql = f"""
        SELECT company_key, MIN(company_name) AS company_name, MAX(isin) AS isin, COUNT(*) AS cnt
        FROM blocks_meta
        {where}
        GROUP BY company_key
        ORDER BY {order}
    """
    with _DB_LOCK:
        conn = _connect(db_path)
        try:
            rows = conn.execute(sql, params).fetchall()
            return [
                {
                    "key": str(r["company_key"]),
                    "company_name": str(r["company_name"]),
                    "isin": str(r["isin"]),
                    "count": int(r["cnt"]),
                }
                for r in rows
            ]
        finally:
            conn.close()


def query_blocks_by_author(
    author: str,
    cutoff_iso: str | None = None,
    *,
    base_dir: Path | None = None,
) -> list[sqlite3.Row] | list[dict[str, Any]]:
    db_path = sync_index(base_dir)
    where = "WHERE author_lower = ?"
    params: list[Any] = [(author or "").strip().lower()]
    if cutoff_iso:
        where += " AND (publication_date = '' OR publication_date >= ?)"
        params.append(cutoff_iso)

    sql = f"""
        SELECT kind, publication_date, block_json
        FROM blocks_meta
        {where}
        ORDER BY publication_date DESC, doc_id DESC, block_order ASC
    """
    with _DB_LOCK:
        conn = _connect(db_path)
        try:
            return [dict(r) for r in conn.execute(sql, params).fetchall()]
        finally:
            conn.close()


def query_blocks_by_company(
    company_key: str,
    cutoff_iso: str | None = None,
    *,
    base_dir: Path | None = None,
) -> list[dict[str, Any]]:
    db_path = sync_index(base_dir)
    target = (company_key or "").strip().lower()
    where = "WHERE kind = 'company' AND (LOWER(company_key) = ? OR LOWER(company_name) = ? OR LOWER(isin) = ?)"
    params: list[Any] = [target, target, target]
    if cutoff_iso:
        where += " AND (publication_date = '' OR publication_date >= ?)"
        params.append(cutoff_iso)

    sql = f"""
        SELECT kind, publication_date, block_json
        FROM blocks_meta
        {where}
        ORDER BY publication_date DESC, doc_id DESC, block_order ASC
    """
    with _DB_LOCK:
        conn = _connect(db_path)
        try:
            return [dict(r) for r in conn.execute(sql, params).fetchall()]
        finally:
            conn.close()


def query_blocks_by_keyword(
    terms: list[str],
    cutoff_iso: str | None = None,
    *,
    base_dir: Path | None = None,
) -> list[dict[str, Any]]:
    db_path = sync_index(base_dir)
    clean_terms = [t.strip().lower() for t in terms if t and t.strip()]
    if not clean_terms:
        return []

    fts_tokens: list[str] = []
    for t in clean_terms:
        toks = _FTS_TOKEN_RE.findall(t)
        fts_tokens.extend(toks)

    params: list[Any] = []
    where_clauses: list[str] = []

    if fts_tokens:
        fts_expr = " AND ".join(f'"{tok}"*' for tok in fts_tokens)
        where_clauses.append("b.block_uid IN (SELECT block_uid FROM blocks_fts WHERE blocks_fts MATCH ?)")
        params.append(fts_expr)

    for t in clean_terms:
        where_clauses.append("INSTR(b.searchable_lower, ?) > 0")
        params.append(t)

    if cutoff_iso:
        where_clauses.append("(b.publication_date = '' OR b.publication_date >= ?)")
        params.append(cutoff_iso)

    sql = f"""
        SELECT b.kind, b.publication_date, b.block_json
        FROM blocks_meta b
        WHERE {' AND '.join(where_clauses)}
        ORDER BY b.publication_date DESC, b.doc_id DESC, b.block_order ASC
    """
    with _DB_LOCK:
        conn = _connect(db_path)
        try:
            return [dict(r) for r in conn.execute(sql, params).fetchall()]
        finally:
            conn.close()


def query_blocks_filtered(
    *,
    publication_date: str | None = None,
    author: str | None = None,
    company_key: str | None = None,
    terms: list[str] | None = None,
    cutoff_iso: str | None = None,
    base_dir: Path | None = None,
) -> list[dict[str, Any]]:
    """Kombinierte Filter-Abfrage über Datum, Autor, Unternehmen und Schlagwörter."""
    db_path = sync_index(base_dir)
    params: list[Any] = []
    where_clauses: list[str] = []

    pub = (publication_date or "").strip()
    if pub and pub != "__all__":
        where_clauses.append("b.publication_date = ?")
        params.append(pub)

    auth = (author or "").strip()
    if auth == "__none__":
        where_clauses.append("b.author_lower = ''")
    elif auth and auth != "__all__":
        where_clauses.append("b.author_lower = ?")
        params.append(auth.lower())

    comp = (company_key or "").strip()
    if comp and comp != "__all__":
        comp_low = comp.lower()
        where_clauses.append(
            "b.kind = 'company' AND (LOWER(b.company_key) = ? OR LOWER(b.company_name) = ? OR LOWER(b.isin) = ?)"
        )
        params.extend([comp_low, comp_low, comp_low])

    clean_terms = [t.strip().lower() for t in (terms or []) if t and t.strip()]
    if clean_terms:
        fts_tokens: list[str] = []
        for t in clean_terms:
            fts_tokens.extend(_FTS_TOKEN_RE.findall(t))
        if fts_tokens:
            fts_expr = " AND ".join(f'"{tok}"*' for tok in fts_tokens)
            where_clauses.append("b.block_uid IN (SELECT block_uid FROM blocks_fts WHERE blocks_fts MATCH ?)")
            params.append(fts_expr)
        for t in clean_terms:
            where_clauses.append("INSTR(b.searchable_lower, ?) > 0")
            params.append(t)

    if not where_clauses:
        return []

    if cutoff_iso:
        where_clauses.append("(b.publication_date = '' OR b.publication_date >= ?)")
        params.append(cutoff_iso)

    sql = f"""
        SELECT b.kind, b.publication_date, b.block_json
        FROM blocks_meta b
        WHERE {' AND '.join(where_clauses)}
        ORDER BY b.publication_date DESC, b.doc_id DESC, b.block_order ASC
    """
    with _DB_LOCK:
        conn = _connect(db_path)
        try:
            return [dict(r) for r in conn.execute(sql, params).fetchall()]
        finally:
            conn.close()
