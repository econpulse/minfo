"""
Zeitreihen-Repository für `ts_db` (kompatibel mit LUKB Article-Editor).
Ermöglicht das batchweise Laden von Kurs-Zeitreihen über ISIN- oder Ticker-IDs.
"""

from __future__ import annotations

import logging
import math
import threading
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import func, select

from config import TIMESERIES_PARQUET_PATH, is_mssql_configured
from database.connection import Base, engine, get_db_session
from database.models import TimeSeriesModel

logger = logging.getLogger("lukb_morgeninfo.repository")

_INIT_LOCK = threading.Lock()
_DB_INITIALIZED = False

_PARQUET_CACHE_LOCK = threading.Lock()
_PARQUET_CACHE_KEY: tuple[str, int, int] | None = None
_PARQUET_CACHE_INDEX: dict[str, dict[str, Any]] | None = None


def parse_flexible_date(val: Any) -> date | None:
    """Parst ISO-, CH- (`dd.mm.yyyy`) oder US-Datumsstrings sowie date/datetime-Objekte."""
    if val is None:
        return None
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    if not isinstance(val, str):
        return None

    s = val.strip()
    if not s:
        return None

    for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%Y/%m/%d", "%m/%d/%Y"):
        try:
            return datetime.strptime(s[:10], fmt).date()
        except ValueError:
            continue
    return None


def subtract_months(ref_date: date, months: int) -> date:
    """Berechnet das Startdatum `months` Monate vor `ref_date` ohne externe Abhängigkeiten."""
    if months <= 0:
        return ref_date
    total_months = ref_date.year * 12 + (ref_date.month - 1) - months
    year = total_months // 12
    month = (total_months % 12) + 1
    # Monatsende-Clamping (z. B. 31. März - 1 Monat -> 28./29. Feb)
    import calendar

    last_day = calendar.monthrange(year, month)[1]
    day = min(ref_date.day, last_day)
    return date(year, month, day)


def _seed_sample_isin_timeseries() -> None:
    """
    Befüllt die lokale SQLite-Fallback-DB mit realistischen 15-Monats-Kursdaten für die
    Beispiel-ISINs aus `LUKB-Morgeninfo.pdf`, falls `ts_db` noch leer ist.
    Wird bei produktiver MSSQL-Konfiguration niemals ausgeführt.
    """
    with get_db_session() as session:
        existing = session.execute(select(TimeSeriesModel.ticker).limit(1)).first()
        if existing is not None:
            return

        end_dt = date(2026, 12, 4)
        start_dt = date(2025, 9, 1)
        # Wöchentliche Handelstage (Freitage) über ~15 Monate
        dates: list[date] = []
        cur = start_dt
        while cur <= end_dt:
            if cur.weekday() < 5 and (cur - start_dt).days % 3 == 0:
                dates.append(cur)
            cur += timedelta(days=1)
        if dates[-1] != end_dt:
            dates.append(end_dt)

        # Deterministische, realistische Kursverläufe endend bei den Kursen im Beispiel-PDF
        sample_specs = [
            ("CH0126881561", "Swiss Re AG", 114.2, 152.6, 0.018, 1.3),
            ("FR0000131906", "Renault SA", 31.8, 27.25, 0.025, 2.1),
            ("GB0007980591", "BP PLC", 482.0, 569.5, 0.022, 0.7),
            ("LU0210531983", "JPM Europe Strategic Value A", 31.4, 35.04, 0.012, 3.0),
        ]

        rows: list[TimeSeriesModel] = []
        n = max(1, len(dates) - 1)
        for isin, name, p_start, p_end, amp, phase in sample_specs:
            for idx, dt in enumerate(dates):
                t = idx / n
                trend = p_start + (p_end - p_start) * t
                wave = (
                    math.sin(t * 4.5 * math.pi + phase) * 0.65
                    + math.cos(t * 9.0 * math.pi + phase * 0.5) * 0.35
                )
                # Endpunkt exakt treffen
                damp = math.sin(t * math.pi)
                val = round(trend * (1.0 + amp * wave * damp), 2)
                if idx == n:
                    val = p_end
                rows.append(TimeSeriesModel(ticker=isin, date=dt, name=name, value=val))

        session.add_all(rows)
        logger.info("Lokale SQLite-Fallback-DB mit %d Beispiel-Kursdatenpunkte für 4 ISINs initialisiert.", len(rows))


