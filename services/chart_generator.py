"""
Kompakter LUKB Corporate Design SVG-Generator für ISIN-Kurscharts (12M Line-Chart).
Erzeugt verzögerungsfrei ohne externe Plotting-Abhängigkeiten druckfertige Vektor-SVGs
für die Einbettung in Typst-Templates (`klassisch` und `editorial_tufte`).
"""

from __future__ import annotations

import hashlib
import html
import math
from datetime import date, timedelta
from pathlib import Path
from typing import Sequence

from database.repository import parse_flexible_date, query_timeseries_data, subtract_months
from services.company_mapping import get_linked_isins, load_mappings

_FONT_STACK = "'Yoga Sans for LUKB', 'Yoga Sans for LUKB Light', Calibri, Arial, sans-serif"


def _format_pretty_tick(val: float, step: float) -> str:
    """Formatiert einen Pretty-Achsenwert passend zur Schrittweite im Schweizer Format."""
    if abs(val) < 1e-12:
        val = 0.0
    if step >= 1.0 - 1e-9 and abs(val - round(val)) < 1e-6:
        return f"{int(round(val)):,}".replace(",", "'")
    if step >= 0.1 - 1e-9:
        s = f"{val:,.1f}".replace(",", "'")
        return s[:-2] if s.endswith(".0") else s
    if step >= 0.01 - 1e-9:
        return f"{val:,.2f}".replace(",", "'")
    return f"{val:,.3f}".replace(",", "'")


def _pretty_y_ticks(
    y_min: float,
    y_max: float,
    *,
    min_ticks: int = 3,
    max_ticks: int = 5,
) -> tuple[float, float, list[float], float]:
    """
    Berechnet 'pretty' runde Y-Achsen-Ticks (mindestens 3, höchstens 5 Labels)
    nach dem Heckbert-/Wilkinson-Prinzip (1, 2, 2.5, 5 × 10^k).
    """
    if not (math.isfinite(y_min) and math.isfinite(y_max)):
        return 0.0, 1.0, [0.0, 0.5, 1.0], 0.5
    if abs(y_max - y_min) < 1e-9:
        pad = max(abs(y_min) * 0.05, 1.0)
        y_min -= pad
        y_max += pad

    raw_span = max(y_max - y_min, 1e-9)
    exp = math.floor(math.log10(raw_span))
    candidates: list[tuple[int, float, float, float, list[float]]] = []

    for e in range(exp - 2, exp + 2):
        scale = 10.0 ** e
        for mult in (1.0, 2.0, 2.5, 5.0):
            step = mult * scale
            lo = math.floor(y_min / step) * step
            hi = math.ceil(y_max / step) * step
            if hi <= lo:
                hi = lo + step
            n_intervals = round((hi - lo) / step)
            n_ticks = n_intervals + 1
            if min_ticks <= n_ticks <= max_ticks:
                ticks = [round(lo + i * step, 10) for i in range(n_ticks)]
                # Bevorzuge 3..4 Ticks mit möglichst geringer Leerraum-Streckung
                efficiency = (hi - lo) / raw_span
                score = (0 if n_ticks in (3, 4) else 1, round(efficiency, 3))
                candidates.append((score[0], score[1], lo, hi, ticks, step))

    if candidates:
        candidates.sort(key=lambda item: (item[0], item[1]))
        _, _, lo, hi, ticks, step = candidates[0]
        return lo, hi, ticks, step

    # Fallback: exakt 3 gleichmässige Ticks
    step = raw_span / 2.0
    return y_min, y_max, [y_min, (y_min + y_max) * 0.5, y_max], step


