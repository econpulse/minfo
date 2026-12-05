from __future__ import annotations

from datetime import date
from pathlib import Path

import pymupdf
import pytest

from database.repository import query_timeseries_data, subtract_months
from services.chart_generator import (
    build_isin_charts_for_companies,
    render_compact_line_chart_svg,
)
from services.pdf_importer import parse_morgeninfo_pdf_bytes
from services.renderer import compile_morgeninfo_pdf, compile_morgeninfo_svg

FIXTURE_PDF = Path(__file__).resolve().parent / "fixtures" / "LUKB-Morgeninfo.pdf"


def test_query_timeseries_by_isin() -> None:
    res = query_timeseries_data(
        ["ch0126881561", "FR0000131906", "UNKNOWN_ISIN"],
        start_date="2025-12-04",
        end_date="2026-12-04",
    )
    assert "ch0126881561" in res
    assert "CH0126881561" in res
    assert "FR0000131906" in res
    assert "UNKNOWN_ISIN" not in res
    pts = res["CH0126881561"]["points"]
    assert len(pts) >= 20
    assert pts[0][0] >= date(2025, 12, 4)
    assert pts[-1][0] <= date(2026, 12, 4)


def test_subtract_months_clamping() -> None:
    assert subtract_months(date(2026, 12, 4), 12) == date(2025, 12, 4)
    assert subtract_months(date(2026, 3, 31), 1) == date(2026, 2, 28)


def test_render_compact_line_chart_svg() -> None:
    pts = [
        (date(2025, 12, 1), 100.0),
        (date(2026, 6, 1), 110.0),
        (date(2026, 12, 1), 125.0),
    ]
    svg = render_compact_line_chart_svg(pts, period_label="12M-Kursverlauf")
    assert svg is not None
    assert "<svg" in svg
    assert "<polyline" in svg
    assert "12M-Kursverlauf" in svg
    assert "+25.0%" in svg

    # Konstante Werte ohne Division-by-Zero
    const_svg = render_compact_line_chart_svg([(date(2026, 1, 1), 50.0), (date(2026, 2, 1), 50.0)])
    assert const_svg is not None
    assert "+0.0%" in const_svg

    # Weniger als 2 Punkte -> None
    assert render_compact_line_chart_svg([(date(2026, 1, 1), 50.0)]) is None


def test_build_isin_charts_for_companies(tmp_path: Path) -> None:
    companies = [
        {"isin": "CH0126881561"},
        {"isin": "NONEXISTENT_999"},
    ]
    chart_map = build_isin_charts_for_companies(
        companies,
        publication_date="2026-12-04",
        months=12,
        charts_dir=tmp_path,
    )
    assert "CH0126881561" in chart_map
    assert "NONEXISTENT_999" not in chart_map
    rel = chart_map["CH0126881561"].lstrip("/")
    assert (tmp_path.parent / rel).exists() or (tmp_path / Path(rel).name).exists()


@pytest.mark.parametrize("template_id", ["klassisch", "editorial_tufte", "zweispaltig", "dreispaltig"])
def test_isin_charts_rendered_in_supported_templates(template_id: str) -> None:
    doc = parse_morgeninfo_pdf_bytes(FIXTURE_PDF.read_bytes(), filename="LUKB-Morgeninfo.pdf")
    pdf_with_charts = compile_morgeninfo_pdf(doc, template_id=template_id, chart_months=12)
    assert pdf_with_charts.startswith(b"%PDF")
    pdf_doc = pymupdf.open(stream=pdf_with_charts, filetype="pdf")
    full_text = "\n".join(page.get_text() for page in pdf_doc)
    assert "12M-Kursverlauf" in full_text

    svg_with_charts = compile_morgeninfo_svg(doc, template_id=template_id, chart_months=12)
    assert len(svg_with_charts) >= 3

    pdf_no_charts = compile_morgeninfo_pdf(doc, template_id=template_id, chart_months=0)
    pdf_doc_no_charts = pymupdf.open(stream=pdf_no_charts, filetype="pdf")
    full_text_no_charts = "\n".join(page.get_text() for page in pdf_doc_no_charts)
    assert "12M-Kursverlauf" not in full_text_no_charts
