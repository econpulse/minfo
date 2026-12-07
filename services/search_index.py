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
from services.author_mapping import (
    AuthorMappingEntry,
    load_author_mappings,
    resolve_canonical_author,
)
from services.company_mapping import (
    CompanyMappingEntry,
    load_mappings,
    resolve_canonical_company,
)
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


def _upsert_doc_rows(
    conn: sqlite3.Connection,
    doc: MorgeninfoDocument,
    mtime_ns: int,
    mappings: list[CompanyMappingEntry] | None = None,
    author_mappings: list[AuthorMappingEntry] | None = None,
) -> None:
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
        comp_key, canon_name, prim_isin = resolve_canonical_company(
            isin, name, mappings=mappings
        )
        raw_author = (comp.author or "").strip()
        author = resolve_canonical_author(raw_author, mappings=author_mappings)
        searchable = " ".join(
            [name, canon_name, isin, prim_isin, comp.rating, comp.headline, raw_author, author, comp.full_text]
        ).strip()
        meta_rows.append(
            (
                uid,
                doc.id,
                "company",
                comp.order,
                src.publication_date,
                comp_key,
                canon_name or name or prim_isin or isin,
                prim_isin or isin,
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
        raw_author = (macro.author or "").strip()
        author = resolve_canonical_author(raw_author, mappings=author_mappings)
        searchable = " ".join([macro.headline, raw_author, author, macro.full_text]).strip()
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
    mappings = load_mappings(base_dir=base_dir)
    author_mappings = load_author_mappings(base_dir=base_dir)
    with _DB_LOCK:
        conn = _connect(db_path)
        try:
            with conn:
                _upsert_doc_rows(
                    conn,
                    doc,
                    mtime_ns,
                    mappings=mappings,
                    author_mappings=author_mappings,
                )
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
                if force or db_mtimes.get(doc_id) != mtime_ns
            ]

            if removed_ids or changed_files:
                mappings = load_mappings(base_dir=target_dir)
                author_mappings = load_author_mappings(base_dir=target_dir)
                with conn:
                    for doc_id in removed_ids:
                        conn.execute("DELETE FROM docs_meta WHERE doc_id = ?", (doc_id,))
                        conn.execute("DELETE FROM blocks_meta WHERE doc_id = ?", (doc_id,))
                        conn.execute("DELETE FROM blocks_fts WHERE doc_id = ?", (doc_id,))
                    for doc_id, jf, mtime_ns in changed_files:
                        try:
                            raw_text = jf.read_text(encoding="utf-8")
                            doc = MorgeninfoDocument.model_validate_json(raw_text)
                            _upsert_doc_rows(
                                conn,
                                doc,
                                mtime_ns,
                                mappings=mappings,
                                author_mappings=author_mappings,
                            )
                        except Exception:
                            continue

            _LAST_SYNC_TS[str(db_path)] = now
            return db_path
        finally:
            conn.close()


def reapply_company_mappings_in_index(base_dir: Path | None = None) -> int:
    """
    Aktualisiert `company_key`, `company_name` und `isin` für alle Unternehmensblöcke
    direkt in `blocks_meta` ohne Disk-Reads, Pydantic-Validierung oder FTS5-Rebuild.
    """
    target_dir = _resolve_imports_dir(base_dir)
    db_path = sync_index(target_dir)
    mappings = load_mappings(base_dir=target_dir)

    with _DB_LOCK:
        conn = _connect(db_path)
        try:
            rows = conn.execute(
                """
                SELECT block_uid, company_key, company_name, isin, block_json
                FROM blocks_meta
                WHERE kind = 'company'
                """
            ).fetchall()

            updates: list[tuple[str, str, str, str]] = []
            for r in rows:
                try:
                    payload = json.loads(r["block_json"])
                except Exception:
                    continue
                raw_isin = str(payload.get("isin") or "").strip().upper()
                raw_name = str(payload.get("company_name") or "").strip()
                new_key, canon_name, prim_isin = resolve_canonical_company(
                    raw_isin, raw_name, mappings=mappings
                )
                new_name = canon_name or raw_name or prim_isin or raw_isin
                new_isin = prim_isin or raw_isin
                if (
                    new_key != str(r["company_key"])
                    or new_name != str(r["company_name"])
                    or new_isin != str(r["isin"])
                ):
                    updates.append((new_key, new_name, new_isin, str(r["block_uid"])))

            if updates:
                with conn:
                    conn.executemany(
                        """
                        UPDATE blocks_meta
                        SET company_key = ?, company_name = ?, isin = ?
                        WHERE block_uid = ?
                        """,
                        updates,
                    )
            _LAST_SYNC_TS[str(db_path)] = time.monotonic()
            return len(updates)
        finally:
            conn.close()


def reapply_author_mappings_in_index(base_dir: Path | None = None) -> int:
    """
    Aktualisiert `author` und `author_lower` für alle Blöcke direkt in `blocks_meta`
    anhand von `author_mappings.json` ohne Disk-Reads oder FTS5-Rebuild.
    """
    target_dir = _resolve_imports_dir(base_dir)
    db_path = sync_index(target_dir)
    author_mappings = load_author_mappings(base_dir=target_dir)

    with _DB_LOCK:
        conn = _connect(db_path)
        try:
            rows = conn.execute(
                """
                SELECT block_uid, author, block_json
                FROM blocks_meta
                """
            ).fetchall()

            updates: list[tuple[str, str, str]] = []
            for r in rows:
                raw_author = ""
                try:
                    payload = json.loads(r["block_json"])
                    raw_author = str(payload.get("author") or "").strip()
                except Exception:
                    raw_author = ""
                if not raw_author:
                    raw_author = str(r["author"] or "").strip()
                new_author = resolve_canonical_author(raw_author, mappings=author_mappings)
                if new_author != str(r["author"] or ""):
                    updates.append((new_author, new_author.lower(), str(r["block_uid"])))

            if updates:
                with conn:
                    conn.executemany(
                        """
                        UPDATE blocks_meta
                        SET author = ?, author_lower = ?
                        WHERE block_uid = ?
                        """,
                        updates,
                    )
            _LAST_SYNC_TS[str(db_path)] = time.monotonic()
            return len(updates)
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


_KW_TOKEN_RE = re.compile(r'-?"[^"]+"|[^\s]+')


def _parse_keyword_groups(
    keyword_query: str | None = None,
    terms: list[str] | None = None,
) -> list[list[tuple[bool, str]]]:
    """
    Zerlegt eine Suchanfrage in OR-Gruppen aus (is_negated, term_lower)-Paaren.
    Unterstützt:
    - Leerzeichen als implizites AND: `SNB Zins`
    - `OR` als Oder-Verknüpfung: `SNB OR EZB`
    - Anführungszeichen für exakte Phrasen: `"Zinssenkung SNB"`
    - Vorangestelltes `-` zum Ausschliessen: `-Immobilien`
    """
    if terms is not None and not keyword_query:
        clean = [t.strip().lower() for t in terms if t and t.strip()]
        return [[(False, t) for t in clean]] if clean else []

    raw = (keyword_query or "").strip()
    if not raw:
        return []

    tokens = _KW_TOKEN_RE.findall(raw)
    groups: list[list[tuple[bool, str]]] = [[]]
    for tok in tokens:
        if tok == "OR" or tok == "||":
            if groups[-1]:
                groups.append([])
            continue
        neg = tok.startswith("-") and len(tok) > 1
        clean_tok = tok[1:] if neg else tok
        if len(clean_tok) >= 2 and clean_tok.startswith('"') and clean_tok.endswith('"'):
            clean_tok = clean_tok[1:-1]
        clean_tok = clean_tok.strip().lower()
        if clean_tok:
            groups[-1].append((neg, clean_tok))

    return [g for g in groups if g]


def _build_filtered_where(
    *,
    publication_date: str | None = None,
    author: str | None = None,
    company_key: str | None = None,
    terms: list[str] | None = None,
    keyword_query: str | None = None,
    cutoff_iso: str | None = None,
) -> tuple[list[str], list[Any], str | None]:
    """Baut die gemeinsame WHERE-Klausel für Block-Abfragen, Zählungen und Facetten."""
    params: list[Any] = []
    where_clauses: list[str] = []
    fts_expr_for_rank: str | None = None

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

    groups = _parse_keyword_groups(keyword_query=keyword_query, terms=terms)
    if groups:
        group_sqls: list[str] = []
        group_params: list[Any] = []
        all_positive_fts: list[str] = []

        for grp in groups:
            sub_clauses: list[str] = []
            pos_fts_tokens: list[str] = []
            for neg, term in grp:
                if neg:
                    sub_clauses.append("INSTR(b.searchable_lower, ?) = 0")
                    group_params.append(term)
                else:
                    toks = _FTS_TOKEN_RE.findall(term)
                    pos_fts_tokens.extend(toks)
                    sub_clauses.append("INSTR(b.searchable_lower, ?) > 0")
                    group_params.append(term)

            if pos_fts_tokens and len(groups) == 1:
                fts_expr = " AND ".join(f'"{tok}"*' for tok in pos_fts_tokens)
                sub_clauses.insert(
                    0,
                    "b.block_uid IN (SELECT block_uid FROM blocks_fts WHERE blocks_fts MATCH ?)",
                )
                group_params.insert(0, fts_expr)
                fts_expr_for_rank = fts_expr
            elif pos_fts_tokens:
                all_positive_fts.append(" AND ".join(f'"{tok}"*' for tok in pos_fts_tokens))

            if sub_clauses:
                group_sqls.append("(" + " AND ".join(sub_clauses) + ")")

        if group_sqls:
            if len(group_sqls) > 1 and len(all_positive_fts) == len(group_sqls):
                combined_fts = " OR ".join(f"({expr})" for expr in all_positive_fts)
                where_clauses.append(
                    "b.block_uid IN (SELECT block_uid FROM blocks_fts WHERE blocks_fts MATCH ?)"
                )
                params.append(combined_fts)
                fts_expr_for_rank = combined_fts
            where_clauses.append("(" + " OR ".join(group_sqls) + ")")
            params.extend(group_params)

    if cutoff_iso and where_clauses:
        where_clauses.append("b.publication_date >= ?")
        params.append(cutoff_iso)

    return where_clauses, params, fts_expr_for_rank


def query_dates(
    cutoff_iso: str | None = None,
    *,
    base_dir: Path | None = None,
) -> list[str]:
    """Listet alle verfügbaren Publikationsdaten (optional im Zeitraum) absteigend."""
    db_path = sync_index(base_dir)
    where = "WHERE publication_date != ''"
    params: list[Any] = []
    if cutoff_iso:
        where += " AND publication_date >= ?"
        params.append(cutoff_iso)

    sql = f"""
        SELECT DISTINCT publication_date
        FROM docs_meta
        {where}
        ORDER BY publication_date DESC
    """
    with _DB_LOCK:
        conn = _connect(db_path)
        try:
            rows = conn.execute(sql, params).fetchall()
            return [str(r["publication_date"]) for r in rows]
        finally:
            conn.close()


def query_authors(
    cutoff_iso: str | None = None,
    *,
    sort_by: str = "alpha_asc",
    publication_date: str | None = None,
    company_key: str | None = None,
    keyword_query: str | None = None,
    base_dir: Path | None = None,
) -> list[dict[str, Any]]:
    db_path = sync_index(base_dir)
    where_clauses, params, _ = _build_filtered_where(
        publication_date=publication_date,
        company_key=company_key,
        keyword_query=keyword_query,
        cutoff_iso=cutoff_iso,
    )
    where_clauses.insert(0, "b.author != ''")
    if cutoff_iso and len(where_clauses) == 1:
        where_clauses.append("b.publication_date >= ?")
        params.append(cutoff_iso)

    order = _order_sql("MIN(b.author)", sort_by)
    sql = f"""
        SELECT MIN(b.author) AS author, COUNT(*) AS cnt
        FROM blocks_meta b
        WHERE {' AND '.join(where_clauses)}
        GROUP BY b.author_lower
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
    publication_date: str | None = None,
    author: str | None = None,
    keyword_query: str | None = None,
    base_dir: Path | None = None,
) -> list[dict[str, Any]]:
    db_path = sync_index(base_dir)
    where_clauses, params, _ = _build_filtered_where(
        publication_date=publication_date,
        author=author,
        keyword_query=keyword_query,
        cutoff_iso=cutoff_iso,
    )
    where_clauses.insert(0, "b.kind = 'company' AND b.company_key != ''")
    if cutoff_iso and len(where_clauses) == 1:
        where_clauses.append("b.publication_date >= ?")
        params.append(cutoff_iso)

    order = _order_sql("MIN(b.company_name)", sort_by)
    sql = f"""
        SELECT b.company_key, MIN(b.company_name) AS company_name, MAX(b.isin) AS isin, COUNT(*) AS cnt
        FROM blocks_meta b
        WHERE {' AND '.join(where_clauses)}
        GROUP BY b.company_key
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
) -> list[dict[str, Any]]:
    clean = (author or "").strip()
    if not clean:
        return []
    return query_blocks_filtered(author=clean, cutoff_iso=cutoff_iso, base_dir=base_dir)