def render_compact_line_chart_svg(
    points: Sequence[tuple[date, float]],
    *,
    period_label: str = "12M-Verlauf",
    line_color: str = "#005A9C",
    fill_color: str = "#009FE3",
    wide: bool = False,
) -> str | None:
    """
    Rendert einen kompakten, gut lesbaren Line-Zeitreihenchart als SVG
    (`210x124` Standard bzw. `280x140` im 2:1-Format bei `wide=True`).
    Gibt `None` zurück, wenn weniger als 2 gültige Datenpunkte vorliegen.
    """
    pts = [(d, float(v)) for d, v in points if isinstance(d, date) and math.isfinite(float(v))]
    if len(pts) < 2:
        return None
    pts.sort(key=lambda item: item[0])

    first_date, first_val = pts[0]
    last_date, last_val = pts[-1]

    # Performance in %
    perf_text = ""
    perf_color = "#5A687C"
    if abs(first_val) > 1e-12:
        pct = ((last_val - first_val) / abs(first_val)) * 100.0
        sign = "+" if pct >= 0 else ""
        perf_text = f"{sign}{pct:.1f}%"
        perf_color = "#15803D" if pct >= 0 else "#B91C1C"

    raw_vals = [v for _, v in pts]
    lo, hi, y_tick_vals, y_step = _pretty_y_ticks(min(raw_vals), max(raw_vals), min_ticks=3, max_ticks=5)
    y_span = max(hi - lo, 1e-9)
    y_tick_strs = [_format_pretty_tick(v, y_step) for v in y_tick_vals]
    max_lbl_chars = max((len(s) for s in y_tick_strs), default=3)
    dynamic_plot_l = round(min(46.0, max(22.0, max_lbl_chars * 6.4 + 8.0)), 1)

    # SVG-Geometrie (Standard 210x124 oder 25% flacheres Breitformat 280x105)
    if wide:
        vb_w, vb_h = 280.0, 105.0
        plot_l, plot_r = dynamic_plot_l, 272.0
        plot_t, plot_b = 20.0, 83.0
        lbl_size = 10.4
        hdr_size = 10.8
    else:
        vb_w, vb_h = 210.0, 124.0
        plot_l, plot_r = dynamic_plot_l, 204.0
        plot_t, plot_b = 22.0, 98.0
        lbl_size = 10.8
        hdr_size = 11.2
    plot_w = plot_r - plot_l
    plot_h = plot_b - plot_t

    total_days = max((last_date - first_date).days, 1)

    coords: list[tuple[float, float]] = []
    for dt, val in pts:
        x = plot_l + ((dt - first_date).days / total_days) * plot_w
        y = plot_b - ((val - lo) / y_span) * plot_h
        coords.append((round(x, 2), round(y, 2)))

    poly_points = " ".join(f"{x},{y}" for x, y in coords)
    area_points = f"{coords[0][0]},{plot_b} {poly_points} {coords[-1][0]},{plot_b}"
    last_x, last_y = coords[-1]

    # Gridlines + Pretty Y-Ticks (unten bis oben)
    grid_svg: list[str] = []
    for idx, (val, lbl_str) in enumerate(zip(y_tick_vals, y_tick_strs)):
        py = plot_b - ((val - lo) / y_span) * plot_h
        stroke_col = "#CBD5E1" if idx == 0 else "#E2E8F0"
        dash = "" if idx == 0 else ' stroke-dasharray="2,2"'
        grid_svg.append(
            f'<line x1="{plot_l}" y1="{py:.1f}" x2="{plot_r}" y2="{py:.1f}" '
            f'stroke="{stroke_col}" stroke-width="0.8"{dash}/>'
        )
        grid_svg.append(
            f'<text x="{plot_l - 5:.1f}" y="{py + 3.5:.1f}" text-anchor="end" '
            f'font-family="{_FONT_STACK}" font-size="{lbl_size}" fill="#475569">'
            f'{html.escape(lbl_str)}</text>'
        )

    # X-Achsen-Labels (Start, Mitte, Ende)
    mid_date = first_date + (last_date - first_date) / 2
    x_labels = [
        (first_date.strftime("%m/%y"), plot_l, "start"),
        (mid_date.strftime("%m/%y"), (plot_l + plot_r) * 0.5, "middle"),
        (last_date.strftime("%m/%y"), plot_r, "end"),
    ]
    x_svg = [
        f'<text x="{lx:.1f}" y="{plot_b + 15:.1f}" text-anchor="{anchor}" '
        f'font-family="{_FONT_STACK}" font-size="{lbl_size}" fill="#475569">{html.escape(lbl)}</text>'
        for lbl, lx, anchor in x_labels
    ]

    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {int(vb_w)} {int(vb_h)}" '
        f'width="{int(vb_w)}" height="{int(vb_h)}">'
        f'<rect x="0" y="0" width="{int(vb_w)}" height="{int(vb_h)}" fill="none"/>'
        f'<text x="2" y="13" text-anchor="start" font-family="{_FONT_STACK}" '
        f'font-size="{hdr_size}" font-weight="600" fill="#475569">{html.escape(period_label)}</text>'
        f'<text x="{plot_r}" y="13" text-anchor="end" font-family="{_FONT_STACK}" '
        f'font-size="{hdr_size + 0.4:.1f}" font-weight="700" fill="{perf_color}">{html.escape(perf_text)}</text>'
        + "".join(grid_svg)
        + f'<polygon points="{area_points}" fill="{fill_color}" fill-opacity="0.11"/>'
        + f'<polyline points="{poly_points}" fill="none" stroke="{line_color}" '
          f'stroke-width="1.9" stroke-linejoin="round" stroke-linecap="round"/>'
        + f'<circle cx="{last_x}" cy="{last_y}" r="2.8" fill="{line_color}" '
          f'stroke="#FFFFFF" stroke-width="0.9"/>'
        + "".join(x_svg)
        + "</svg>"
    )


