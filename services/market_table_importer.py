"""
Dediziertes Extraktionsmodul für die Marktdaten-Tabellen auf Seite 1 (Teil 1)
des LUKB-Morgeninfo-PDFs.
"""

from __future__ import annotations

import re
from typing import Any
import pymupdf

from schemas.morgeninfo import MarketTableBlock, MarketTableRow

_WS_RE = re.compile(r"\s+")


def _clean_cell(val: Any) -> str:
    return _WS_RE.sub(" ", str(val or "")).strip()


def _extract_table_header_metadata(
    page: pymupdf.Page,
    table_bbox: tuple[float, float, float, float],
    col_x_bounds: list[float],
    fallback_idx: int,
) -> tuple[str, str, str, str]:
    """
    Ermittelt Kategorie-Titel und Spaltenüberschriften unmittelbar oberhalb einer
    erkannten Seite-1-Tabelle anhand der Textkoordinaten.
    """
    x0, y0, x1, _ = table_bbox
    search_rect = pymupdf.Rect(max(0.0, x0 - 4.0), max(0.0, y0 - 26.0), x1 + 4.0, y0 + 2.0)

    title_parts: list[str] = []
    val_parts: list[str] = []
    c1_parts: list[str] = []
    cy_parts: list[str] = []

    # Spalten-Grenzen aus Tabellen-Zellen oder Heuristik
    c1_x = col_x_bounds[0] if len(col_x_bounds) > 0 else (x0 + (x1 - x0) * 0.42)
    c2_x = col_x_bounds[1] if len(col_x_bounds) > 1 else (x0 + (x1 - x0) * 0.64)
    c3_x = col_x_bounds[2] if len(col_x_bounds) > 2 else (x0 + (x1 - x0) * 0.82)

    spans_collected: list[tuple[float, float, str]] = []
    for blk in page.get_text("dict", clip=search_rect).get("blocks", []):
        if blk.get("type") != 0:
            continue
        for line in blk.get("lines", []):
            for span in line.get("spans", []):
                txt = _clean_cell(span.get("text"))
                if not txt:
                    continue
                sx0, sy0, sx1, _ = span["bbox"]
                cx = (sx0 + sx1) * 0.5
                spans_collected.append((sy0, cx, txt))

    spans_collected.sort(key=lambda item: (round(item[0], 1), item[1]))
    for _, cx, txt in spans_collected:
        if cx < c1_x:
            title_parts.append(txt)
        elif cx < c2_x:
            val_parts.append(txt)
        elif cx < c3_x:
            c1_parts.append(txt)
        else:
            cy_parts.append(txt)

    title = " ".join(title_parts).strip() or f"Marktdaten {fallback_idx}"
    value_label = " ".join(val_parts).strip() or "Aktuell"
    change_1d_label = " ".join(c1_parts).strip() or "Vortag"
    change_ytd_label = " ".join(cy_parts).strip() or "YTD"

    # Kompakte Darstellung für mehrspaltige Tabellenköpfe
    change_1d_label = change_1d_label.replace("Veränderung ", "")
    change_ytd_label = change_ytd_label.replace("Veränderung ", "")
    return title, value_label, change_1d_label, change_ytd_label


def extract_part1_market_tables(doc: pymupdf.Document) -> list[MarketTableBlock]:
    """
    Extrahiert alle Marktdaten-Tabellen von Seite 1 (Teil 1) eines LUKB-Morgeninfo-PDFs.
    """
    if len(doc) == 0:
        return []

    page = doc[0]
    try:
        finder = page.find_tables()
        raw_tables = list(finder.tables) if finder and finder.tables else []
    except Exception:
        return []

    if not raw_tables:
        return []

    # Sortiere von oben nach unten (zeilenweise, links vor rechts)
    raw_tables.sort(key=lambda t: (round(t.bbox[1] / 20.0), t.bbox[0]))

    blocks: list[MarketTableBlock] = []
    for idx, tbl in enumerate(raw_tables, start=1):
        extracted = tbl.extract() or []
        rows: list[MarketTableRow] = []
        for raw_row in extracted:
            cells = [_clean_cell(c) for c in (raw_row or [])]
            if not any(cells):
                continue
            instrument = cells[0] if len(cells) > 0 else ""
            if not instrument:
                continue
            rows.append(
                MarketTableRow(
                    instrument=instrument,
                    value=cells[1] if len(cells) > 1 else "",
                    change_1d=cells[2] if len(cells) > 2 else "",
                    change_ytd=cells[3] if len(cells) > 3 else "",
                )
            )
        if not rows:
            continue

        # Spalten-X-Grenzen aus der ersten Tabellenzeile ableiten
        col_x_bounds: list[float] = []
        try:
            first_row_cells = tbl.rows[0].cells
            if first_row_cells and len(first_row_cells) >= 4:
                for c in first_row_cells[1:4]:
                    if c is not None:
                        col_x_bounds.append(float(c[0]))
        except Exception:
            col_x_bounds = []

        title, val_lbl, c1_lbl, cy_lbl = _extract_table_header_metadata(
            page, tbl.bbox, col_x_bounds, idx
        )
        blocks.append(
            MarketTableBlock(
                id=f"market_{idx:02d}",
                order=idx,
                title=title,
                value_label=val_lbl,
                change_1d_label=c1_lbl,
                change_ytd_label=cy_lbl,
                rows=rows,
            )
        )

    return blocks
