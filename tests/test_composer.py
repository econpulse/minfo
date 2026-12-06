from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

from schemas.morgeninfo import (
    CompanyCommentBlock,
    ImportSourceMetadata,
    MorgeninfoDocument,
)
from services.composer import (
    compose_document_by_author,
    compose_document_by_company,
    compose_document_by_keyword,
    compose_document_filtered,
    count_filtered_blocks,
    list_available_authors,
    list_available_companies,
    list_available_dates,
)
from services.renderer import compile_morgeninfo_pdf, compile_morgeninfo_svg, list_available_templates
from services.storage import save_import


def _make_doc(doc_id: str, pub_date: date, companies: list[tuple[str, str, str]]) -> MorgeninfoDocument:
    blocks = [
        CompanyCommentBlock(
            id=f"comp_{i:02d}",
            order=i,
            company_name=name,
            isin=isin,
            rating="gut",
            price="CHF 100.0",
            headline=f"Headline {name} ({pub_date.isoformat()})",
            author=author,
            paragraphs=[f"Kommentar zu {name}.", f"Fazit: Positiv. ({author})"],
            full_text=f"Headline {name}\n\nKommentar zu {name}.\n\nFazit: Positiv. ({author})",
            source_pages=[2],
        )
        for i, (name, isin, author) in enumerate(companies, start=1)
    ]
    return MorgeninfoDocument(
        id=doc_id,
        source=ImportSourceMetadata(
            filename=f"{doc_id}.pdf",
            sha256="abc123",
            page_count=2,
            publication_date=pub_date.isoformat(),
            pdf_created_at="",
            imported_at="2026-12-05T10:00:00+01:00",
        ),
        part2_companies=blocks,
        part3_macro_news=[],
    )


def test_composer_author_and_company_timeframes(tmp_path: Path) -> None:
    ref = date(2026, 12, 5)
    # 10 Tage alt -> in 30, 90, 180
    save_import(
        _make_doc("d10", ref - timedelta(days=10), [("Swiss Re", "CH0126881561", "Daniel Bosshard")]),
        base_dir=tmp_path,
    )
    # 60 Tage alt -> in 90, 180
    save_import(
        _make_doc(
            "d60",
            ref - timedelta(days=60),
            [("Swiss Re", "CH0126881561", "Daniel Bosshard"), ("BP PLC", "GB0007980591", "Marco Estermann")],
        ),
        base_dir=tmp_path,
    )
    # 150 Tage alt -> nur in 180
    save_import(
        _make_doc("d150", ref - timedelta(days=150), [("Renault", "FR0000131906", "Daniel Bosshard")]),
        base_dir=tmp_path,
    )
    # 220 Tage alt -> in keinem Fenster
    save_import(
        _make_doc("d220", ref - timedelta(days=220), [("Nestle", "CH0038863350", "Andreas Müller")]),
        base_dir=tmp_path,
    )

    authors_30 = list_available_authors(days=30, ref_date=ref, base_dir=tmp_path)
    assert authors_30 == [{"author": "Daniel Bosshard", "count": 1}]

    authors_90 = list_available_authors(days=90, ref_date=ref, base_dir=tmp_path)
    assert {a["author"]: a["count"] for a in authors_90} == {
        "Daniel Bosshard": 2,
        "Marco Estermann": 1,
    }

    authors_180 = list_available_authors(days=180, ref_date=ref, base_dir=tmp_path)
    assert {a["author"]: a["count"] for a in authors_180} == {
        "Daniel Bosshard": 3,
        "Marco Estermann": 1,
    }

    # Komposition nach Autor
    doc_author = compose_document_by_author("Daniel Bosshard", days=180, ref_date=ref, base_dir=tmp_path)
    assert doc_author is not None
    assert len(doc_author.part2_companies) == 3
    assert [c.order for c in doc_author.part2_companies] == [1, 2, 3]
    assert all(c.publication_date != "" for c in doc_author.part2_companies)
    assert compile_morgeninfo_pdf(doc_author, template_id="editorial_tufte").startswith(b"%PDF")

    # Komposition nach Unternehmen (ISIN)
    comps_90 = list_available_companies(days=90, ref_date=ref, base_dir=tmp_path)
    assert {c["isin"]: c["count"] for c in comps_90} == {
        "CH0126881561": 2,
        "GB0007980591": 1,
    }
    doc_comp = compose_document_by_company("CH0126881561", days=90, ref_date=ref, base_dir=tmp_path)
    assert doc_comp is not None
    assert len(doc_comp.part2_companies) == 2
    assert all(c.publication_date != "" for c in doc_comp.part2_companies)
    assert compile_morgeninfo_pdf(doc_comp, template_id="klassisch").startswith(b"%PDF")

    # Sortierung nach Alphabet und Anzahl Kommentare (auf/ab)
    assert [a["author"] for a in list_available_authors(days=180, sort_by="alpha_asc", ref_date=ref, base_dir=tmp_path)] == [
        "Daniel Bosshard",
        "Marco Estermann",
    ]
    assert [a["author"] for a in list_available_authors(days=180, sort_by="alpha_desc", ref_date=ref, base_dir=tmp_path)] == [
        "Marco Estermann",
        "Daniel Bosshard",
    ]
    assert [a["author"] for a in list_available_authors(days=180, sort_by="count_desc", ref_date=ref, base_dir=tmp_path)] == [
        "Daniel Bosshard",
        "Marco Estermann",
    ]
    assert [a["author"] for a in list_available_authors(days=180, sort_by="count_asc", ref_date=ref, base_dir=tmp_path)] == [
        "Marco Estermann",
        "Daniel Bosshard",
    ]
    assert [c["company_name"] for c in list_available_companies(days=180, sort_by="count_desc", ref_date=ref, base_dir=tmp_path)][0] == "Swiss Re"

    # Schlagwort-Suche
    kw_doc = compose_document_by_keyword("Swiss", days=180, ref_date=ref, base_dir=tmp_path)
    assert kw_doc is not None
    assert len(kw_doc.part2_companies) == 2
    assert compose_document_by_keyword("UNBEKANNTES_WORT", days=180, ref_date=ref, base_dir=tmp_path) is None

    # Kombinierter Filter (Datum + Autor + Unternehmen + Keyword)
    d10_iso = (ref - timedelta(days=10)).isoformat()
    filtered = compose_document_filtered(
        publication_date=d10_iso,
        author="Daniel Bosshard",
        company_key="CH0126881561",
        keyword="Positiv",
        base_dir=tmp_path,
    )
    assert filtered is not None
    assert len(filtered.part2_companies) == 1
    assert filtered.part2_companies[0].publication_date == d10_iso
    # UND-Verknüpfung: Autor ohne passendes Keyword liefert None
    assert compose_document_filtered(
        author="Daniel Bosshard",
        keyword="UNBEKANNTES_KEYWORD",
        base_dir=tmp_path,
    ) is None

    # "Ohne Autor" (__none__) filtert nur Blöcke ohne Autor
    doc_no_author = _make_doc("d_noauth", ref, [("NoAuth AG", "CH0000000001", "")])
    save_import(doc_no_author, base_dir=tmp_path)
    only_no_auth = compose_document_filtered(author="__none__", base_dir=tmp_path)
    assert only_no_auth is not None
    assert [c.company_name for c in only_no_auth.part2_companies] == ["NoAuth AG"]
    only_daniel = compose_document_filtered(author="Daniel Bosshard", base_dir=tmp_path)
    assert only_daniel is not None
    assert all(c.author == "Daniel Bosshard" for c in only_daniel.part2_companies)

    # Gelbe Keyword-Markierung nur in der Typst-SVG-Preview
    for tpl in list_available_templates():
        svgs_plain = compile_morgeninfo_svg(filtered, template_id=tpl["id"])
        svgs_hl = compile_morgeninfo_svg(filtered, template_id=tpl["id"], highlight_keyword="Positiv")
        assert svgs_plain and "#fde047" not in "".join(svgs_plain).lower()
        assert svgs_hl and "#fde047" in "".join(svgs_hl).lower()


