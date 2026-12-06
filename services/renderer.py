"""
Typst-Rendering-Service für LUKB-Morgeninfo (analog LUKB Article-Editor).
Kompiliert MorgeninfoDocument-JSON via Python-Typst-Binding in-memory zu
druckfertigen PDFs oder seitenweisen SVGs für die Live-Vorschau.
"""

from __future__ import annotations

from collections import OrderedDict
import hashlib
import json
import re
import shutil
import threading
from pathlib import Path
from typing import Any
import typst

from config import ASSETS_DIR, FONTS_DIR, LOGOS_DIR, TEMPLATES_DIR, TYPST_CACHE_DIR, WWW_DIR
from database.repository import parse_flexible_date
from schemas.morgeninfo import MorgeninfoDocument
from services.chart_generator import build_isin_charts_for_companies
from services.company_mapping import get_linked_isins
from services.pdf_importer import resolve_isin_logo_asset
from services.typography import bind_number_units

_COMPILER_CACHE: dict[str, tuple[float, typst.Compiler]] = {}
_COMPILER_LOCK = threading.RLock()
_ASSETS_SYNCED = False
_RENDER_CACHE_LOCK = threading.Lock()
_PDF_RENDER_CACHE: OrderedDict[str, bytes] = OrderedDict()
_SVG_RENDER_CACHE: OrderedDict[str, list[str]] = OrderedDict()
_RENDER_CACHE_MAX_SIZE = 32


def invalidate_assets_cache() -> None:
    """Erzwingt beim nächsten Render eine erneute inkrementelle Asset-Synchronisation."""
    global _ASSETS_SYNCED
    with _COMPILER_LOCK:
        _ASSETS_SYNCED = False
        _PDF_RENDER_CACHE.clear()
        _SVG_RENDER_CACHE.clear()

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


def _sync_dir_incremental(src_dir: Path, dst_dir: Path) -> None:
    """Kopiert nur neue oder geänderte Dateien inkrementell (vermeidet teures copytree bei jedem Render)."""
    if not src_dir.exists():
        return
    for src_file in src_dir.rglob("*"):
        if not src_file.is_file():
            continue
        rel = src_file.relative_to(src_dir)
        dst_file = dst_dir / rel
        try:
            if not dst_file.exists() or dst_file.stat().st_mtime < src_file.stat().st_mtime:
                dst_file.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src_file, dst_file)
        except OSError:
            continue


def _prepare_typst_workdir(template_id: str = DEFAULT_TEMPLATE_ID) -> tuple[Path, float]:
    """Synchronisiert Template, LUKB-Logo und Asset-Ordner inkrementell in das Typst-Arbeitsverzeichnis."""
    global _ASSETS_SYNCED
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

        if not _ASSETS_SYNCED and ASSETS_DIR.exists():
            _sync_dir_incremental(ASSETS_DIR, TYPST_CACHE_DIR / "assets")
            _ASSETS_SYNCED = True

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


def _prepare_payload_json(
    doc: MorgeninfoDocument,
    chart_months: int = DEFAULT_CHART_MONTHS,
    highlight_keyword: str = "",
) -> str:
    """Ergänzt dynamisch vorhandene ISIN-Logos sowie 12M-Kurscharts aus `ts_db` und serialisiert zu JSON."""
    data = doc.model_dump()
    companies = data.get("part2_companies", [])
    for comp in companies:
        existing = comp.get("logo_asset")
        if existing and (ASSETS_DIR / existing).exists():
            continue
        isin = comp.get("isin", "")
        resolved = None
        for cand_isin in get_linked_isins(isin, comp.get("company_name", "")):
            resolved = resolve_isin_logo_asset(cand_isin, logos_dir=LOGOS_DIR)
            if resolved:
                break
        comp["logo_asset"] = resolved if resolved else None

    chart_map = build_isin_charts_for_companies(
        companies,
        publication_date=doc.source.publication_date,
        months=chart_months,
        charts_dir=TYPST_CACHE_DIR / "charts",
        wide=False,
    )
    chart_map_wide = build_isin_charts_for_companies(
        companies,
        publication_date=doc.source.publication_date,
        months=chart_months,
        charts_dir=TYPST_CACHE_DIR / "charts",
        wide=True,
    )
    for comp in companies:
        isin_upper = str(comp.get("isin") or "").strip().upper()
        eff_pub_dt = parse_flexible_date(comp.get("publication_date") or doc.source.publication_date)
        eff_pub_key = eff_pub_dt.isoformat() if eff_pub_dt is not None else ""
        if isin_upper and eff_pub_key:
            comp["chart_asset"] = chart_map.get(f"{isin_upper}@{eff_pub_key}")
            comp["chart_asset_wide"] = chart_map_wide.get(f"{isin_upper}@{eff_pub_key}")
        else:
            comp["chart_asset"] = None
            comp["chart_asset_wide"] = None

    for macro in data.get("part3_macro_news", []):
        valid_figs = [
            f for f in (macro.get("figure_assets") or [])
            if f and (ASSETS_DIR / f).exists()
        ]
        macro["figure_assets"] = valid_figs
        if macro.get("headline"):
            macro["headline"] = bind_number_units(macro["headline"])
        macro["paragraphs"] = [bind_number_units(p) for p in (macro.get("paragraphs") or [])]
        macro["figure_captions"] = [bind_number_units(c) for c in (macro.get("figure_captions") or [])]

    for comp in companies:
        if comp.get("headline"):
            comp["headline"] = bind_number_units(comp["headline"])
        if comp.get("price"):
            comp["price"] = bind_number_units(comp["price"])
        comp["paragraphs"] = [bind_number_units(p) for p in (comp.get("paragraphs") or [])]

    for tbl in data.get("part1_market_tables", []):
        if tbl.get("title"):
            tbl["title"] = bind_number_units(tbl["title"])
        for row in tbl.get("rows") or []:
            if row.get("instrument"):
                row["instrument"] = bind_number_units(row["instrument"])

    terms = [re.escape(t.strip()) for t in (highlight_keyword or "").split() if t.strip()]
    if terms:
        data["highlight_terms"] = terms

    return json.dumps(data, ensure_ascii=False)


