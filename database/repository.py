"""
Zeitreihen-Repository für `ts_db` (kompatibel mit LUKB Article-Editor).
Ermöglicht das batchweise Laden von Kurs-Zeitreihen über ISIN- oder Ticker-IDs.
"""

from __future__ import annotations

import logging
import math
import threading
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import func, select

from config import is_mssql_configured
from database.connection import Base, engine, get_db_session
from database.models import TimeSeriesModel

logger = logging.getLogger("lukb_morgeninfo.repository")

_INIT_LOCK = threading.Lock()
_DB_INITIALIZED = False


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


def query_timeseries_data(
    tickers: list[str],
    start_date: str | date | None = None,
    end_date: str | date | None = None,
) -> dict[str, dict[str, Any]]:
    """
    Liest Zeitreihen aus `ts_db` (Spalten: ticker, date, name, value) im Long-Format.
    Geeignet sowohl für klassische Ticker (z. B. `SMI`) als auch für ISIN-IDs (`CH0126881561`).
    Gibt ein Dictionary zurück, indiziert über die angefragte ID (Case-Insensitive Match):
    `{ "CH0126881561": {"ticker": "CH0126881561", "name": "Swiss Re AG", "points": [(date, float), ...]} }`
    """
    ensure_timeseries_db_initialized()

    cleaned = [str(t).strip() for t in tickers if t and str(t).strip()]
    if not cleaned:
        return {}

    upper_map = {t.upper(): t for t in cleaned}
    start_dt = parse_flexible_date(start_date)
    end_dt = parse_flexible_date(end_date)
    if start_dt is not None and end_dt is not None and start_dt > end_dt:
        return {}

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