def ensure_timeseries_db_initialized() -> None:
    """Initialisiert bei lokalem SQLite-Fallback Schema und Beispieldaten (einmalig)."""
    global _DB_INITIALIZED
    if _DB_INITIALIZED:
        return
    with _INIT_LOCK:
        if _DB_INITIALIZED:
            return
        if not is_mssql_configured():
            try:
                Base.metadata.create_all(bind=engine)
                _seed_sample_isin_timeseries()
            except Exception as exc:
                logger.warning("Konnte lokale SQLite-Zeitreihen-DB nicht initialisieren: %s", exc)
        _DB_INITIALIZED = True


def _load_parquet_index(parquet_path: Path) -> dict[str, dict[str, Any]]:
    """
    Lädt und indexiert eine Parquet-Datei nach Uppercase-ISIN in den Arbeitsspeicher
    und invalidiert automatisch, sobald sich Datei-Pfad, mtime oder Grösse ändern.
    """
    global _PARQUET_CACHE_KEY, _PARQUET_CACHE_INDEX
    try:
        st = parquet_path.stat()
        cache_key = (str(parquet_path.resolve()), st.st_mtime_ns, st.st_size)
    except OSError:
        return {}

    with _PARQUET_CACHE_LOCK:
        if _PARQUET_CACHE_KEY == cache_key and _PARQUET_CACHE_INDEX is not None:
            return _PARQUET_CACHE_INDEX

    try:
        import pyarrow.parquet as pq
    except ImportError as exc:
        logger.warning("pyarrow nicht installiert – Parquet-Datei %s kann nicht gelesen werden: %s", parquet_path, exc)
        return {}

    try:
        pf = pq.ParquetFile(parquet_path)
        col_lookup = {name.strip().lower(): name for name in pf.schema_arrow.names}
        isin_col = col_lookup.get("isin") or col_lookup.get("ticker")
        date_col = col_lookup.get("date")
        value_col = col_lookup.get("value")
        name_col = col_lookup.get("name")

        if not (isin_col and date_col and value_col):
            logger.warning(
                "Parquet-Datei %s fehlen erwartete Spalten (isin/date/value); vorhanden: %s",
                parquet_path,
                pf.schema_arrow.names,
            )
            return {}

        cols_to_read = [isin_col, date_col, value_col]
        if name_col:
            cols_to_read.append(name_col)

        table = pf.read(columns=cols_to_read)
        data_dict = table.to_pydict()
    except Exception as exc:
        logger.warning("Fehler beim Lesen der Parquet-Datei %s: %s", parquet_path, exc)
        return {}

    isins_list = data_dict.get(isin_col, [])
    dates_list = data_dict.get(date_col, [])
    values_list = data_dict.get(value_col, [])
    names_list = data_dict.get(name_col, []) if name_col else [None] * len(isins_list)

    by_upper: dict[str, dict[date, float]] = {}
    meta_by_upper: dict[str, tuple[str, str]] = {}

    for raw_isin, raw_dt, raw_val, raw_name in zip(isins_list, dates_list, values_list, names_list):
        if raw_isin is None or raw_val is None:
            continue
        try:
            fval = float(raw_val)
            if math.isnan(fval) or math.isinf(fval):
                continue
        except (TypeError, ValueError):
            continue

        dt = parse_flexible_date(raw_dt)
        if dt is None:
            continue

        isin_clean = str(raw_isin).strip()
        if not isin_clean:
            continue
        u_key = isin_clean.upper()
        name_clean = str(raw_name or "").strip()

        if u_key not in by_upper:
            by_upper[u_key] = {}
            meta_by_upper[u_key] = (isin_clean, name_clean)
        elif not meta_by_upper[u_key][1] and name_clean:
            meta_by_upper[u_key] = (meta_by_upper[u_key][0], name_clean)

        by_upper[u_key][dt] = fval

    index: dict[str, dict[str, Any]] = {}
    for u_key, pts_map in by_upper.items():
        if not pts_map:
            continue
        db_ticker, db_name = meta_by_upper[u_key]
        index[u_key] = {
            "ticker": db_ticker,
            "name": db_name or db_ticker,
            "points": sorted(pts_map.items(), key=lambda x: x[0]),
        }

    with _PARQUET_CACHE_LOCK:
        _PARQUET_CACHE_KEY = cache_key
        _PARQUET_CACHE_INDEX = index
    return index