def query_blocks_by_company(
    company_key: str,
    cutoff_iso: str | None = None,
    *,
    base_dir: Path | None = None,
) -> list[dict[str, Any]]:
    clean = (company_key or "").strip()
    if not clean:
        return []
    return query_blocks_filtered(company_key=clean, cutoff_iso=cutoff_iso, base_dir=base_dir)


def query_blocks_by_keyword(
    terms: list[str],
    cutoff_iso: str | None = None,
    *,
    base_dir: Path | None = None,
) -> list[dict[str, Any]]:
    if not [t for t in terms if t and t.strip()]:
        return []
    return query_blocks_filtered(terms=terms, cutoff_iso=cutoff_iso, base_dir=base_dir)


def count_blocks_filtered(
    *,
    publication_date: str | None = None,
    author: str | None = None,
    company_key: str | None = None,
    terms: list[str] | None = None,
    keyword_query: str | None = None,
    cutoff_iso: str | None = None,
    base_dir: Path | None = None,
) -> int:
    """Zählt die Treffer für eine kombinierte Filter-Abfrage ohne JSON-Deserialisierung."""
    db_path = sync_index(base_dir)
    where_clauses, params, _ = _build_filtered_where(
        publication_date=publication_date,
        author=author,
        company_key=company_key,
        terms=terms,
        keyword_query=keyword_query,
        cutoff_iso=cutoff_iso,
    )
    if not where_clauses:
        return 0
    sql = f"SELECT COUNT(*) AS cnt FROM blocks_meta b WHERE {' AND '.join(where_clauses)}"
    with _DB_LOCK:
        conn = _connect(db_path)
        try:
            row = conn.execute(sql, params).fetchone()
            return int(row["cnt"]) if row else 0
        finally:
            conn.close()