def test_faceted_filters_boolean_search_and_limits(tmp_path: Path) -> None:
    ref = date(2026, 12, 5)
    save_import(
        _make_doc(
            "d1",
            ref - timedelta(days=2),
            [("Swiss Re", "CH0126881561", "Daniel Bosshard"), ("BP PLC", "GB0007980591", "Marco Estermann")],
        ),
        base_dir=tmp_path,
    )
    save_import(
        _make_doc(
            "d2",
            ref - timedelta(days=45),
            [("Renault", "FR0000131906", "Daniel Bosshard")],
        ),
        base_dir=tmp_path,
    )

    # list_available_dates respects days window
    assert list_available_dates(days=30, ref_date=ref, base_dir=tmp_path) == [(ref - timedelta(days=2)).isoformat()]
    assert len(list_available_dates(days=90, ref_date=ref, base_dir=tmp_path)) == 2

    # Faceted authors/companies
    authors_for_bp = list_available_authors(days=90, company_key="GB0007980591", ref_date=ref, base_dir=tmp_path)
    assert [a["author"] for a in authors_for_bp] == ["Marco Estermann"]
    comps_for_marco = list_available_companies(days=90, author="Marco Estermann", ref_date=ref, base_dir=tmp_path)
    assert [c["isin"] for c in comps_for_marco] == ["GB0007980591"]

    # OR, exact phrase, and -exclusion
    or_doc = compose_document_filtered(keyword="Swiss OR Renault", days=90, ref_date=ref, base_dir=tmp_path)
    assert or_doc is not None
    assert {c.company_name for c in or_doc.part2_companies} == {"Swiss Re", "Renault"}

    excl_doc = compose_document_filtered(keyword="Kommentar -Renault", days=90, ref_date=ref, base_dir=tmp_path)
    assert excl_doc is not None
    assert {c.company_name for c in excl_doc.part2_companies} == {"Swiss Re", "BP PLC"}

    phrase_doc = compose_document_filtered(keyword='"Kommentar zu BP"', days=90, ref_date=ref, base_dir=tmp_path)
    assert phrase_doc is not None
    assert [c.company_name for c in phrase_doc.part2_companies] == ["BP PLC"]
    assert phrase_doc.part2_companies[0].source_doc_id == "d1"

    # count, limit, relevance sort, and safe slug length
    assert count_filtered_blocks(keyword="Kommentar", days=90, ref_date=ref, base_dir=tmp_path) == 3
    limited = compose_document_filtered(
        keyword="Kommentar",
        days=90,
        limit=2,
        sort_by="relevance",
        ref_date=ref,
        base_dir=tmp_path,
    )
    assert limited is not None
    assert len(limited.part2_companies) == 2

    long_kw = " ".join(["keyword"] * 20)
    long_doc = compose_document_filtered(keyword=f"Kommentar OR {long_kw}", days=90, ref_date=ref, base_dir=tmp_path)
    assert long_doc is not None
    assert len(long_doc.id) <= 72
