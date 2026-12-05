from __future__ import annotations

from pathlib import Path
import pymupdf
import pytest
from services.pdf_importer import parse_morgeninfo_pdf_bytes
from services.renderer import (
    compile_morgeninfo_pdf,
    compile_morgeninfo_svg,
    list_available_templates,
)

FIXTURE_PDF = Path(__file__).resolve().parent / "fixtures" / "LUKB-Morgeninfo.pdf"


def test_registry_contains_all_templates() -> None:
    template_ids = {t["id"] for t in list_available_templates()}
    assert {
        "klassisch",
        "modern",
        "modern_zweispaltig",
        "zweispaltig",
        "haupttext_fazit",
        "dreispaltig",
        "editorial_tufte",
    }.issubset(template_ids)


@pytest.mark.parametrize(
    "template_id",
    ["klassisch", "modern", "modern_zweispaltig", "zweispaltig", "haupttext_fazit", "dreispaltig", "editorial_tufte"],
)
def test_typst_pdf_and_svg_for_template(template_id: str) -> None:
    doc = parse_morgeninfo_pdf_bytes(FIXTURE_PDF.read_bytes(), filename="LUKB-Morgeninfo.pdf")
    pdf_bytes = compile_morgeninfo_pdf(doc, template_id=template_id)
    assert pdf_bytes.startswith(b"%PDF")
    assert len(pdf_bytes) > 5000

    svg_pages = compile_morgeninfo_svg(doc, template_id=template_id)
    assert len(svg_pages) >= 3
    assert all("<svg" in page for page in svg_pages)

    # Fokus & Makro muss in jedem Layout auf einer neuen Seite beginnen
    pdf_doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    first_page_text = pdf_doc[0].get_text()
    assert "4. Dezember 2026" in first_page_text or "4. DEZEMBER 2026" in first_page_text
    assert "Aktienmärkte" in first_page_text
    assert "SMI" in first_page_text
    assert "EUR/CHF" in first_page_text
    last_page_text = pdf_doc[-1].get_text()
    assert "Fokus" in last_page_text
    assert "JPM Funds" not in last_page_text
    assert "Abbildung 1: ISM-Einkaufsmanagerindizes" in last_page_text
    # Chart-Legende muss zwischen Fliesstext und Fazit liegen
    assert last_page_text.index("Abbildung 1:") < last_page_text.lower().index("fazit")