def build_isin_charts_for_companies(
    companies: list[dict],
    *,
    publication_date: str | date | None = None,
    months: int = 12,
    charts_dir: Path,
    wide: bool = False,
) -> dict[str, str]:
    """
    Lädt für alle angegebenen Unternehmen (`isin`) die Kurs-Zeitreihen der letzten
    `months` Monate (Enddatum strikt kleiner als das Artikeldatum: Vortagesschlusskurs)
    aus `ts_db` / `Zeitreihen.parquet`, generiert kompakte Line-Chart-SVGs in `charts_dir`
    und gibt ein Mapping `{ISIN_UPPER: "/charts/<filename>.svg"}` zurück.
    """
    if months <= 0 or not companies:
        return {}

    charts_dir.mkdir(parents=True, exist_ok=True)
    period_label = f"{months}M-Kursverlauf"
    chart_assets: dict[str, str] = {}
    mappings = load_mappings()

    # Gruppiere nach effektivem Artikel-Publikationsdatum (wichtig bei Autor-/Unternehmens-Filter)
    by_pub_date: dict[date, list[tuple[str, str]]] = {}
    for comp in companies:
        isin = str(comp.get("isin") or "").strip().upper()
        cname = str(comp.get("company_name") or "").strip()
        if not isin:
            continue
        eff_pub = parse_flexible_date(comp.get("publication_date") or publication_date) or date.today()
        bucket = by_pub_date.setdefault(eff_pub, [])
        if not any(b_isin == isin for b_isin, _ in bucket):
            bucket.append((isin, cname))

    for eff_pub, entries in by_pub_date.items():
        end_dt = eff_pub - timedelta(days=1)
        start_dt = subtract_months(end_dt, months)

        linked_map: dict[str, list[str]] = {}
        query_isins: list[str] = []
        seen_q: set[str] = set()
        for isin, cname in entries:
            cands = get_linked_isins(isin, cname, mappings=mappings)
            linked_map[isin] = cands
            for c in cands:
                if c not in seen_q:
                    seen_q.add(c)
                    query_isins.append(c)

        ts_map = query_timeseries_data(query_isins, start_date=start_dt, end_date=end_dt)
        if not ts_map:
            continue

        for isin, _ in entries:
            entry = None
            for cand in linked_map.get(isin, [isin]):
                cand_entry = ts_map.get(cand)
                if cand_entry and cand_entry.get("points"):
                    entry = cand_entry
                    break
            if not entry or not entry.get("points"):
                continue
            svg = render_compact_line_chart_svg(
                entry["points"],
                period_label=period_label,
                wide=wide,
            )
            if not svg:
                continue
            digest = hashlib.sha256(svg.encode("utf-8")).hexdigest()[:12]
            suffix = "_2to1" if wide else ""
            filename = f"isin_{isin}_{months}m_{eff_pub.isoformat()}{suffix}_{digest}.svg"
            target_path = charts_dir / filename
            if not target_path.exists():
                target_path.write_text(svg, encoding="utf-8")
            chart_path = f"/charts/{filename}"
            chart_assets[f"{isin}@{eff_pub.isoformat()}"] = chart_path
            chart_assets.setdefault(isin, chart_path)

    return chart_assets
