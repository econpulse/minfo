"""
Typst-Rendering-Service für LUKB-Morgeninfo (analog LUKB Article-Editor).
Kompiliert MorgeninfoDocument-JSON via Python-Typst-Binding in-memory zu
druckfertigen PDFs oder seitenweisen SVGs für die Live-Vorschau.
"""

from __future__ import annotations

import json
import shutil
import threading
from pathlib import Path
from typing import Any
import typst

from config import ASSETS_DIR, FONTS_DIR, LOGOS_DIR, TEMPLATES_DIR, TYPST_CACHE_DIR, WWW_DIR
from schemas.morgeninfo import MorgeninfoDocument
from services.chart_generator import build_isin_charts_for_companies
from services.pdf_importer import resolve_isin_logo_asset

_COMPILER_CACHE: dict[str, tuple[float, typst.Compiler]] = {}
_COMPILER_LOCK = threading.RLock()

DEFAULT_TEMPLATE_ID = "klassisch"
DEFAULT_CHART_MONTHS = 12


def list_available_templates() -> list[dict[str, Any]]:
    """Lädt die verfügbaren Typst-Templates aus templates/registry.json."""
    registry_path = TEMPLATES_DIR / "registry.json"
    if registry_path.exists():
        data = json.loads(registry_path.read_text(encoding="utf-8"))
        templates = data.get("templates", [])
        if templates:
            return templates
    return [
        {
            "id": DEFAULT_TEMPLATE_ID,
            "name": "Klassisch (Original-Layout)",
            "description": "Nachbildung des klassischen LUKB-Morgeninfo-Layouts.",
        }
    ]


def _get_font_paths() -> list[Path]:
    paths: list[Path] = []
    if FONTS_DIR.exists():
        paths.append(FONTS_DIR)
    return paths


def _prepare_typst_workdir(template_id: str = DEFAULT_TEMPLATE_ID) -> tuple[Path, float]:
    """Synchronisiert Template, LUKB-Logo und Asset-Ordner in das Typst-Arbeitsverzeichnis."""
    with _COMPILER_LOCK:
        TYPST_CACHE_DIR.mkdir(parents=True, exist_ok=True)
        src_tpl = TEMPLATES_DIR / template_id / "template.typ"
        if not src_tpl.exists():
            raise FileNotFoundError(f"Typst-Template nicht gefunden: {src_tpl}")

        src_mtime = src_tpl.stat().st_mtime
        dst_dir = TYPST_CACHE_DIR / template_id
        dst_dir.mkdir(parents=True, exist_ok=True)
        dst_tpl = dst_dir / "template.typ"
        if not dst_tpl.exists() or dst_tpl.stat().st_mtime < src_mtime:
            shutil.copy2(src_tpl, dst_tpl)

        logo_src = WWW_DIR / "img" / "LUKB-Logo.svg"
        if logo_src.exists():
            logo_dst = TYPST_CACHE_DIR / "LUKB-Logo.svg"
            if not logo_dst.exists() or logo_dst.stat().st_mtime < logo_src.stat().st_mtime:
                shutil.copy2(logo_src, logo_dst)

        if ASSETS_DIR.exists():
            dst_assets = TYPST_CACHE_DIR / "assets"
            shutil.copytree(ASSETS_DIR, dst_assets, dirs_exist_ok=True)

        return dst_tpl, src_mtime


def _get_or_create_compiler(template_id: str) -> typst.Compiler:
    with _COMPILER_LOCK:
        work_typ, src_mtime = _prepare_typst_workdir(template_id)
        cached = _COMPILER_CACHE.get(template_id)
        if cached is not None and cached[0] == src_mtime:
            return cached[1]
        compiler = typst.Compiler(
            input=work_typ,
            root=TYPST_CACHE_DIR,
            font_paths=_get_font_paths(),
        )
        _COMPILER_CACHE[template_id] = (src_mtime, compiler)
        return compiler


def _prepare_payload_json(doc: MorgeninfoDocument, chart_months: int = DEFAULT_CHART_MONTHS) -> str:
    """Ergänzt dynamisch vorhandene ISIN-Logos sowie 12M-Kurscharts aus `ts_db` und serialisiert zu JSON."""
    data = doc.model_dump()
    companies = data.get("part2_companies", [])
    for comp in companies:
        isin = comp.get("isin", "")
        resolved = resolve_isin_logo_asset(isin, logos_dir=LOGOS_DIR)
        if resolved:
            comp["logo_asset"] = resolved
        else:
            # Sicherstellen, dass kein veralteter Pfad auf eine fehlende Datei zeigt
            existing = comp.get("logo_asset")
            if existing and not (ASSETS_DIR / existing).exists():
                comp["logo_asset"] = None

    chart_map = build_isin_charts_for_companies(
        companies,
        publication_date=doc.source.publication_date,
        months=chart_months,
        charts_dir=TYPST_CACHE_DIR / "charts",
    )
    for comp in companies:
        isin_upper = str(comp.get("isin") or "").strip().upper()
        eff_pub = str(comp.get("publication_date") or doc.source.publication_date or "").strip()
        if isin_upper:
            comp["chart_asset"] = (
                chart_map.get(f"{isin_upper}@{eff_pub}")
                or chart_map.get(isin_upper)
            )
        else:
            comp["chart_asset"] = None

    for macro in data.get("part3_macro_news", []):
        valid_figs = [
            f for f in (macro.get("figure_assets") or [])
            if f and (ASSETS_DIR / f).exists()
        ]
        macro["figure_assets"] = valid_figs

    return json.dumps(data, ensure_ascii=False)


def compile_morgeninfo_pdf(
    doc: MorgeninfoDocument,
    template_id: str = DEFAULT_TEMPLATE_ID,
    chart_months: int = DEFAULT_CHART_MONTHS,
) -> bytes:
    """Kompiliert ein MorgeninfoDocument in-memory zu einem Typst-PDF."""
    compiler = _get_or_create_compiler(template_id)
    payload_json = _prepare_payload_json(doc, chart_months=chart_months)
    result = compiler.compile(
        format="pdf",
        sys_inputs={"morgeninfo_json": payload_json},
    )
    if isinstance(result, list):
        return b"".join(result)
    return result


def compile_morgeninfo_svg(
    doc: MorgeninfoDocument,
    template_id: str = DEFAULT_TEMPLATE_ID,
    chart_months: int = DEFAULT_CHART_MONTHS,
) -> list[str]:
    """Kompiliert ein MorgeninfoDocument in-memory zu einer Liste von SVG-Seiten."""
    compiler = _get_or_create_compiler(template_id)
    payload_json = _prepare_payload_json(doc, chart_months=chart_months)
    compiled = compiler.compile(
        format="svg",
        sys_inputs={"morgeninfo_json": payload_json},
    )
    pages_bytes = [compiled] if isinstance(compiled, bytes) else list(compiled)
    return [page.decode("utf-8") for page in pages_bytes]
