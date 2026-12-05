from __future__ import annotations

from pathlib import Path

from services.pdf_importer import parse_morgeninfo_pdf_bytes
from services.renderer import _prepare_payload_json, compile_morgeninfo_pdf
from services.typography import bind_number_units

FIXTURE_PDF = Path(__file__).resolve().parent / "fixtures" / "LUKB-Morgeninfo.pdf"


def test_bind_number_units_rules() -> None:
    assert bind_number_units("Rendite 10 %") == "Rendite 10\u00a0%"
    assert bind_number_units("CHF 152.6") == "CHF\u00a0152.6"
    assert bind_number_units("USD 1 Mrd.") == "USD\u00a01\u00a0Mrd."
    assert bind_number_units("10 Mio. CHF") == "10\u00a0Mio.\u00a0CHF"
    assert bind_number_units("im 3. Quartal 2026") == "im 3.\u00a0Quartal 2026"
    assert bind_number_units("8. November 2026") == "8.\u00a0November 2026"
    assert bind_number_units("25 bps bzw. 20 °C") == "25\u00a0bps bzw. 20\u00a0°C"
    assert bind_number_units("10 Jahre später") == "10 Jahre später"
    assert bind_number_units("100\n%") == "100\n%"


def test_renderer_applies_nbsp_to_morgeninfo_payload() -> None:
    doc = parse_morgeninfo_pdf_bytes(FIXTURE_PDF.read_bytes(), filename="LUKB-Morgeninfo.pdf")
    payload = _prepare_payload_json(doc)
    assert "CHF\\u00a0152.6" in payload or "CHF\u00a0152.6" in payload
    assert "USD\\u00a01\\u00a0Mrd." in payload or "USD\u00a01\u00a0Mrd." in payload
    assert "2\\u00a0%" in payload or "2\u00a0%" in payload
    assert compile_morgeninfo_pdf(doc, template_id="modern_zweispaltig").startswith(b"%PDF")
