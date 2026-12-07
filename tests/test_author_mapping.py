from __future__ import annotations

from pathlib import Path

from schemas.morgeninfo import (
    CompanyCommentBlock,
    ImportSourceMetadata,
    MacroNewsBlock,
    MorgeninfoDocument,
)
from services.author_mapping import (
    delete_author_mapping,
    find_author_mapping_candidates,
    load_author_mappings,
    resolve_canonical_author,
    upsert_author_mapping,
)
from services.backup import export_backup_zip, import_backup_zip
from services.rating_tracker import build_rating_dashboard_data
from services.search_index import (
    query_authors,
    reapply_author_mappings_in_index,
    sync_index,
)
from services.storage import save_import


def _make_doc(
    doc_id: str,
    pub_date: str,
    comp_author: str,
    macro_author: str = "",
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
                company_name="Nestle SA",
                isin="CH0038863350",
                rating="gut",
                price="CHF 85.0",
                headline="Solides Quartal",
                paragraphs=["Text."],
                full_text="Text.",
                author=comp_author,
            )
        ],
        part3_macro_news=[
            MacroNewsBlock(
                id="macro_01",
                order=1,
                column="left",
                headline="Zinsentscheid",
                paragraphs=["Makrotext."],
                full_text="Makrotext.",
                author=macro_author,
            )
        ]
        if macro_author
        else [],
    )


def test_author_mapping_detect_reapply_and_revert(tmp_path: Path) -> None:
    imp_dir = tmp_path / "imports"
    save_import(_make_doc("d1", "2026-01-10", "Max Müller", "M. Müller"), base_dir=imp_dir)
    save_import(_make_doc("d2", "2026-02-10", "Max Mueller"), base_dir=imp_dir)
    save_import(_make_doc("d3", "2026-03-10", "Max MülIer"), base_dir=imp_dir)
    save_import(_make_doc("d4", "2026-04-10", "Max Müller"), base_dir=imp_dir)

    sync_index(imp_dir, force=True)

    # Vor Mapping: mehrere Varianten im Index und Kandidaten erkannt
    authors_before = {a["author"] for a in query_authors(base_dir=imp_dir)}
    assert {"Max Müller", "Max Mueller", "M. Müller", "Max MülIer"}.issubset(authors_before)

    candidates = find_author_mapping_candidates(base_dir=imp_dir)
    assert len(candidates) == 1
    assert candidates[0]["canonical_name"] == "Max Müller"
    assert set(candidates[0]["aliases"]) == {"Max Mueller", "M. Müller", "Max MülIer"}

    # Mapping speichern & Index direkt aktualisieren
    entry = upsert_author_mapping(
        canonical_name="Max Müller",
        aliases=["Max Mueller", "M. Müller", "Max MülIer"],
        note="Umlaut/Initialen/Typo",
        base_dir=imp_dir,
    )
    updated_rows = reapply_author_mappings_in_index(base_dir=imp_dir)
    assert updated_rows == 3  # d1 macro (M. Müller), d2 comp, d3 comp

    authors_after = {a["author"]: a["count"] for a in query_authors(base_dir=imp_dir)}
    assert authors_after == {"Max Müller": 5}
    assert find_author_mapping_candidates(base_dir=imp_dir) == []

    # Rating-Dashboard übernimmt den kanonischen Autor
    dash = build_rating_dashboard_data(base_dir=imp_dir)
    assert dash["snapshots"][0]["author"] == "Max Müller"
    assert {h["author"] for h in dash["history"]} == {"Max Müller"}

    # Löschen stellt Originalnamen im Index wieder her
    assert delete_author_mapping(entry.id, base_dir=imp_dir) is True
    assert load_author_mappings(base_dir=imp_dir) == []
    reapply_author_mappings_in_index(base_dir=imp_dir)
    authors_reverted = {a["author"] for a in query_authors(base_dir=imp_dir)}
    assert "Max Mueller" in authors_reverted
    assert resolve_canonical_author("Max Mueller", base_dir=imp_dir) == "Max Mueller"


def test_author_mapping_backup_roundtrip(tmp_path: Path) -> None:
    src_imp = tmp_path / "src_imports"
    src_assets = tmp_path / "src_assets"
    save_import(_make_doc("d1", "2026-01-10", "Anna Meier"), base_dir=src_imp)
    upsert_author_mapping(
        canonical_name="Anna Meier",
        aliases=["A. Meier", "Anna Maier"],
        note="Typo",
        base_dir=src_imp,
    )

    zip_bytes = export_backup_zip(imports_dir=src_imp, assets_dir=src_assets)

    dst_imp = tmp_path / "dst_imports"
    dst_assets = tmp_path / "dst_assets"
    res = import_backup_zip(zip_bytes, mode="replace", imports_dir=dst_imp, assets_dir=dst_assets)
    assert res["imports"] == 1

    restored = load_author_mappings(base_dir=dst_imp)
    assert len(restored) == 1
    assert restored[0].canonical_name == "Anna Meier"
    assert restored[0].aliases == ["A. Meier", "Anna Maier"]