def query_blocks_filtered(
    *,
    publication_date: str | None = None,
    author: str | None = None,
    company_key: str | None = None,
    terms: list[str] | None = None,
    keyword_query: str | None = None,
    cutoff_iso: str | None = None,
    limit: int | None = None,
    sort_by: str = "date_desc",
    base_dir: Path | None = None,
) -> list[dict[str, Any]]:
    """Kombinierte Filter-Abfrage über Datum, Autor, Unternehmen und Schlagwörter."""
    db_path = sync_index(base_dir)
    where_clauses, params, fts_expr = _build_filtered_where(
        publication_date=publication_date,
        author=author,
        company_key=company_key,
        terms=terms,
        keyword_query=keyword_query,
        cutoff_iso=cutoff_iso,
    )
    if not where_clauses:
        return []

    limit_sql = ""
    if limit is not None and limit > 0:
        limit_sql = " LIMIT ?"

    if sort_by == "relevance" and fts_expr:
        sql = f"""
            SELECT b.doc_id, b.kind, b.publication_date, b.block_json
            FROM blocks_meta b
            JOIN blocks_fts f ON f.block_uid = b.block_uid
            WHERE f.blocks_fts MATCH ? AND {' AND '.join(where_clauses)}
            ORDER BY bm25(blocks_fts), b.publication_date DESC, b.doc_id DESC, b.block_order ASC{limit_sql}
        """
        exec_params: list[Any] = [fts_expr, *params]
    else:
        sql = f"""
            SELECT b.doc_id, b.kind, b.publication_date, b.block_json
            FROM blocks_meta b
            WHERE {' AND '.join(where_clauses)}
            ORDER BY b.publication_date DESC, b.doc_id DESC, b.block_order ASC{limit_sql}
        """
        exec_params = list(params)

    if limit_sql:
        exec_params.append(int(limit))

    with _DB_LOCK:
        conn = _connect(db_path)
        try:
            return [dict(r) for r in conn.execute(sql, exec_params).fetchall()]
        finally:
            conn.close()