def _render_cache_key(template_id: str, src_mtime: float, chart_months: int, payload_json: str) -> str:
    payload_hash = hashlib.sha256(payload_json.encode("utf-8")).hexdigest()[:16]
    return f"{template_id}:{src_mtime}:{chart_months}:{payload_hash}"


def compile_morgeninfo_pdf(
    doc: MorgeninfoDocument,
    template_id: str = DEFAULT_TEMPLATE_ID,
    chart_months: int = DEFAULT_CHART_MONTHS,
) -> bytes:
    """Kompiliert ein MorgeninfoDocument in-memory (mit LRU-Cache) zu einem Typst-PDF."""
    compiler = _get_or_create_compiler(template_id)
    src_mtime = _COMPILER_CACHE[template_id][0]
    payload_json = _prepare_payload_json(doc, chart_months=chart_months)
    cache_key = _render_cache_key(template_id, src_mtime, chart_months, payload_json)

    with _RENDER_CACHE_LOCK:
        cached = _PDF_RENDER_CACHE.get(cache_key)
        if cached is not None:
            _PDF_RENDER_CACHE.move_to_end(cache_key)
            return cached

    result = compiler.compile(
        format="pdf",
        sys_inputs={"morgeninfo_json": payload_json},
    )
    pdf_bytes = b"".join(result) if isinstance(result, list) else result

    with _RENDER_CACHE_LOCK:
        _PDF_RENDER_CACHE[cache_key] = pdf_bytes
        _PDF_RENDER_CACHE.move_to_end(cache_key)
        while len(_PDF_RENDER_CACHE) > _RENDER_CACHE_MAX_SIZE:
            _PDF_RENDER_CACHE.popitem(last=False)
    return pdf_bytes


def compile_morgeninfo_svg(
    doc: MorgeninfoDocument,
    template_id: str = DEFAULT_TEMPLATE_ID,
    chart_months: int = DEFAULT_CHART_MONTHS,
    highlight_keyword: str = "",
) -> list[str]:
    """Kompiliert ein MorgeninfoDocument in-memory (mit LRU-Cache) zu einer Liste von SVG-Seiten."""
    compiler = _get_or_create_compiler(template_id)
    src_mtime = _COMPILER_CACHE[template_id][0]
    payload_json = _prepare_payload_json(
        doc,
        chart_months=chart_months,
        highlight_keyword=highlight_keyword,
    )
    cache_key = _render_cache_key(template_id, src_mtime, chart_months, payload_json)

    with _RENDER_CACHE_LOCK:
        cached = _SVG_RENDER_CACHE.get(cache_key)
        if cached is not None:
            _SVG_RENDER_CACHE.move_to_end(cache_key)
            return cached

    compiled = compiler.compile(
        format="svg",
        sys_inputs={"morgeninfo_json": payload_json},
    )
    pages_bytes = [compiled] if isinstance(compiled, bytes) else list(compiled)
    svg_pages = [page.decode("utf-8") for page in pages_bytes]

    with _RENDER_CACHE_LOCK:
        _SVG_RENDER_CACHE[cache_key] = svg_pages
        _SVG_RENDER_CACHE.move_to_end(cache_key)
        while len(_SVG_RENDER_CACHE) > _RENDER_CACHE_MAX_SIZE:
            _SVG_RENDER_CACHE.popitem(last=False)
    return svg_pages
