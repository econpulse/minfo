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


def test_save_uploaded_timeseries_parquet_arbitrary_filename_and_replace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import pyarrow as pa
    import pyarrow.parquet as pq
    import database.repository as repo

    uploaded_parquet = tmp_path / "timeseries" / "Zeitreihen.parquet"
    uploaded_meta = tmp_path / "timeseries" / "metadata.json"
    monkeypatch.setattr(repo, "UPLOADED_TIMESERIES_PARQUET_PATH", uploaded_parquet)
    monkeypatch.setattr(repo, "UPLOADED_TIMESERIES_META_PATH", uploaded_meta)
    monkeypatch.setattr(repo, "TIMESERIES_PARQUET_PATH", repo._CONFIG_TIMESERIES_PARQUET_PATH)
    repo.invalidate_parquet_cache()

    def _make_parquet_bytes(rows: dict) -> bytes:
        buf = pa.BufferOutputStream()
        pq.write_table(pa.table(rows), buf)
        return buf.getvalue().to_pybytes()

    raw_v1 = _make_parquet_bytes(
        {
            "isin": ["CH0126881561", "CH0126881561"],
            "date": [date(2026, 1, 2), date(2026, 6, 2)],
            "value": [110.0, 130.0],
            "name": ["Swiss Re AG", "Swiss Re AG"],
        }
    )
    meta1 = repo.save_uploaded_timeseries_parquet(
        raw_v1,
        original_filename=r"C:\exports\mein_export_2026_12.parquet",
    )
    assert meta1["original_filename"] == "mein_export_2026_12.parquet"
    assert meta1["isin_count"] == 1
    assert meta1["point_count"] == 2
    assert meta1["date_min"] == "2026-01-02"
    assert meta1["date_max"] == "2026-06-02"

    res1 = repo.query_timeseries_data(["CH0126881561"])
    assert res1["CH0126881561"]["points"][-1][1] == pytest.approx(130.0)

    status1 = repo.get_timeseries_status()
    assert status1["source_type"] == "uploaded"
    assert status1["original_filename"] == "mein_export_2026_12.parquet"

    # Zweiter Upload mit anderem Namen ersetzt Historie vollständig
    raw_v2 = _make_parquet_bytes(
        {
            "ticker": ["FR0000131906", "FR0000131906"],
            "date": [date(2026, 2, 1), date(2026, 12, 1)],
            "value": [25.0, 29.5],
        }
    )
    meta2 = repo.save_uploaded_timeseries_parquet(raw_v2, original_filename="kurse_neu.parquet")
    assert meta2["original_filename"] == "kurse_neu.parquet"
    res2 = repo.query_timeseries_data(["CH0126881561", "FR0000131906"])
    assert "CH0126881561" not in res2
    assert res2["FR0000131906"]["points"][-1][1] == pytest.approx(29.5)

    # Ungültiger Upload darf bestehende Datei nicht überschreiben
    bad_bytes = _make_parquet_bytes({"foo": ["a"], "bar": [1]})
    with pytest.raises(ValueError, match="erwartete Spalten"):
        repo.save_uploaded_timeseries_parquet(bad_bytes, original_filename="ungueltig.parquet")
    res_after_bad = repo.query_timeseries_data(["FR0000131906"])
    assert res_after_bad["FR0000131906"]["points"][-1][1] == pytest.approx(29.5)


def test_dashboard_tabs_einlese_resultate_and_zeitreihen() -> None:
    from ui.dashboard import dashboard_ui

    html_str = str(dashboard_ui())
    assert "Einlese-Resultate" in html_str
    assert "Extrahierte Blöcke (Teil 2 &amp; 3)" in html_str or "Extrahierte Blöcke (Teil 2 & 3)" in html_str
    assert "JSON-Output" in html_str
    assert "ingest_results_subtabs" in html_str
    assert "Zeitreihen" in html_str
    assert "timeseries_parquet_upload" in html_str