def query_missing_author_blocks(base_dir: Path | None = None) -> list[dict[str, Any]]:
    """Listet alle Artikelblöcke (Unternehmen & Makro) ohne gesetzten Autor."""
    db_path = sync_index(base_dir)
    sql = """
        SELECT block_uid, doc_id, kind, block_order, publication_date,
               company_key, company_name, isin, headline
        FROM blocks_meta
        WHERE author_lower = ''
        ORDER BY publication_date DESC, doc_id DESC, block_order ASC
    """
    with _DB_LOCK:
        conn = _connect(db_path)
        try:
            return [dict(r) for r in conn.execute(sql).fetchall()]
        finally:
            conn.close()


def query_top_author_by_company(base_dir: Path | None = None) -> dict[str, str]:
    """Ermittelt pro Unternehmen (company_key) den häufigsten Autor."""
    db_path = sync_index(base_dir)
    sql = """
        SELECT company_key, MIN(author) AS author, COUNT(*) AS cnt
        FROM blocks_meta
        WHERE kind = 'company' AND company_key != '' AND author != ''
        GROUP BY company_key, author_lower
        ORDER BY company_key ASC, cnt DESC, LOWER(MIN(author)) ASC
    """
    out: dict[str, str] = {}
    with _DB_LOCK:
        conn = _connect(db_path)
        try:
            for r in conn.execute(sql).fetchall():
                key = str(r["company_key"])
                if key not in out:
                    out[key] = str(r["author"])
            return out
        finally:
            conn.close()


def query_top_macro_author(base_dir: Path | None = None) -> str:
    """Ermittelt den häufigsten Autor im Bereich Fokus & Makro."""
    db_path = sync_index(base_dir)
    sql = """
        SELECT MIN(author) AS author, COUNT(*) AS cnt
        FROM blocks_meta
        WHERE kind = 'macro' AND author != ''
        GROUP BY author_lower
        ORDER BY cnt DESC, LOWER(MIN(author)) ASC
        LIMIT 1
    """
    with _DB_LOCK:
        conn = _connect(db_path)
        try:
            row = conn.execute(sql).fetchone()
            return str(row["author"]) if row else ""
        finally:
            conn.close()
