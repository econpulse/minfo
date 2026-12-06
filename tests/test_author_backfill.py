from __future__ import annotations

from datetime import date
from pathlib import Path

from schemas.morgeninfo import (
    CompanyCommentBlock,
    ImportSourceMetadata,
    MacroNewsBlock,
    MorgeninfoDocument,
)
from services.author_backfill import (
    assign_authors_in_imports,
    get_missing_authors_overview,
)
from services.storage import load_import, save_import


def _make_doc(
    doc_id: str,
    pub_date: str,
    companies: list[tuple[str, str, str]],
    macros: list[tuple[str, str]] | None = None,
) -> MorgeninfoDocument:
    comp_blocks = [
        CompanyCommentBlock(
            id=f"comp_{i:02d}",
            order=i,
            company_name=name,
            isin=isin,
            headline=f"Headline {name}",
            author=author,
            paragraphs=[f"Text zu {name}."],
            full_text=f"Text zu {name}.",
            source_pages=[2],
        )
        for i, (name, isin, author) in enumerate(companies, start=1)
    ]
    macro_blocks = [
        MacroNewsBlock(
            id=f"macro_{i:02d}",
            order=i,
            column="left",
            headline=headline,
            author=author,
            paragraphs=[f"Makrotext {headline}."],
            full_text=f"Makrotext {headline}.",
            source_pages=[3],
        )
        for i, (headline, author) in enumerate(macros or [], start=1)
    ]
    return MorgeninfoDocument(
        id=doc_id,
        source=ImportSourceMetadata(
            filename=f"{doc_id}.pdf",
            sha256="abc",
            page_count=3,
            publication_date=pub_date,
            pdf_created_at="",
            imported_at="2026-12-05T10:00:00+01:00",
        ),
        part2_companies=comp_blocks,
        part3_macro_news=macro_blocks,
    )


def test_missing_authors_smart_suggestions_and_backfill(tmp_path: Path) -> None:
    # Historische Dokumente mit bekannten Autoren
    save_import(
        _make_doc(
            "d1",
            "2026-12-01",
            [("Swiss Re", "CH0126881561", "Daniel Bosshard"), ("BP PLC", "GB0007980591", "Marco Estermann")],
            macros=[("SNB Ausblick", "Reto Meier")],
        ),
        base_dir=tmp_path,
    )
    save_import(
        _make_doc(
            "d2",
            "2026-12-02",
            [("Swiss Re", "CH0126881561", "Daniel Bosshard"), ("Swiss Re", "CH0126881561", "Marco Estermann")],
            macros=[("EZB Zinsentscheid", "Reto Meier")],
        ),
        base_dir=tmp_path,
    )
    # Dokument mit fehlenden Autoren (Teil 2 & Teil 3)
    save_import(
        _make_doc(
            "d3",
            "2026-12-04",
            [("Swiss Re", "CH0126881561", ""), ("Unbekannt AG", "CH9999999999", "")],
            macros=[("Fokus Inflation", "")],
        ),
        base_dir=tmp_path,
    )

    overview = get_missing_authors_overview(base_dir=tmp_path)
    assert overview["all_authors"] == ["Daniel Bosshard", "Marco Estermann", "Reto Meier"]

    comp_by_name = {c["company_name"]: c for c in overview["companies"]}
    assert set(comp_by_name.keys()) == {"Swiss Re", "Unbekannt AG"}
    # Häufigster Autor für Swiss Re ist Daniel Bosshard (2x vs 1x)
    assert comp_by_name["Swiss Re"]["suggested_author"] == "Daniel Bosshard"
    # Kein historischer Autor für Unbekannt AG -> leer
    assert comp_by_name["Unbekannt AG"]["suggested_author"] == ""

    assert len(overview["macros"]) == 1
    assert overview["macros"][0]["suggested_author"] == "Reto Meier"

    # Einzelübernahme + Offenlassen (leerer author wird übersprungen)
    cnt, docs = assign_authors_in_imports(
        [
            {"doc_id": "d3", "kind": "company", "order": 1, "author": "Daniel Bosshard"},
            {"doc_id": "d3", "kind": "company", "order": 2, "author": ""},
        ],
        base_dir=tmp_path,
    )
    assert cnt == 1
    assert docs == ["d3"]

    reloaded = load_import("d3", base_dir=tmp_path)
    assert reloaded.part2_companies[0].author == "Daniel Bosshard"
    assert reloaded.part2_companies[1].author == ""

    # Massenübernahme für den Rest
    cnt2, docs2 = assign_authors_in_imports(
        [
            {"doc_id": "d3", "kind": "company", "order": 2, "author": "Marco Estermann"},
            {"doc_id": "d3", "kind": "macro", "order": 1, "author": "Reto Meier"},
        ],
        base_dir=tmp_path,
    )
    assert cnt2 == 2
    assert docs2 == ["d3"]

    after = get_missing_authors_overview(base_dir=tmp_path)
    assert after["companies"] == []
    assert after["macros"] == []
