"""
Rating-Tracking & Stichtags-Snapshot-Service für LUKB-Morgeninfo.
Wertet alle importierten Unternehmens-Kommentare (`blocks_meta`, `kind = 'company'`)
chronologisch aus und berechnet den Rating-Stand per Stichtag sowie die Historie.
"""

from __future__ import annotations

import csv
import html
import io
import json
import math
from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Sequence

from database.repository import parse_flexible_date, query_timeseries_data, subtract_months
from services.chart_generator import _format_pretty_tick, _pretty_y_ticks
from services.company_mapping import get_linked_isins
from services.search_index import _DB_LOCK, _connect, sync_index


def rating_sort_score(rating: str) -> int:
    """Ordnet einem LUKB-Rating einen Sortier-Score zu (favorisiert=4 .. schwach=1, leer=-1)."""
    low = (rating or "").strip().lower()
    if not low:
        return -1
    if "favor" in low:
        return 4
    if low == "gut":
        return 3
    if low in ("neutral", "halten"):
        return 2
    if low in ("schwach", "unattraktiv", "reduzieren", "verkaufen"):
        return 1
    return 0


def classify_rating_change(previous_rating: str, new_rating: str) -> str:
    """Klassifiziert einen Rating-Wechsel als `'up'`, `'down'`, `'other'` oder `''`."""
    prev_clean = (previous_rating or "").strip()
    new_clean = (new_rating or "").strip()
    if not prev_clean or not new_clean or prev_clean.lower() == new_clean.lower():
        return ""
    prev_score = rating_sort_score(prev_clean)
    new_score = rating_sort_score(new_clean)
    if prev_score >= 1 and new_score >= 1:
        if new_score > prev_score:
            return "up"
        if new_score < prev_score:
            return "down"
    return "other"


def query_company_rating_observations(
    as_of_date: str | None = None,
    *,
    base_dir: Path | None = None,
) -> list[dict[str, Any]]:
    """
    Lädt alle Unternehmens-Kommentare chronologisch aufsteigend (optional bis inkl. `as_of_date`).
    """
    db_path = sync_index(base_dir)
    where = "WHERE kind = 'company' AND company_key != ''"
    params: list[Any] = []
    clean_date = (as_of_date or "").strip()
    if clean_date:
        where += " AND publication_date != '' AND publication_date <= ?"
        params.append(clean_date)

    sql = f"""
        SELECT doc_id, block_order, publication_date, company_key, company_name, isin,
               author, headline, block_json
        FROM blocks_meta
        {where}
        ORDER BY publication_date ASC, doc_id ASC, block_order ASC
    """
    with _DB_LOCK:
        conn = _connect(db_path)
        try:
            rows = conn.execute(sql, params).fetchall()
        finally:
            conn.close()

    observations: list[dict[str, Any]] = []
    for r in rows:
        try:
            payload = json.loads(r["block_json"])
        except Exception:
            payload = {}
        rating = str(payload.get("rating") or "").strip()
        price = str(payload.get("price") or "").strip()
        observations.append(
            {
                "doc_id": str(r["doc_id"]),
                "block_order": int(r["block_order"]),
                "publication_date": str(r["publication_date"]),
                "company_key": str(r["company_key"]),
                "company_name": str(r["company_name"] or payload.get("company_name") or r["company_key"]),
                "isin": str(r["isin"] or payload.get("isin") or ""),
                "rating": rating,
                "price": price,
                "author": str(r["author"] or payload.get("author") or ""),
                "headline": str(r["headline"] or payload.get("headline") or ""),
            }
        )
    return observations


