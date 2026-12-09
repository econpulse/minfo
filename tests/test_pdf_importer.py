from __future__ import annotations

from pathlib import Path
from services.pdf_importer import _append_or_merge_paragraph, parse_morgeninfo_pdf_bytes
from services.renderer import compile_morgeninfo_pdf

FIXTURE_PDF = Path(__file__).resolve().parent / "fixtures" / "LUKB-Morgeninfo.pdf"


def test_parse_reference_morgeninfo_pdf(tmp_path: Path) -> None:
    # Simuliere ein ISIN-Logo im Asset-Ordner
    logos_dir = tmp_path / "logos"
    logos_dir.mkdir(parents=True, exist_ok=True)
    (logos_dir / "CH0126881561.svg").write_text("<svg></svg>", encoding="utf-8")

    pdf_bytes = FIXTURE_PDF.read_bytes()
    doc = parse_morgeninfo_pdf_bytes(pdf_bytes, filename="LUKB-Morgeninfo.pdf", logos_dir=logos_dir)

    assert doc.source.publication_date == "2026-12-04"
    assert doc.source.pdf_created_at == "2026-12-04T08:50:12+01:00"
    assert doc.source.page_count == 5

    # Teil 1: Exakt 4 Marktdaten-Tabellen von Seite 1
    assert len(doc.part1_market_tables) == 4
    assert [t.title for t in doc.part1_market_tables] == [
        "Aktienmärkte",
        "Geld-/Kapitalmärkte",
        "Devisen",
        "Nicht-traditionelle",
    ]
    assert doc.part1_market_tables[0].rows[0].instrument == "SMI"
    assert doc.part1_market_tables[2].rows[0].instrument == "EUR/CHF"
    assert doc.part1_market_tables[3].rows[-1].instrument == "Bitcoin (USD)"

    # Teil 2: Exakt 4 Unternehmens-Blöcke
    assert len(doc.part2_companies) == 4
    names = [c.company_name for c in doc.part2_companies]
    assert names == [
        "Swiss Re",
        "Renault",
        "BP PLC",
        "JPM Funds - Europe Strategic Value Fund - A",
    ]

    swiss_re = doc.part2_companies[0]
    assert swiss_re.isin == "CH0126881561"
    assert swiss_re.rating == "gut"
    assert swiss_re.price == "CHF 152.6"
    assert swiss_re.headline == "Tieferes Gewinnziel 2027"
    assert swiss_re.author == "Daniel Bosshard"
    assert swiss_re.logo_asset == "logos/CH0126881561.svg"
    assert swiss_re.source_pages == [2]

    # BP PLC läuft über Seitenumbruch von Seite 3 auf Seite 4 weiter
    bp = doc.part2_companies[2]
    assert bp.isin == "GB0007980591"
    assert bp.rating == "favorisiert"
    assert bp.author == "Marco Estermann"
    assert bp.source_pages == [3, 4]
    assert "neu eingerichteten Treuhandfonds" in bp.full_text
    assert len(bp.paragraphs) == 2
    assert bp.paragraphs[1].startswith("Fazit:")
    assert "neu eingerichteten Treuhandfonds" in bp.paragraphs[1]

    # Logo-Extraktion: Swiss Re behält bestehendes SVG, Renault & BP PLC werden als PNG extrahiert
    renault = doc.part2_companies[1]
    jpm = doc.part2_companies[3]
    assert swiss_re.logo_asset == "logos/CH0126881561.svg"
    assert renault.logo_asset == "logos/FR0000131906.png"
    assert renault.author == "Daniel Bosshard"
    assert bp.logo_asset == "logos/GB0007980591.png"
    assert jpm.logo_asset is None
    assert jpm.author == "Andreas Müller"
    assert (logos_dir / "FR0000131906.png").read_bytes().startswith(b"\x89PNG")
    assert (logos_dir / "GB0007980591.png").read_bytes().startswith(b"\x89PNG")

    # Teil 3: Exakt 1 News-Spalte
    assert len(doc.part3_macro_news) == 1
    macro = doc.part3_macro_news[0]
    assert macro.column == "left"
    assert macro.headline == "Warten auf den US-Arbeitsmarktbericht"
    assert macro.author == ""
    assert macro.figure_captions == ["Abbildung 1: ISM-Einkaufsmanagerindizes"]
    assert len(macro.figure_assets) == 1
    assert macro.figure_assets[0].startswith("macro_charts/")
    assert macro.source_pages == [5]

    # Keine Fusszeilen, Seitenzahlen, Disclaimer, Seite-1-Tabellen oder Blocksatz-Doppelleerzeichen
    all_texts = [c.full_text for c in doc.part2_companies] + [m.full_text for m in doc.part3_macro_news]
    combined = "\n".join(all_texts)
    assert "Luzerner Kantonalbank AG" not in combined
    assert "Beratungscenter:" not in combined
    assert "keine Garantie für die Richtigkeit" not in combined
    assert "Aktienmärkte" not in combined
    assert "Abbildung 1:" not in combined
    assert "  " not in combined

    # Phase-2-Vorbereitung: Typst-Grundgerüst kompiliert direkt aus dem JSON
    compiled_pdf = compile_morgeninfo_pdf(doc)
    assert compiled_pdf.startswith(b"%PDF")


