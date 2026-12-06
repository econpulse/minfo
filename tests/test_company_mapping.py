from __future__ import annotations

from pathlib import Path

from schemas.morgeninfo import (
    CompanyCommentBlock,
    ImportSourceMetadata,
    MorgeninfoDocument,
)
from services.author_backfill import get_missing_authors_overview
from services.backup import export_backup_zip, import_backup_zip
from services.company_mapping import (
    delete_mapping,
    find_mapping_candidates,
    get_linked_isins,
    load_mappings,
    upsert_mapping,
)
from services.composer import compose_document_filtered, list_available_companies
from services.rating_tracker import build_rating_dashboard_data
from services.search_index import reapply_company_mappings_in_index, sync_index
from services.storage import save_import


def _make_doc(
    doc_id: str,
    pub_date: str,
    name: str,
    isin: str,
    rating: str,
    author: str,
) -> MorgeninfoDocument:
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
        part2_companies=[
            CompanyCommentBlock(
                id="comp_01",
                order=1,
                company_name=name,
                isin=isin,
                rating=rating,
                price="CHF 100.0",
                headline=f"Update {name}",
                author=author,
                paragraphs=[f"Text zu {name}."],
                full_text=f"Text zu {name}.",
                source_pages=[2],
            )
        ],
        part3_macro_news=[],
    )


def test_company_mapping_isin_split_name_change_and_backup(tmp_path: Path) -> None:
    imp_dir = tmp_path / "imports"
    assets_dir = tmp_path / "assets"

    # Alte ISIN & alter Name -> später neue ISIN & neuer Name (ohne Autor im 2. Artikel)
    save_import(
        _make_doc("d1", "2026-06-01", "Holcim Alt AG", "CH0012214059", "gut", "Daniel Bosshard"),
        base_dir=imp_dir,
    )
    save_import(
        _make_doc("d2", "2026-11-15", "Holcim Ltd", "CH0999999999", "favorisiert", ""),
        base_dir=imp_dir,
    )
    # Namensänderung ohne ISIN
    save_import(
        _make_doc("d3", "2026-05-01", "Alpha Old GmbH", "", "neutral", "Marco Estermann"),
        base_dir=imp_dir,
    )
    save_import(
        _make_doc("d4", "2026-10-01", "Alpha New AG", "", "gut", "Marco Estermann"),
        base_dir=imp_dir,
    )

    m1 = upsert_mapping(
        canonical_name="Holcim Ltd",
        primary_isin="CH0999999999",
        isins=["CH0012214059", "CH0999999999"],
        aliases=["Holcim Alt AG"],
        note="Aktiensplit",
        base_dir=imp_dir,
    )
    upsert_mapping(
        canonical_name="Alpha New AG",
        aliases=["Alpha Old GmbH"],
        note="Umbenennung ohne ISIN",
        base_dir=imp_dir,
    )
    sync_index(imp_dir, force=True)

    # 1. Unternehmens-Filter vereint beide Paare zu je 1 Eintrag
    comps = list_available_companies(days=0, base_dir=imp_dir)
    assert {c["company_name"]: c["count"] for c in comps} == {
        "Alpha New AG": 2,
        "Holcim Ltd": 2,
    }

    # 2. Gefilterte Komposition liefert alle Kommentare beider ISINs
    filtered = compose_document_filtered(company_key="CH0999999999", base_dir=imp_dir)
    assert filtered is not None
    assert len(filtered.part2_companies) == 2

    # 3. Ratings-Dashboard erkennt durchgängige Historie & Wechsel
    rating_data = build_rating_dashboard_data(base_dir=imp_dir)
    assert rating_data["summary"]["total_companies"] == 2
    assert rating_data["summary"]["total_changes"] == 2
    snaps = {s["company_name"]: s for s in rating_data["snapshots"]}
    assert snaps["Holcim Ltd"]["current_rating"] == "favorisiert"
    assert snaps["Holcim Ltd"]["previous_rating"] == "gut"
    assert snaps["Alpha New AG"]["current_rating"] == "gut"
    assert snaps["Alpha New AG"]["previous_rating"] == "neutral"

    # 4. Smarte Autoren-Vorschläge nutzen Historie der alten ISIN
    missing = get_missing_authors_overview(base_dir=imp_dir)
    assert len(missing["companies"]) == 1
    assert missing["companies"][0]["suggested_author"] == "Daniel Bosshard"

    # 5. Linked ISINs (primäre ISIN zuerst)
    assert get_linked_isins("CH0012214059", base_dir=imp_dir) == ["CH0999999999", "CH0012214059"]

    # 6. Backup-ZIP sichert & stellt Mappings wieder her
    zbytes = export_backup_zip(imports_dir=imp_dir, assets_dir=assets_dir)
    dst_imp = tmp_path / "dst_imports"
    dst_assets = tmp_path / "dst_assets"
    import_backup_zip(zbytes, mode="replace", imports_dir=dst_imp, assets_dir=dst_assets)
    assert len(load_mappings(base_dir=dst_imp)) == 2
    assert len(list_available_companies(days=0, base_dir=dst_imp)) == 2

    # 7. Löschen trennt die ISINs nach Re-Sync wieder sauber
    assert delete_mapping(m1.id, base_dir=imp_dir) is True
    updated_rows = reapply_company_mappings_in_index(imp_dir)
    assert updated_rows >= 1
    assert len(list_available_companies(days=0, base_dir=imp_dir)) == 3