def build_rating_dashboard_data(
    as_of_date: str | None = None,
    *,
    base_dir: Path | None = None,
) -> dict[str, Any]:
    """
    Berechnet aus allen Unternehmens-Kommentaren bis `as_of_date`:
    - `snapshots`: aktueller Stand je Unternehmen per Stichtag
    - `history`: chronologische Historie (neueste zuerst) inkl. Wechsel-Markierung
    - `summary`: KPIs & Rating-Verteilung
    """
    observations = query_company_rating_observations(as_of_date=as_of_date, base_dir=base_dir)
    by_company: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for obs in observations:
        by_company[obs["company_key"]].append(obs)

    snapshots: list[dict[str, Any]] = []
    history_asc: list[dict[str, Any]] = []
    total_changes = 0

    for comp_key, comp_obs in by_company.items():
        distinct_ratings: list[tuple[str, str]] = []  # (rating, date)
        last_seen_rating = ""

        for obs in comp_obs:
            r_val = obs["rating"]
            prev_r = last_seen_rating
            is_change = False
            if r_val:
                if last_seen_rating and r_val.lower() != last_seen_rating.lower():
                    is_change = True
                    total_changes += 1
                if not distinct_ratings or distinct_ratings[-1][0].lower() != r_val.lower():
                    distinct_ratings.append((r_val, obs["publication_date"]))
                last_seen_rating = r_val

            history_asc.append(
                {
                    **obs,
                    "previous_rating": prev_r if is_change else "",
                    "is_change": is_change,
                    "change_direction": classify_rating_change(prev_r, r_val) if is_change else "",
                }
            )

        latest = comp_obs[-1]
        rated_obs = [o for o in comp_obs if o["rating"]]
        latest_rated = rated_obs[-1] if rated_obs else latest

        current_rating = distinct_ratings[-1][0] if distinct_ratings else ""
        previous_rating = distinct_ratings[-2][0] if len(distinct_ratings) >= 2 else ""
        last_change_date = distinct_ratings[-1][1] if len(distinct_ratings) >= 2 else ""

        snapshots.append(
            {
                "company_key": comp_key,
                "company_name": latest_rated["company_name"] or latest["company_name"],
                "isin": latest_rated["isin"] or latest["isin"],
                "current_rating": current_rating,
                "rating_score": rating_sort_score(current_rating),
                "previous_rating": previous_rating,
                "changed": bool(previous_rating),
                "change_direction": classify_rating_change(previous_rating, current_rating) if previous_rating else "",
                "last_change_date": last_change_date,
                "rating_date": latest_rated["publication_date"],
                "price": latest["price"] or latest_rated["price"],
                "author": latest["author"] or latest_rated["author"],
                "observations_count": len(comp_obs),
                "changes_count": max(0, len(distinct_ratings) - 1),
            }
        )

    snapshots.sort(key=lambda s: (s["company_name"].lower(), s["isin"]))
    history_desc = sorted(
        history_asc,
        key=lambda h: (h["publication_date"], h["doc_id"], -h["block_order"]),
        reverse=True,
    )

    dist_counter = Counter(
        s["current_rating"] if s["current_rating"] else "ohne Rating"
        for s in snapshots
    )

    return {
        "snapshots": snapshots,
        "history": history_desc,
        "summary": {
            "total_companies": len(snapshots),
            "total_observations": len(observations),
            "total_changes": total_changes,
            "rating_distribution": dict(sorted(dist_counter.items(), key=lambda kv: (-kv[1], kv[0].lower()))),
        },
    }


def export_rating_snapshot_csv(
    as_of_date: str | None = None,
    *,
    base_dir: Path | None = None,
) -> bytes:
    """Exportiert den Stichtags-Snapshot aller Unternehmen als UTF-8-SIG CSV (Semikolon-getrennt)."""
    data = build_rating_dashboard_data(as_of_date=as_of_date, base_dir=base_dir)
    buf = io.StringIO()
    writer = csv.writer(buf, delimiter=";", lineterminator="\n")
    writer.writerow(
        [
            "Unternehmen",
            "ISIN",
            "Aktuelles_Rating",
            "Vorheriges_Rating",
            "Letzte_Aenderung",
            "Stand_Datum",
            "Kurs",
            "Autor",
            "Anzahl_Kommentare",
            "Anzahl_Wechsel",
        ]
    )
    for s in data["snapshots"]:
        writer.writerow(
            [
                s["company_name"],
                s["isin"],
                s["current_rating"],
                s["previous_rating"],
                s["last_change_date"],
                s["rating_date"],
                s["price"],
                s["author"],
                s["observations_count"],
                s["changes_count"],
            ]
        )
    return buf.getvalue().encode("utf-8-sig")