def test_fazit_cross_page_merge_even_after_period() -> None:
    paragraphs = [
        "Erster Absatz über das Unternehmen.",
        "Fazit: Erster Satz endet genau am Seitenende mit einem Punkt.",
    ]
    _append_or_merge_paragraph(
        paragraphs,
        "Zweiter Satz des Fazits auf der nächsten Seite.",
        is_cross_break=True,
    )
    assert len(paragraphs) == 2
    assert paragraphs[1] == (
        "Fazit: Erster Satz endet genau am Seitenende mit einem Punkt. "
        "Zweiter Satz des Fazits auf der nächsten Seite."
    )


def test_cross_page_split_isin_and_price_on_next_page() -> None:
    import pymupdf

    pdf = pymupdf.open()
    # Seite 1: Teil 1 Platzhalter
    p1 = pdf.new_page(width=595, height=842)
    p1.insert_text((37, 110), "Morgeninfo vom 04.12.2026", fontsize=12)

    # Seite 2: Teil 2 mit Name/Qualität links, Überschrift + Textanfang rechts (ohne ISIN/Kurs)
    p2 = pdf.new_page(width=595, height=842)
    p2.insert_text((37, 680), "LUKB Anlagequalität", fontsize=9)
    p2.insert_text((37, 692), "favorisiert", fontsize=9)
    p2.insert_text((37, 710), "Novartis AG", fontsize=9)
    p2.insert_text((180, 680), "Starkes Quartalsergebnis", fontname="hebo", fontsize=10.5)
    p2.insert_text((180, 700), "Der Pharmakonzern übertrifft die Erwartungen deutlich.", fontsize=9.5)

    # Seite 3: Fortsetzungstext rechts oben, Kurs & ISIN erst hier links oben
    p3 = pdf.new_page(width=595, height=842)
    p3.insert_text((37, 110), "Kurs", fontsize=9)
    p3.insert_text((37, 122), "CHF 98.50", fontsize=9)
    p3.insert_text((37, 140), "ISIN", fontsize=9)
    p3.insert_text((37, 152), "CH0012005267", fontsize=9)
    p3.insert_text((180, 110), "Fazit: Attraktive Bewertung. (Daniel Bosshard)", fontsize=9.5)

    doc = parse_morgeninfo_pdf_bytes(pdf.tobytes(), filename="split_test.pdf", extract_logos=False)
    assert len(doc.part2_companies) == 1
    comp = doc.part2_companies[0]
    assert comp.company_name == "Novartis AG"
    assert comp.rating == "favorisiert"
    assert comp.price == "CHF 98.50"
    assert comp.isin == "CH0012005267"
    assert comp.source_pages == [2, 3]
    assert comp.author == "Daniel Bosshard"


def test_same_page_isin_at_fazit_height() -> None:
    import pymupdf

    pdf = pymupdf.open()
    p1 = pdf.new_page(width=595, height=842)
    p1.insert_text((37, 110), "Morgeninfo vom 04.12.2026", fontsize=12)

    p2 = pdf.new_page(width=595, height=842)
    p2.insert_text((37, 120), "LUKB Anlagequalität", fontsize=9)
    p2.insert_text((37, 132), "gut", fontsize=9)
    p2.insert_text((37, 150), "Roche Holding AG", fontsize=9)
    p2.insert_text((180, 120), "Neue Studiendaten überzeugen", fontname="hebo", fontsize=10.5)
    p2.insert_text((180, 140), "Langer Kommentartext über mehrere Absätze.", fontsize=9.5)

    # ISIN steht auf derselben Seite > 90pt weiter unten auf Höhe des Fazits
    p2.insert_text((37, 360), "Kurs", fontsize=9)
    p2.insert_text((37, 372), "CHF 275.40", fontsize=9)
    p2.insert_text((37, 390), "ISIN", fontsize=9)
    p2.insert_text((37, 402), "CH0012032048", fontsize=9)
    p2.insert_text((180, 360), "Fazit: Weiterhin attraktiv. (Marco Estermann)", fontsize=9.5)

    doc = parse_morgeninfo_pdf_bytes(pdf.tobytes(), filename="same_page_split.pdf", extract_logos=False)
    assert len(doc.part2_companies) == 1
    comp = doc.part2_companies[0]
    assert comp.company_name == "Roche Holding AG"
    assert comp.rating == "gut"
    assert comp.price == "CHF 275.40"
    assert comp.isin == "CH0012032048"
    assert comp.author == "Marco Estermann"


