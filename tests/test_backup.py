from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

from schemas.morgeninfo import (
    CompanyCommentBlock,
    ImportSourceMetadata,
    MorgeninfoDocument,
)
from services.backup import export_backup_zip, import_backup_zip
from services.composer import compose_document_filtered
from services.storage import list_imports, save_import


def _make_doc(doc_id: str, pub_date: str, company: str, author: str) -> MorgeninfoDocument:
    return MorgeninfoDocument(
        id=doc_id,
        source=ImportSourceMetadata(
            filename=f"{doc_id}.pdf",
            sha256="abc123",
            page_count=2,
            publication_date=pub_date,
            pdf_created_at="",
            imported_at="2026-12-06T10:00:00+01:00",
        ),
        part2_companies=[
            CompanyCommentBlock(
                id="comp_01",
                order=1,
                company_name=company,
                isin="CH0126881561",
                headline=f"Headline {company}",
                author=author,
                paragraphs=[f"Analyse zu {company}."],
                full_text=f"Analyse zu {company}.",
                source_pages=[2],
            )
        ],
        part3_macro_news=[],
    )


def test_backup_export_and_import_merge_and_replace(tmp_path: Path) -> None:
    src_imports = tmp_path / "src_imports"
    src_assets = tmp_path / "src_assets"
    (src_assets / "macro_charts").mkdir(parents=True)
    (src_assets / "logos").mkdir(parents=True)
    (src_assets / "macro_charts" / "chart1.png").write_bytes(b"PNG_CHART")
    (src_assets / "logos" / "CH0126881561.png").write_bytes(b"PNG_LOGO")

    save_import(_make_doc("d1", "2026-12-04", "Swiss Re", "Daniel Bosshard"), base_dir=src_imports)

    zip_bytes = export_backup_zip(imports_dir=src_imports, assets_dir=src_assets)
    with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
        names = set(zf.namelist())
        assert "manifest.json" in names
        assert "imports/d1.json" in names
        assert "assets/macro_charts/chart1.png" in names
        assert "assets/logos/CH0126881561.png" in names
        manifest = json.loads(zf.read("manifest.json"))
        assert manifest["imports_count"] == 1
        assert manifest["macro_charts_count"] == 1
        assert manifest["logos_count"] == 1

    # Merge into destination that already has d2
    dst_imports = tmp_path / "dst_imports"
    dst_assets = tmp_path / "dst_assets"
    save_import(_make_doc("d2", "2026-12-05", "Nestle", "Marco Estermann"), base_dir=dst_imports)

    stats = import_backup_zip(zip_bytes, mode="merge", imports_dir=dst_imports, assets_dir=dst_assets)
    assert stats == {"imports": 1, "macro_charts": 1, "logos": 1, "skipped": 0}
    assert {it["id"] for it in list_imports(base_dir=dst_imports)} == {"d1", "d2"}
    assert (dst_assets / "macro_charts" / "chart1.png").read_bytes() == b"PNG_CHART"
    assert (dst_assets / "logos" / "CH0126881561.png").read_bytes() == b"PNG_LOGO"

    # Search index was synced on restore
    filtered = compose_document_filtered(author="Daniel Bosshard", base_dir=dst_imports)
    assert filtered is not None
    assert len(filtered.part2_companies) == 1

    # Replace mode removes d2 and keeps only backup content
    stats_rep = import_backup_zip(zip_bytes, mode="replace", imports_dir=dst_imports, assets_dir=dst_assets)
    assert stats_rep["imports"] == 1
    assert [it["id"] for it in list_imports(base_dir=dst_imports)] == ["d1"]


def test_backup_import_rejects_path_traversal_and_invalid_json(tmp_path: Path) -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("../evil.json", "{}")
        zf.writestr("imports/bad.json", "{not valid json")
        zf.writestr("unknown/file.txt", "hello")

    dst_imports = tmp_path / "imports"
    dst_assets = tmp_path / "assets"
    stats = import_backup_zip(buf.getvalue(), mode="merge", imports_dir=dst_imports, assets_dir=dst_assets)
    assert stats == {"imports": 0, "macro_charts": 0, "logos": 0, "skipped": 3}
    assert not (tmp_path / "evil.json").exists()