def export_rating_history_csv(
    as_of_date: str | None = None,
    *,
    base_dir: Path | None = None,
) -> bytes:
    """Exportiert die gesamte Rating-Historie aller Titel als UTF-8-SIG CSV (Semikolon-getrennt)."""
    data = build_rating_dashboard_data(as_of_date=as_of_date, base_dir=base_dir)
    buf = io.StringIO()
    writer = csv.writer(buf, delimiter=";", lineterminator="\n")
    writer.writerow(
        [
            "Datum",
            "Unternehmen",
            "ISIN",
            "Rating",
            "Vorheriges_Rating",
            "Rating_Wechsel",
            "Kurs",
            "Autor",
            "Headline",
            "Dokument_ID",
        ]
    )
    for h in data["history"]:
        writer.writerow(
            [
                h["publication_date"],
                h["company_name"],
                h["isin"],
                h["rating"],
                h["previous_rating"],
                "Ja" if h["is_change"] else "Nein",
                h["price"],
                h["author"],
                h["headline"],
                h["doc_id"],
            ]
        )
    return buf.getvalue().encode("utf-8-sig")


def _rating_phase_palette(rating: str) -> tuple[str, str, str]:
    """Gibt `(fill_hex, stroke_hex, text_hex)` für ein LUKB-Rating zurück."""
    low = (rating or "").strip().lower()
    if "favor" in low:
        return "#DCFCE7", "#16A34A", "#166534"
    if low == "gut":
        return "#E0F2FE", "#0284C7", "#075985"
    if low in ("neutral", "halten"):
        return "#FEF3C7", "#D97706", "#92400E"
    if low in ("schwach", "unattraktiv", "reduzieren", "verkaufen"):
        return "#FEE2E2", "#DC2626", "#991B1B"
    return "#E2E8F0", "#64748B", "#334155"


def compute_rating_phases(
    observations: Sequence[dict[str, Any]],
    *,
    end_date: date | None = None,
) -> list[dict[str, Any]]:
    """
    Berechnet zusammenhängende Rating-Phasen `(rating, start_date, end_date)`
    aus chronologischen Unternehmens-Beobachtungen.
    """
    phases: list[dict[str, Any]] = []
    for obs in observations:
        r_val = str(obs.get("rating") or "").strip()
        dt = parse_flexible_date(obs.get("publication_date"))
        if not r_val or dt is None:
            continue
        if not phases:
            phases.append({"rating": r_val, "start_date": dt, "end_date": dt})
        elif phases[-1]["rating"].lower() != r_val.lower():
            phases[-1]["end_date"] = dt
            phases.append({"rating": r_val, "start_date": dt, "end_date": dt})
        else:
            phases[-1]["end_date"] = dt

    if phases and end_date is not None and end_date > phases[-1]["end_date"]:
        phases[-1]["end_date"] = end_date
    return phases