def test_logo_versioning_preserves_changed_logos(tmp_path: Path) -> None:
    import pymupdf
    from services.pdf_importer import _save_extracted_logo

    logos_dir = tmp_path / "logos"

    def _make_pdf_with_color(rgb: tuple[int, int, int]) -> pymupdf.Document:
        pdf = pymupdf.open()
        page = pdf.new_page(width=200, height=200)
        pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 12, 12), False)
        pix.set_rect(pix.irect, rgb)
        page.insert_image(pymupdf.Rect(10, 10, 40, 40), pixmap=pix)
        return pdf

    pdf_v1 = _make_pdf_with_color((255, 0, 0))
    pdf_v2 = _make_pdf_with_color((0, 0, 255))

    xref1 = pdf_v1[0].get_images(full=True)[0][0]
    xref2 = pdf_v2[0].get_images(full=True)[0][0]

    path1 = _save_extracted_logo(pdf_v1, xref1, "CH0126881561", logos_dir)
    assert path1 == "logos/CH0126881561.png"

    # Gleiches Logo erneut -> keine neue Datei
    path1_again = _save_extracted_logo(pdf_v1, xref1, "CH0126881561", logos_dir)
    assert path1_again == path1
    assert len(list(logos_dir.iterdir())) == 1

    # Geändertes Logo -> versionierte Datei <ISIN>_<hash>.png
    path2 = _save_extracted_logo(pdf_v2, xref2, "CH0126881561", logos_dir)
    assert path2 is not None
    assert path2 != path1
    assert path2.startswith("logos/CH0126881561_")
    assert len(list(logos_dir.iterdir())) == 2

    # Zweites Logo erneut -> wiederverwendet statt Duplikat
    path2_again = _save_extracted_logo(pdf_v2, xref2, "CH0126881561", logos_dir)
    assert path2_again == path2
    assert len(list(logos_dir.iterdir())) == 2


def test_closely_spaced_consecutive_companies_not_merged() -> None:
    import pymupdf

    pdf = pymupdf.open()
    p1 = pdf.new_page(width=595, height=842)
    p1.insert_text((37, 110), "Morgeninfo vom 09.12.2026", fontsize=12)

    p2 = pdf.new_page(width=595, height=842)
    # Erstes Unternehmen (kurzer Text, ISIN endet bei y ~ 335)
    p2.insert_text((37, 254), "LUKB Anlagequalität:", fontsize=9)
    p2.insert_text((37, 266), "favorisiert", fontsize=9)
    p2.insert_text((37, 293), "Nestlé", fontsize=9)
    p2.insert_text((37, 308), "Kurs", fontsize=9)
    p2.insert_text((80, 308), "CHF 87.6", fontsize=9)
    p2.insert_text((37, 325), "ISIN", fontsize=9)
    p2.insert_text((80, 325), "CH0038863350", fontsize=9)
    p2.insert_text((170, 175), "Möglicher Cyberangriff", fontname="hebo", fontsize=10)
    p2.insert_text((170, 195), "Kurzer Beitrag.", fontsize=9.5)

    # Zweites Unternehmen startet nur ~86pt unterhalb (y = 421)
    p2.insert_text((37, 421), "LUKB Anlagequalität:", fontsize=9)
    p2.insert_text((37, 433), "gut", fontsize=9)
    p2.insert_text((37, 459), "Swiss Prime Site (SPS)", fontsize=9)
    p2.insert_text((37, 475), "Kurs", fontsize=9)
    p2.insert_text((80, 475), "CHF 133.8", fontsize=9)
    p2.insert_text((37, 492), "ISIN", fontsize=9)
    p2.insert_text((80, 492), "CH0008038389", fontsize=9)
    p2.insert_text((170, 365), "Gewinn aus Liegenschaftsverkäufen", fontname="hebo", fontsize=10)
    p2.insert_text((170, 385), "Zweiter Beitrag.", fontsize=9.5)

    doc = parse_morgeninfo_pdf_bytes(pdf.tobytes(), filename="close_spacing.pdf", extract_logos=False)
    assert len(doc.part2_companies) == 2

    first, second = doc.part2_companies
    assert first.company_name == "Nestlé"
    assert first.isin == "CH0038863350"
    assert first.price == "CHF 87.6"
    assert first.rating == "favorisiert"

    assert second.company_name == "Swiss Prime Site (SPS)"
    assert second.isin == "CH0008038389"
    assert second.price == "CHF 133.8"
    assert second.rating == "gut"
