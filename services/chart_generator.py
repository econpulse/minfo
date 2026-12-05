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

_FONT_STACK = "'Yoga Sans for LUKB', 'Yoga Sans for LUKB Light', Calibri, Arial, sans-serif"


def _format_ch_value(val: float) -> str:
    """Formatiert Achsenwerte kompakt im Schweizer Zahlenformat."""
    abs_v = abs(val)
    if abs_v >= 1000:
        s = f"{val:,.0f}".replace(",", "'")
        return s
    if abs_v >= 100:
        return f"{val:.1f}"
    if abs_v >= 1:
        return f"{val:.2f}"
    return f"{val:.3f}"


def _nice_y_bounds(y_min: float, y_max: float) -> tuple[float, float, float]:
    """Berechnet saubere (min, mid, max) Y-Achsen-Grenzen."""
    if not (math.isfinite(y_min) and math.isfinite(y_max)):
        return 0.0, 0.5, 1.0
    if abs(y_max - y_min) < 1e-9:
        pad = max(abs(y_min) * 0.05, 1.0)
        return y_min - pad, y_min, y_max + pad

    span = y_max - y_min
    lo = y_min - span * 0.08
    hi = y_max + span * 0.08
    mid = (lo + hi) * 0.5
    return lo, mid, hi


def render_compact_line_chart_svg(
    points: Sequence[tuple[date, float]],
    *,
    period_label: str = "12M-Verlauf",
    line_color: str = "#005A9C",
    fill_color: str = "#009FE3",
) -> str | None:
    """
    Rendert einen kompakten, gut lesbaren Line-Zeitreihenchart als SVG (viewBox 220x112).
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
    lo, mid, hi = _nice_y_bounds(min(raw_vals), max(raw_vals))
    y_span = max(hi - lo, 1e-9)

    # SVG-Geometrie (optimiert für kompakte Spalten mit gut lesbarer Beschriftung)
    vb_w = 210.0
    vb_h = 124.0
    plot_l = 42.0
    plot_r = 204.0
    plot_t = 22.0
    plot_b = 98.0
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

    # Gridlines + Y-Ticks (oben, mitte, unten)
    y_ticks = [(hi, plot_t), (mid, (plot_t + plot_b) * 0.5), (lo, plot_b)]
    grid_svg: list[str] = []
    for idx, (val, py) in enumerate(y_ticks):
        stroke_col = "#CBD5E1" if idx == 2 else "#E2E8F0"
        dash = "" if idx == 2 else ' stroke-dasharray="2,2"'
        grid_svg.append(
            f'<line x1="{plot_l}" y1="{py:.1f}" x2="{plot_r}" y2="{py:.1f}" '
            f'stroke="{stroke_col}" stroke-width="0.8"{dash}/>'
        )
        grid_svg.append(
            f'<text x="{plot_l - 5:.1f}" y="{py + 3.5:.1f}" text-anchor="end" '
            f'font-family="{_FONT_STACK}" font-size="10.8" fill="#475569">'
            f'{html.escape(_format_ch_value(val))}</text>'
        )

    # X-Achsen-Labels (Start, Mitte, Ende)
    mid_date = first_date + (last_date - first_date) / 2
    x_labels = [
        (first_date.strftime("%m/%y"), plot_l, "start"),
        (mid_date.strftime("%m/%y"), (plot_l + plot_r) * 0.5, "middle"),
        (last_date.strftime("%m/%y"), plot_r, "end"),
    ]
    x_svg = [
        f'<text x="{lx:.1f}" y="{plot_b + 16:.1f}" text-anchor="{anchor}" '
        f'font-family="{_FONT_STACK}" font-size="10.8" fill="#475569">{html.escape(lbl)}</text>'
        for lbl, lx, anchor in x_labels
    ]

    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {int(vb_w)} {int(vb_h)}" '
        f'width="{int(vb_w)}" height="{int(vb_h)}">'
        f'<rect x="0" y="0" width="{int(vb_w)}" height="{int(vb_h)}" fill="none"/>'
        f'<text x="{plot_l}" y="13" text-anchor="start" font-family="{_FONT_STACK}" '
        f'font-size="11.2" font-weight="600" fill="#475569">{html.escape(period_label)}</text>'
        f'<text x="{plot_r}" y="13" text-anchor="end" font-family="{_FONT_STACK}" '
        f'font-size="11.6" font-weight="700" fill="{perf_color}">{html.escape(perf_text)}</text>'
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

    # Gruppiere nach effektivem Artikel-Publikationsdatum (wichtig bei Autor-/Unternehmens-Filter)
    by_pub_date: dict[date, list[str]] = {}
    for comp in companies:
        isin = str(comp.get("isin") or "").strip().upper()
        if not isin:
            continue
        eff_pub = parse_flexible_date(comp.get("publication_date") or publication_date) or date.today()
        bucket = by_pub_date.setdefault(eff_pub, [])
        if isin not in bucket:
            bucket.append(isin)

    for eff_pub, unique_isins in by_pub_date.items():
        end_dt = eff_pub - timedelta(days=1)
        start_dt = subtract_months(end_dt, months)
        ts_map = query_timeseries_data(unique_isins, start_date=start_dt, end_date=end_dt)
        if not ts_map:
            continue

        for isin in unique_isins:
            entry = ts_map.get(isin)
            if not entry or not entry.get("points"):
                continue
            svg = render_compact_line_chart_svg(
                entry["points"],
                period_label=period_label,
            )
            if not svg:
                continue
            digest = hashlib.sha256(svg.encode("utf-8")).hexdigest()[:12]
            filename = f"isin_{isin}_{months}m_{eff_pub.isoformat()}_{digest}.svg"
            target_path = charts_dir / filename
            if not target_path.exists():
                target_path.write_text(svg, encoding="utf-8")
            chart_path = f"/charts/{filename}"
            chart_assets[f"{isin}@{eff_pub.isoformat()}"] = chart_path
            chart_assets.setdefault(isin, chart_path)

    return chart_assets
