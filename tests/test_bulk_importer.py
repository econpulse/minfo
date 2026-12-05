from __future__ import annotations

import io
import zipfile
from pathlib import Path
from services.pdf_importer import import_pdf_or_zip_batch

FIXTURE_PDF = Path(__file__).resolve().parent / "fixtures" / "LUKB-Morgeninfo.pdf"


def test_bulk_zip_and_multi_pdf_deduplicates_isin_logos(tmp_path: Path) -> None:
    pdf_bytes = FIXTURE_PDF.read_bytes()
    logos_dir = tmp_path / "logos"

    # ZIP mit zwei PDFs + __MACOSX-Eintrag + Nicht-PDF
    zip_buf = io.BytesIO()
    with zipfile.ZipFile(zip_buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("2026-12-04/LUKB-Morgeninfo-A.pdf", pdf_bytes)
        zf.writestr("2026-12-04/LUKB-Morgeninfo-B.pdf", pdf_bytes)
        zf.writestr("__MACOSX/._LUKB-Morgeninfo-A.pdf", b"junk")
        zf.writestr("readme.txt", b"ignored")

    batch1 = import_pdf_or_zip_batch(
        [("archiv.zip", zip_buf.getvalue()), ("einzel.pdf", pdf_bytes)],
        logos_dir=logos_dir,
    )
    assert len(batch1.documents) == 3
    assert batch1.errors == []
    assert batch1.new_logos_count == 3

    logo_files = sorted(p.name for p in logos_dir.iterdir())
    assert logo_files == ["CH0126881561.png", "FR0000131906.png", "GB0007980591.png"]

    # Zweiter sequentieller Import hintereinander darf keine doppelten Logos anlegen
    batch2 = import_pdf_or_zip_batch([("nochmal.pdf", pdf_bytes)], logos_dir=logos_dir)
    assert len(batch2.documents) == 1
    assert batch2.errors == []
    assert batch2.new_logos_count == 0
    assert sorted(p.name for p in logos_dir.iterdir()) == logo_files
