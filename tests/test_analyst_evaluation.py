from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

from schemas.morgeninfo import (
    CompanyCommentBlock,
    ImportSourceMetadata,
    MorgeninfoDocument,
)
from services.analyst_evaluation import (
    build_analyst_evaluation_data,
    export_analyst_phases_csv,
    export_analyst_scorecard_csv,
    normalize_rating,
    render_rating_performance_svg,
    render_rolling_changes_svg,
)
from services.storage import save_import


def _make_doc(
    doc_id: str,
    pub_date: str,
    entries: list[tuple[str, str, str, str]],
) -> MorgeninfoDocument:
    blocks = [
        CompanyCommentBlock(
            id=f"comp_{i:02d}",
            order=i,
            company_name=name,
            isin=isin,
            rating=rating,
            price="CHF 100.0",
            headline=f"Update {name}",
            author=author,
            paragraphs=[f"Kommentar {name}."],
            full_text=f"Kommentar {name}.",
            source_pages=[2],
        )
        for i, (name, isin, rating, author) in enumerate(entries, start=1)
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


def _linear_series(start_dt: date, end_dt: date, start_val: float, end_val: float) -> list[tuple[date, float]]:
    total_days = max(1, (end_dt - start_dt).days)
    pts: list[tuple[date, float]] = []
    cur = start_dt
    while cur <= end_dt:
        if cur.weekday() < 5:
            frac = (cur - start_dt).days / total_days
            pts.append((cur, round(start_val + (end_val - start_val) * frac, 4)))
        cur += timedelta(days=1)
    return pts


def test_normalize_rating() -> None:
    assert normalize_rating("favorisiert") == ("favorisiert", 2)
    assert normalize_rating("Gut") == ("gut", 1)
    assert normalize_rating("halten") == ("neutral", 0)
    assert normalize_rating("unattraktiv") == ("schwach", -1)
    assert normalize_rating("") == ("", None)


def test_analyst_evaluation_phases_without_changes_and_handover(tmp_path: Path) -> None:
    # Titel A: Alice hält "favorisiert" ohne Änderung über 9 Monate
    # Titel B: Alice startet "gut", nach 3 Monaten übernimmt Bob ebenfalls mit "gut" (Phasen-Split!)
    # Titel C: Alice stuft von "neutral" auf "favorisiert" hoch und nach 45 Tagen wieder auf "neutral" (Flip-Flop)
    save_import(
        _make_doc(
            "d1",
            "2026-01-05",
            [
                ("Alpha AG", "CH0000000001", "favorisiert", "Alice"),
                ("Beta AG", "CH0000000002", "gut", "Alice"),
                ("Gamma AG", "CH0000000003", "neutral", "Alice"),
            ],
        ),
        base_dir=tmp_path,
    )
    save_import(
        _make_doc(
            "d2",
            "2026-04-06",
            [
                ("Beta AG", "CH0000000002", "gut", "Bob"),
                ("Gamma AG", "CH0000000003", "favorisiert", "Alice"),
            ],
        ),
        base_dir=tmp_path,
    )
    save_import(
        _make_doc(
            "d3",
            "2026-05-21",
            [
                ("Gamma AG", "CH0000000003", "neutral", "Alice"),
            ],
        ),
        base_dir=tmp_path,
    )

    ts_override = {
        "CH0000000001": _linear_series(date(2026, 1, 1), date(2026, 10, 10), 100.0, 120.0),
        "CH0000000002": _linear_series(date(2026, 1, 1), date(2026, 10, 10), 100.0, 110.0),
        "CH0000000003": _linear_series(date(2026, 1, 1), date(2026, 10, 10), 100.0, 95.0),
    }

    data = build_analyst_evaluation_data(
        as_of_date="2026-10-05",
        lookback_months=0,
        rolling_perf_months=3,
        base_dir=tmp_path,
        timeseries_override=ts_override,
    )

    score_map = {r["author"]: r for r in data["scorecard"]}
    assert "Alice" in score_map
    assert "Bob" in score_map

    alice = score_map["Alice"]
    bob = score_map["Bob"]

    # Alice: 2 Rating-Wechsel (Gamma neutral->fav, fav->neutral), davon 1 Flip-Flop (45 Tage <= 90)
    assert alice["changes_count"] == 2
    assert alice["changes_rolling_12m"] == 2
    assert alice["upgrades_count"] == 1
    assert alice["downgrades_count"] == 1
    assert alice["flip_flop_rate_pct"] == 50.0

    # Bob hat 0 Rating-Wechsel, aber 1 geerbte Phase ("Analysten-Übernahme") mit Performance!
    assert bob["changes_count"] == 0
    assert bob["phases_count"] == 1
    bob_phase = data["analyst_details"]["Bob"]["phases"][0]
    assert bob_phase["trigger"] == "Analysten-Übernahme"
    assert bob_phase["phase_return_pct"] is not None
    assert bob_phase["phase_return_pct"] > 0
    assert bob_phase["rolling_windows_count"] >= 1

    # Alpha AG hatte keine Rating-Änderung, ist aber trotzdem als Phase mit +20% (ca.) erfasst
    alice_phases = {p["isin"]: p for p in data["analyst_details"]["Alice"]["phases"] if p["isin"] == "CH0000000001"}
    alpha_phase = alice_phases["CH0000000001"]
    assert alpha_phase["phase_return_pct"] is not None
    assert alpha_phase["phase_return_pct"] > 15.0
    assert alpha_phase["rolling_windows_count"] >= 4

    # SVG & CSV Smoke-Checks
    svg_c = render_rolling_changes_svg(data["analyst_details"]["Alice"]["rolling_changes_series"], "Alice")
    svg_p = render_rating_performance_svg(
        alice["perf_by_rating"],
        data["team_medians"]["perf_by_rating"],
        rolling_months=3,
    )
    assert "<svg" in svg_c
    assert "<svg" in svg_p

    csv_score = export_analyst_scorecard_csv(data).decode("utf-8-sig")
    csv_phases = export_analyst_phases_csv(data).decode("utf-8-sig")
    assert "Alice" in csv_score and "Bob" in csv_score
    assert "Alpha AG" in csv_phases and "Beta AG" in csv_phases


def test_analyst_app_imports_cleanly() -> None:
    import analyst_app

    assert analyst_app.app is not None


def test_main_app_and_password_config(monkeypatch) -> None:
    import app
    from config import get_analyst_dashboard_password

    assert app.app is not None
    assert get_analyst_dashboard_password() == "lukb-teamlead"
    monkeypatch.setenv("ANALYST_DASHBOARD_PASSWORD", "geheim123")
    assert get_analyst_dashboard_password() == "geheim123"
