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

    # Pretty Y-Achsen-Ticks: mindestens 3, höchstens 5 runde Labels
    from services.chart_generator import _pretty_y_ticks

    lo, hi, ticks, _ = _pretty_y_ticks(114.2, 152.6, min_ticks=3, max_ticks=5)
    assert 3 <= len(ticks) <= 5
    assert lo <= 114.2 and hi >= 152.6
    assert all(t % 10 == 0 or t % 5 == 0 for t in ticks)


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


@pytest.mark.parametrize("template_id", ["klassisch", "modern", "modern_zweispaltig", "editorial_tufte", "zweispaltig", "dreispaltig", "haupttext_fazit"])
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


def test_query_timeseries_from_parquet(tmp_path: Path) -> None:
    import pyarrow as pa
    import pyarrow.parquet as pq

    parquet_file = tmp_path / "Zeitreihen.parquet"
    table = pa.table(
        {
            "isin": ["CH0126881561", "CH0126881561", "CH0126881561", "OTHER_ISIN"],
            "date": [
                date(2025, 11, 1),
                date(2026, 6, 1),
                date(2026, 12, 1),
                date(2026, 6, 1),
            ],
            "value": [120.0, 135.0, 150.0, 99.0],
            "currency": ["CHF", "CHF", "CHF", "EUR"],
        }
    )
    pq.write_table(table, parquet_file)

    res = query_timeseries_data(
        ["ch0126881561", "FR0000131906"],
        start_date="2025-12-04",
        end_date="2026-12-04",
        parquet_path=parquet_file,
    )
    assert "CH0126881561" in res
    assert [p[1] for p in res["CH0126881561"]["points"]] == [135.0, 150.0]
    # FR0000131906 ist nicht in Zeitreihen.parquet -> kein Fallback auf SQLite-Dummy-Daten
    assert "FR0000131906" not in res


def test_parquet_missing_isin_renders_no_chart(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import pyarrow as pa
    import pyarrow.parquet as pq
    import database.repository as repo

    parquet_file = tmp_path / "Zeitreihen.parquet"
    table = pa.table(
        {
            "isin": ["CH0126881561", "CH0126881561", "CH0126881561"],
            "date": [date(2026, 1, 15), date(2026, 6, 15), date(2026, 12, 1)],
            "value": [120.0, 140.0, 152.6],
        }
    )
    pq.write_table(table, parquet_file)
    monkeypatch.setattr(repo, "TIMESERIES_PARQUET_PATH", parquet_file)

    doc = parse_morgeninfo_pdf_bytes(FIXTURE_PDF.read_bytes(), filename="LUKB-Morgeninfo.pdf")
    pdf_bytes = compile_morgeninfo_pdf(doc, template_id="klassisch", chart_months=12)
    pdf_doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    full_text = "\n".join(page.get_text() for page in pdf_doc)
    assert full_text.count("12M-Kursverlauf") == 1


def test_chart_excludes_publication_date_close(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import pyarrow as pa
    import pyarrow.parquet as pq
    import database.repository as repo

    parquet_file = tmp_path / "Zeitreihen.parquet"
    table = pa.table(
        {
            "isin": ["CH0126881561", "CH0126881561", "CH0126881561", "CH0126881561"],
            "date": [date(2026, 1, 15), date(2026, 12, 3), date(2026, 12, 4), date(2026, 12, 5)],
            "value": [100.0, 120.0, 999.0, 888.0],
        }
    )
    pq.write_table(table, parquet_file)
    monkeypatch.setattr(repo, "TIMESERIES_PARQUET_PATH", parquet_file)

    charts_dir = tmp_path / "charts"
    chart_map = build_isin_charts_for_companies(
        [{"isin": "CH0126881561"}],
        publication_date="2026-12-04",
        months=12,
        charts_dir=charts_dir,
    )
    assert "CH0126881561" in chart_map
    svg_text = (charts_dir / Path(chart_map["CH0126881561"]).name).read_text(encoding="utf-8")
    # 100.0 -> 120.0 (+20.0%), Schlusskurs vom 2026-12-04 (999.0) muss ausgeschlossen sein
    assert "+20.0%" in svg_text
    assert "999" not in svg_text