def render_rating_phase_chart_svg(
    isin: str,
    company_name: str,
    observations: Sequence[dict[str, Any]],
    *,
    as_of_date: str | None = None,
    points_override: Sequence[tuple[date, float]] | None = None,
) -> str | None:
    """
    Rendert einen interaktiven/responsiven Kurschart (SVG) für `isin` mit farblich
    hinterlegten Rating-Phasen. Gibt `None` zurück, wenn < 2 Kursdatenpunkte vorliegen.
    """
    clean_isin = (isin or "").strip().upper()
    if not clean_isin and points_override is None:
        return None

    ref_dt = parse_flexible_date(as_of_date) or date.today()
    obs_dates = [
        d for d in (parse_flexible_date(o.get("publication_date")) for o in observations) if d is not None
    ]
    earliest_obs = min(obs_dates) if obs_dates else ref_dt
    start_dt = min(subtract_months(ref_dt, 12), earliest_obs - timedelta(days=14))

    if points_override is not None:
        pts = [
            (d, float(v))
            for d, v in points_override
            if isinstance(d, date) and d <= ref_dt and math.isfinite(float(v))
        ]
    else:
        linked_isins = get_linked_isins(clean_isin, company_name)
        ts_map = query_timeseries_data(linked_isins, start_date=start_dt, end_date=ref_dt)
        merged_by_date: dict[date, float] = {}
        # Rückwärts iterieren, damit die primäre ISIN (Index 0) bei Überschneidungen gewinnt
        for sym in reversed(linked_isins):
            for d, v in ts_map.get(sym, {}).get("points", []):
                if isinstance(d, date) and math.isfinite(float(v)):
                    merged_by_date[d] = float(v)
        pts = sorted(merged_by_date.items(), key=lambda item: item[0])

    if len(pts) < 2:
        return None
    pts.sort(key=lambda item: item[0])

    first_date, first_val = pts[0]
    last_date, last_val = pts[-1]
    phases = compute_rating_phases(observations, end_date=max(last_date, ref_dt))

    perf_text = ""
    perf_color = "#5A687C"
    if abs(first_val) > 1e-12:
        pct = ((last_val - first_val) / abs(first_val)) * 100.0
        sign = "+" if pct >= 0 else ""
        perf_text = f"{sign}{pct:.1f}%"
        perf_color = "#15803D" if pct >= 0 else "#B91C1C"

    raw_vals = [v for _, v in pts]
    lo, hi, y_tick_vals, y_step = _pretty_y_ticks(min(raw_vals), max(raw_vals), min_ticks=4, max_ticks=6)
    y_span = max(hi - lo, 1e-9)
    y_tick_strs = [_format_pretty_tick(v, y_step) for v in y_tick_vals]
    max_lbl_chars = max((len(s) for s in y_tick_strs), default=3)

    w = 720.0
    h = 230.0
    plot_l = round(min(64.0, max(36.0, max_lbl_chars * 7.2 + 12.0)), 1)
    plot_r = w - 16.0
    plot_t = 34.0
    plot_b = h - 30.0
    plot_w = plot_r - plot_l
    plot_h = plot_b - plot_t

    total_days = max((last_date - first_date).days, 1)

    def _x(dt: date) -> float:
        clamped = max(first_date, min(last_date, dt))
        return plot_l + ((clamped - first_date).days / total_days) * plot_w

    def _y(val: float) -> float:
        return plot_b - ((val - lo) / y_span) * plot_h

    # Farbige Rating-Phasen-Hintergründe
    phase_rects: list[str] = []
    phase_labels: list[str] = []
    seen_legend: list[tuple[str, str, str, str]] = []
    seen_ratings_lower: set[str] = set()

    for idx, ph in enumerate(phases):
        p_start = max(first_date, ph["start_date"])
        p_end = min(last_date, ph["end_date"])
        if p_end < first_date or p_start > last_date:
            continue
        x1 = _x(p_start)
        x2 = _x(p_end)
        if x2 - x1 < 4.0:
            x1 = max(plot_l, x2 - 4.0)
        fill_c, stroke_c, text_c = _rating_phase_palette(ph["rating"])
        phase_rects.append(
            f'<rect x="{x1:.1f}" y="{plot_t:.1f}" width="{(x2 - x1):.1f}" height="{plot_h:.1f}" '
            f'fill="{fill_c}" fill-opacity="0.65"/>'
        )
        if idx > 0 and ph["start_date"] > first_date and ph["start_date"] <= last_date:
            phase_rects.append(
                f'<line x1="{x1:.1f}" y1="{plot_t:.1f}" x2="{x1:.1f}" y2="{plot_b:.1f}" '
                f'stroke="{stroke_c}" stroke-width="1.2" stroke-dasharray="3 3"/>'
            )
        if x2 - x1 >= 44.0:
            cx = (x1 + x2) / 2.0
            phase_labels.append(
                f'<text x="{cx:.1f}" y="{(plot_t + 13):.1f}" text-anchor="middle" '
                f'font-size="10" font-weight="600" fill="{text_c}">{html.escape(ph["rating"])}</text>'
            )
        r_low = ph["rating"].lower()
        if r_low not in seen_ratings_lower:
            seen_ratings_lower.add(r_low)
            seen_legend.append((ph["rating"], fill_c, stroke_c, text_c))

    if not phases:
        phase_labels.append(
            f'<text x="{(plot_l + 8):.1f}" y="{(plot_t + 13):.1f}" text-anchor="start" '
            f'font-size="10" fill="#64748B">Rating unbekannt (reiner Kursverlauf)</text>'
        )

    # Y-Grid & Ticks
    grid_parts: list[str] = []
    for t_val, t_str in zip(y_tick_vals, y_tick_strs):
        yy = _y(t_val)
        grid_parts.append(
            f'<line x1="{plot_l:.1f}" y1="{yy:.1f}" x2="{plot_r:.1f}" y2="{yy:.1f}" '
            f'stroke="#CBD5E1" stroke-width="0.7" stroke-opacity="0.7"/>'
        )
        grid_parts.append(
            f'<text x="{(plot_l - 6):.1f}" y="{(yy + 3.5):.1f}" text-anchor="end" '
            f'font-size="10" fill="#64748B">{html.escape(t_str)}</text>'
        )

    # Kurslinie
    coords = [f"{_x(d):.1f},{_y(v):.1f}" for d, v in pts]
    polyline = f'<polyline fill="none" stroke="#002855" stroke-width="2" stroke-linejoin="round" points="{" ".join(coords)}"/>'
    last_x, last_y = _x(last_date), _y(last_val)
    end_dot = f'<circle cx="{last_x:.1f}" cy="{last_y:.1f}" r="3.5" fill="#002855" stroke="#FFFFFF" stroke-width="1.2"/>'

    # Kalender-proportionale X-Achsen-Ticks an echten Monatsanfängen
    month_abbr = ("Jan", "Feb", "Mär", "Apr", "Mai", "Jun", "Jul", "Aug", "Sep", "Okt", "Nov", "Dez")
    if total_days <= 75:
        month_step = 1
    elif total_days <= 240:
        month_step = 1
    elif total_days <= 520:
        month_step = 2
    else:
        month_step = 3

    tick_dates: list[date] = []
    cur_m = date(first_date.year, first_date.month, 1)
    if cur_m < first_date:
        nm = cur_m.month + 1
        ny = cur_m.year + (1 if nm > 12 else 0)
        nm = 1 if nm > 12 else nm
        cur_m = date(ny, nm, 1)
    while cur_m <= last_date:
        tick_dates.append(cur_m)
        total_m = cur_m.year * 12 + (cur_m.month - 1) + month_step
        cur_m = date(total_m // 12, (total_m % 12) + 1, 1)

    x_tick_parts: list[str] = []
    last_lbl_x = -999.0
    for td in tick_dates:
        xx = _x(td)
        if xx - last_lbl_x < 48.0:
            continue
        if xx < plot_l + 18.0 or xx > plot_r - 18.0:
            continue
        last_lbl_x = xx
        lbl = f"{month_abbr[td.month - 1]} {str(td.year)[2:]}"
        x_tick_parts.append(
            f'<line x1="{xx:.1f}" y1="{plot_t:.1f}" x2="{xx:.1f}" y2="{plot_b:.1f}" '
            f'stroke="#E2E8F0" stroke-width="0.7"/>'
        )
        x_tick_parts.append(
            f'<line x1="{xx:.1f}" y1="{plot_b:.1f}" x2="{xx:.1f}" y2="{(plot_b + 4):.1f}" '
            f'stroke="#94A3B8" stroke-width="1"/>'
        )
        x_tick_parts.append(
            f'<text x="{xx:.1f}" y="{(h - 10):.1f}" text-anchor="middle" font-size="10" fill="#64748B">{lbl}</text>'
        )

    if not x_tick_parts:
        x_tick_parts.append(
            f'<text x="{plot_l:.1f}" y="{(h - 10):.1f}" text-anchor="start" font-size="10" fill="#64748B">{first_date.strftime("%d.%m.%Y")}</text>'
        )
        x_tick_parts.append(
            f'<text x="{plot_r:.1f}" y="{(h - 10):.1f}" text-anchor="end" font-size="10" fill="#64748B">{last_date.strftime("%d.%m.%Y")}</text>'
        )

    x_labels = "".join(x_tick_parts)

    title_str = f"{company_name} ({clean_isin})" if clean_isin else company_name
    header = (
        f'<text x="{plot_l:.1f}" y="20" font-size="12.5" font-weight="700" fill="#002855">{html.escape(title_str)}</text>'
        f'<text x="{plot_r:.1f}" y="20" text-anchor="end" font-size="12" font-weight="700" fill="{perf_color}">'
        f'{html.escape(perf_text)}</text>'
    )

    border = (
        f'<rect x="{plot_l:.1f}" y="{plot_t:.1f}" width="{plot_w:.1f}" height="{plot_h:.1f}" '
        f'fill="none" stroke="#CBD5E1" stroke-width="1"/>'
    )

    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {int(w)} {int(h)}" '
        f'style="width: 100%; height: auto; display: block; font-family: system-ui, -apple-system, sans-serif;">'
        f'<rect x="0" y="0" width="{int(w)}" height="{int(h)}" rx="6" fill="#FFFFFF"/>'
        f'{header}{"".join(phase_rects)}{"".join(grid_parts)}{border}{polyline}{end_dot}{"".join(phase_labels)}{x_labels}'
        f"</svg>"
    )
    return svg