def test_find_mapping_candidates_detects_both_inconsistencies(tmp_path: Path) -> None:
    imp_dir = tmp_path / "imports"
    # 1) Gleicher Name, verschiedene ISINs
    save_import(_make_doc("d1", "2026-06-01", "Swiss Re", "CH0126881561", "gut", "Daniel Bosshard"), base_dir=imp_dir)
    save_import(_make_doc("d2", "2026-11-01", "Swiss Re", "CH0999888777", "gut", "Daniel Bosshard"), base_dir=imp_dir)
    # 2) Gleiche ISIN, verschiedene Namen
    save_import(_make_doc("d3", "2026-07-01", "BP p.l.c.", "GB0007980591", "neutral", "Marco Estermann"), base_dir=imp_dir)
    save_import(_make_doc("d4", "2026-12-01", "BP PLC", "GB0007980591", "favorisiert", "Marco Estermann"), base_dir=imp_dir)

    cands = find_mapping_candidates(base_dir=imp_dir)
    by_kind = {c["kind"]: c for c in cands}
    assert set(by_kind.keys()) == {"same_name_diff_isin", "same_isin_diff_name"}

    assert by_kind["same_name_diff_isin"]["canonical_name"] == "Swiss Re"
    assert by_kind["same_name_diff_isin"]["primary_isin"] == "CH0999888777"
    assert set(by_kind["same_name_diff_isin"]["isins"]) == {"CH0126881561", "CH0999888777"}

    assert by_kind["same_isin_diff_name"]["canonical_name"] == "BP PLC"
    assert by_kind["same_isin_diff_name"]["primary_isin"] == "GB0007980591"
    assert by_kind["same_isin_diff_name"]["aliases"] == ["BP p.l.c."]

    # Nach Mapping verschwinden beide aus den offenen Abweichungen
    upsert_mapping(
        canonical_name="Swiss Re",
        primary_isin="CH0999888777",
        isins=["CH0126881561", "CH0999888777"],
        base_dir=imp_dir,
    )
    upsert_mapping(
        canonical_name="BP PLC",
        primary_isin="GB0007980591",
        isins=["GB0007980591"],
        aliases=["BP p.l.c."],
        base_dir=imp_dir,
    )
    sync_index(imp_dir, force=True)
    assert find_mapping_candidates(base_dir=imp_dir) == []


def test_chart_generator_resolves_old_isin_via_mapping(tmp_path: Path, monkeypatch) -> None:
    from services import chart_generator
    from services.company_mapping import CompanyMappingEntry

    fake_mapping = [
        CompanyMappingEntry(
            id="m_swissre",
            canonical_name="Swiss Re",
            primary_isin="CH0126881561",
            isins=["CH0126881561", "CH_OLD_SWISSRE"],
        )
    ]
    monkeypatch.setattr(chart_generator, "load_mappings", lambda: fake_mapping)

    charts_dir = tmp_path / "charts"
    assets = chart_generator.build_isin_charts_for_companies(
        [{"isin": "CH_OLD_SWISSRE", "company_name": "Swiss Re", "publication_date": "2026-12-04"}],
        publication_date="2026-12-04",
        months=12,
        charts_dir=charts_dir,
    )
    assert "CH_OLD_SWISSRE" in assets
    assert "CH_OLD_SWISSRE@2026-12-04" in assets
    svg_file = charts_dir / Path(assets["CH_OLD_SWISSRE"]).name
    assert svg_file.exists()
    assert "<svg" in svg_file.read_text(encoding="utf-8")


def test_renderer_never_leaks_future_chart_to_older_article() -> None:
    import json
    from services.renderer import _prepare_payload_json

    doc = MorgeninfoDocument(
        id="composed_mix",
        source=ImportSourceMetadata(
            filename="Filter: Swiss Re",
            sha256="composed",
            page_count=1,
            publication_date="2026-12-04",
            pdf_created_at="",
            imported_at="2026-12-06T10:00:00+01:00",
        ),
        part2_companies=[
            CompanyCommentBlock(
                id="comp_01",
                order=1,
                company_name="Swiss Re",
                isin="CH0126881561",
                publication_date="2026-12-04",
                headline="Neu 2026",
                paragraphs=["Text 2026."],
                full_text="Text 2026.",
                source_pages=[2],
            ),
            CompanyCommentBlock(
                id="comp_02",
                order=2,
                company_name="Swiss Re",
                isin="CH0126881561",
                publication_date="2022-03-15",
                headline="Alt 2022",
                paragraphs=["Text 2022."],
                full_text="Text 2022.",
                source_pages=[2],
            ),
        ],
        part3_macro_news=[],
    )
    payload = json.loads(_prepare_payload_json(doc, chart_months=12))
    c_2026, c_2022 = payload["part2_companies"]
    assert c_2026["chart_asset"] is not None
    assert c_2022["chart_asset"] is None
    assert c_2022["chart_asset_wide"] is None
