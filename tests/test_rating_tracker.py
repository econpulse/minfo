from __future__ import annotations

from datetime import date
from pathlib import Path

from schemas.morgeninfo import (
    CompanyCommentBlock,
    ImportSourceMetadata,
    MorgeninfoDocument,
)
from services.rating_tracker import (
    build_rating_dashboard_data,
    compute_rating_phases,
    export_rating_history_csv,
    export_rating_snapshot_csv,
    render_rating_phase_chart_svg,
)
from services.storage import save_import


def _make_doc(doc_id: str, pub_date: str, entries: list[tuple[str, str, str, str]]) -> MorgeninfoDocument:
    blocks = [
        CompanyCommentBlock(
            id=f"comp_{i:02d}",
            order=i,
            company_name=name,
            isin=isin,
            rating=rating,
            price=price,
            headline=f"Update {name} ({rating})",
            author="Daniel Bosshard",
            paragraphs=[f"Kommentar {name}."],
            full_text=f"Kommentar {name}.",
            source_pages=[2],
        )
        for i, (name, isin, rating, price) in enumerate(entries, start=1)
    ]
    return MorgeninfoDocument(
        id=doc_id,
        source=ImportSourceMetadata(
            filename=f"{doc_id}.pdf",
            sha256="abc",
            page_count=2,
            publication_date=pub_date,
            pdf_created_at="",
            imported_at="2026-12-06T10:00:00+01:00",
        ),
        part2_companies=blocks,
        part3_macro_news=[],
    )


def test_rating_tracker_snapshot_as_of_date_and_history(tmp_path: Path) -> None:
    save_import(
        _make_doc(
            "d1",
            "2026-10-01",
            [("Swiss Re", "CH0126881561", "gut", "CHF 140.0"), ("BP PLC", "GB0007980591", "favorisiert", "GBp 500.0")],
        ),
        base_dir=tmp_path,
    )
    save_import(
        _make_doc(
            "d2",
            "2026-11-15",
            [("Swiss Re", "CH0126881561", "favorisiert", "CHF 150.0")],
        ),
        base_dir=tmp_path,
    )
    save_import(
        _make_doc(
            "d3",
            "2026-12-04",
            [("Swiss Re", "CH0126881561", "neutral", "CHF 155.0"), ("BP PLC", "GB0007980591", "favorisiert", "GBp 569.5")],
        ),
        base_dir=tmp_path,
    )

    # Stichtag 2026-11-20 -> Swiss Re ist noch "favorisiert" (vorher "gut")
    mid = build_rating_dashboard_data(as_of_date="2026-11-20", base_dir=tmp_path)
    assert mid["summary"]["total_companies"] == 2
    assert mid["summary"]["total_observations"] == 3
    assert mid["summary"]["total_changes"] == 1
    mid_snaps = {s["isin"]: s for s in mid["snapshots"]}
    assert mid_snaps["CH0126881561"]["current_rating"] == "favorisiert"
    assert mid_snaps["CH0126881561"]["previous_rating"] == "gut"
    assert mid_snaps["CH0126881561"]["last_change_date"] == "2026-11-15"
    assert mid_snaps["GB0007980591"]["current_rating"] == "favorisiert"
    assert mid_snaps["GB0007980591"]["changed"] is False

    # Aktueller Stand (alle Daten) -> Swiss Re ist "neutral", 2 Wechsel
    latest = build_rating_dashboard_data(base_dir=tmp_path)
    assert latest["summary"]["total_observations"] == 5
    assert latest["summary"]["total_changes"] == 2
    latest_snaps = {s["isin"]: s for s in latest["snapshots"]}
    assert latest_snaps["CH0126881561"]["current_rating"] == "neutral"
    assert latest_snaps["CH0126881561"]["previous_rating"] == "favorisiert"
    assert latest_snaps["CH0126881561"]["observations_count"] == 3
    assert latest_snaps["CH0126881561"]["changes_count"] == 2

    # CSV-Exports prüfen
    snap_csv = export_rating_snapshot_csv(as_of_date="2026-11-20", base_dir=tmp_path).decode("utf-8-sig")
    assert "Unternehmen;ISIN;Aktuelles_Rating" in snap_csv
    assert "Swiss Re;CH0126881561;favorisiert;gut;2026-11-15" in snap_csv

    hist_csv = export_rating_history_csv(base_dir=tmp_path).decode("utf-8-sig")
    assert "Datum;Unternehmen;ISIN;Rating;Vorheriges_Rating;Rating_Wechsel" in hist_csv
    assert "2026-12-04;Swiss Re;CH0126881561;neutral;favorisiert;Ja" in hist_csv


def test_compute_rating_phases_and_render_svg() -> None:
    obs = [
        {"publication_date": "2026-03-01", "rating": "gut"},
        {"publication_date": "2026-06-01", "rating": "favorisiert"},
        {"publication_date": "2026-09-01", "rating": "neutral"},
    ]
    phases = compute_rating_phases(obs, end_date=date(2026, 12, 4))
    assert len(phases) == 3
    assert phases[0]["rating"] == "gut"
    assert phases[0]["start_date"] == date(2026, 3, 1)
    assert phases[0]["end_date"] == date(2026, 6, 1)
    assert phases[2]["end_date"] == date(2026, 12, 4)

    pts = [
        (date(2026, 1, 15), 110.0),
        (date(2026, 4, 15), 125.0),
        (date(2026, 7, 15), 140.0),
        (date(2026, 10, 15), 135.0),
        (date(2026, 12, 4), 152.6),
    ]
    svg = render_rating_phase_chart_svg(
        "CH0126881561",
        "Swiss Re",
        obs,
        as_of_date="2026-12-04",
        points_override=pts,
    )
    assert svg is not None
    assert "<svg" in svg
    assert "Swiss Re (CH0126881561)" in svg
    assert "#E0F2FE" in svg  # gut
    assert "#DCFCE7" in svg  # favorisiert
    assert "#FEF3C7" in svg  # neutral

    # Auch ohne points_override direkt über query_timeseries_data (ts_db)
    svg_live = render_rating_phase_chart_svg(
        "GB0007980591",
        "BP PLC",
        [{"publication_date": "2026-12-04", "rating": "favorisiert"}],
        as_of_date="2026-12-06",
    )
    assert svg_live is not None
    assert "BP PLC (GB0007980591)" in svg_live

    # Auch ohne bekannte Rating-Information wird der Kurschart angezeigt
    svg_unrated = render_rating_phase_chart_svg(
        "CH0126881561",
        "Swiss Re",
        [{"publication_date": "2026-12-04", "rating": ""}],
        as_of_date="2026-12-06",
    )
    assert svg_unrated is not None
    assert "Rating unbekannt" in svg_unrated
    assert "<polyline" in svg_unrated


def test_rating_sort_score_and_change_direction() -> None:
    from services.rating_tracker import classify_rating_change, rating_sort_score

    assert rating_sort_score("favorisiert") > rating_sort_score("gut")
    assert rating_sort_score("gut") > rating_sort_score("neutral")
    assert rating_sort_score("neutral") > rating_sort_score("schwach")
    assert rating_sort_score("") == -1

    assert classify_rating_change("gut", "favorisiert") == "up"
    assert classify_rating_change("gut", "neutral") == "down"
    assert classify_rating_change("gut", "gut") == ""
    assert classify_rating_change("", "gut") == ""