def _query_timeseries_from_parquet(
    parquet_path: Path,
    upper_map: dict[str, str],
    start_dt: date | None,
    end_dt: date | None,
) -> dict[str, dict[str, Any]]:
    """
    Liest Zeitreihen aus dem In-Memory-Parquet-Index (mit mtime-Invalidierung).
    Gibt nur Treffer für tatsächlich vorhandene ISINs zurück.
    """
    index = _load_parquet_index(parquet_path)
    if not index:
        return {}

    result: dict[str, dict[str, Any]] = {}
    for u_key, req_ticker in upper_map.items():
        base_entry = index.get(u_key)
        if not base_entry:
            continue
        pts = base_entry["points"]
        if start_dt is not None or end_dt is not None:
            pts = [
                (dt, val)
                for dt, val in pts
                if (start_dt is None or dt >= start_dt) and (end_dt is None or dt <= end_dt)
            ]
        if not pts:
            continue
        entry = {
            "ticker": base_entry["ticker"],
            "name": base_entry["name"],
            "points": pts,
        }
        result[req_ticker] = entry
        result[u_key] = entry

    return result


def query_timeseries_data(
    tickers: list[str],
    start_date: str | date | None = None,
    end_date: str | date | None = None,
    parquet_path: Path | None = None,
) -> dict[str, dict[str, Any]]:
    """
    Liest Zeitreihen primär aus `Zeitreihen.parquet` (falls vorhanden),
    andernfalls aus `ts_db` (Spalten: ticker, date, name, value) im Long-Format.
    Geeignet sowohl für klassische Ticker (z. B. `SMI`) als auch für ISIN-IDs (`CH0126881561`).
    Gibt ein Dictionary zurück, indiziert über die angefragte ID (Case-Insensitive Match):
    `{ "CH0126881561": {"ticker": "CH0126881561", "name": "Swiss Re AG", "points": [(date, float), ...]} }`
    """
    cleaned = [str(t).strip() for t in tickers if t and str(t).strip()]
    if not cleaned:
        return {}

    upper_map = {t.upper(): t for t in cleaned}
    start_dt = parse_flexible_date(start_date)
    end_dt = parse_flexible_date(end_date)
    if start_dt is not None and end_dt is not None and start_dt > end_dt:
        return {}

    target_parquet = parquet_path if parquet_path is not None else TIMESERIES_PARQUET_PATH
    if target_parquet.exists() and target_parquet.is_file():
        return _query_timeseries_from_parquet(target_parquet, upper_map, start_dt, end_dt)

    ensure_timeseries_db_initialized()

    # MSSQL DATETIME/DATE-Kompatibilität
    if start_dt is not None and start_dt < date(1753, 1, 1):
        start_dt = date(1753, 1, 1)
    if end_dt is not None and end_dt < date(1753, 1, 1):
        return {}

    result: dict[str, dict[str, Any]] = {}
    try:
        with get_db_session() as session:
            stmt = select(
                TimeSeriesModel.ticker,
                TimeSeriesModel.date,
                TimeSeriesModel.name,
                TimeSeriesModel.value,
            ).where(func.upper(TimeSeriesModel.ticker).in_(list(upper_map.keys())))

            if start_dt is not None:
                stmt = stmt.where(TimeSeriesModel.date >= start_dt)
            if end_dt is not None:
                stmt = stmt.where(TimeSeriesModel.date <= end_dt)

            stmt = stmt.order_by(TimeSeriesModel.date.asc())
            rows = session.execute(stmt).all()
    except Exception as exc:
        logger.warning("Zeitreihen-Abfrage fehlgeschlagen (tickers=%s, start=%s, end=%s): %s", cleaned, start_dt, end_dt, exc)
        return {}

    by_upper: dict[str, dict[date, float]] = {}
    meta_by_upper: dict[str, tuple[str, str]] = {}

    for r in rows:
        if not r.ticker or r.value is None:
            continue
        try:
            fval = float(r.value)
            if math.isnan(fval) or math.isinf(fval):
                continue
        except (TypeError, ValueError):
            continue

        dt = parse_flexible_date(r.date)
        if dt is None:
            continue
        if start_dt is not None and dt < start_dt:
            continue
        if end_dt is not None and dt > end_dt:
            continue

        u_key = str(r.ticker).strip().upper()
        if u_key not in by_upper:
            by_upper[u_key] = {}
            meta_by_upper[u_key] = (str(r.ticker).strip(), str(r.name or "").strip())
        elif not meta_by_upper[u_key][1] and r.name:
            meta_by_upper[u_key] = (meta_by_upper[u_key][0], str(r.name).strip())

        by_upper[u_key][dt] = fval

    for u_key, req_ticker in upper_map.items():
        if u_key in by_upper and by_upper[u_key]:
            db_ticker, db_name = meta_by_upper[u_key]
            sorted_pts = sorted(by_upper[u_key].items(), key=lambda x: x[0])
            entry = {
                "ticker": db_ticker,
                "name": db_name or db_ticker,
                "points": sorted_pts,
            }
            result[req_ticker] = entry
            result[u_key] = entry

    return result
