from __future__ import annotations

from pathlib import Path
from services.pdf_importer import parse_morgeninfo_pdf_bytes
from services.storage import delete_import, list_imports, load_import, save_import

FIXTURE_PDF = Path(__file__).resolve().parent / "fixtures" / "LUKB-Morgeninfo.pdf"


def test_json_storage_roundtrip(tmp_path: Path) -> None:
    doc = parse_morgeninfo_pdf_bytes(FIXTURE_PDF.read_bytes(), filename="LUKB-Morgeninfo.pdf")
    saved_path = save_import(doc, base_dir=tmp_path)
    assert saved_path.exists()

    listed = list_imports(base_dir=tmp_path)
    assert len(listed) == 1
    assert listed[0]["id"] == doc.id
    assert listed[0]["publication_date"] == "2026-12-04"
    assert listed[0]["company_count"] == 4
    assert listed[0]["macro_count"] == 1

    loaded = load_import(doc.id, base_dir=tmp_path)
    assert loaded.id == doc.id
    assert len(loaded.part2_companies) == 4
    assert len(loaded.part3_macro_news) == 1

    assert delete_import(doc.id, base_dir=tmp_path) is True
    assert list_imports(base_dir=tmp_path) == []
