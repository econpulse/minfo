"""
Deterministischer PDF-Importer für das LUKB-Morgeninfo (JasperReports/OpenPDF).
Extrahiert Datum/Timestamp, überspringt Teil 1 (Marktdatentabellen) und segmentiert
Teil 2 (Unternehmens-Kommentare inkl. Seitenumbruch-Fortsetzungen) sowie
Teil 3 (Fokus & Makro News-Spalten) ohne Kopf-/Fusszeilen, Seitenzahlen und Disclaimer.
"""

from __future__ import annotations

import datetime
import hashlib
import io
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable
import pymupdf

from config import ASSETS_DIR, LOGOS_DIR
from schemas.morgeninfo import (
    CompanyCommentBlock,
    ImportSourceMetadata,
    MacroNewsBlock,
    MorgeninfoDocument,
)
from services.market_table_importer import extract_part1_market_tables

# Geometrie- & Font-Konstanten für A4 (595 x 842 pt)
_HEADER_LOGO_MAX_Y = 80.0
_FOOTER_MIN_Y = 785.0
_PART2_SPLIT_X = 165.0
_PART3_SPLIT_X = 295.0
_PART3_DISCLAIMER_MIN_Y = 735.0
_SECTION_BANNER_MIN_FONT = 18.0

_PDF_DATE_RE = re.compile(
    r"^D:(\d{4})(\d{2})(\d{2})(\d{2})(\d{2})(\d{2})([+-]\d{2}'?\d{2}'?|Z)?$"
)
_CH_DATE_RE = re.compile(r"\b(\d{2})\.(\d{2})\.(\d{4})\b")
_GERMAN_LONG_DATE_RE = re.compile(r"^\d{1,2}\.\s+[A-Za-zäöüÄÖÜ]+\s+\d{4}$")
_PAGE_NUMBER_RE = re.compile(r"^\d+\s*/\s*\d+$")
_FIGURE_CAPTION_RE = re.compile(r"^Abbildung\s+\d+\s*:", re.IGNORECASE)
_ISIN_CODE_RE = re.compile(r"\b([A-Z]{2}[A-Z0-9]{9}\d)\b")

_LOGO_EXTENSIONS = (".svg", ".png", ".jpg", ".jpeg", ".webp")


def resolve_isin_logo_asset(isin: str, logos_dir: Path | None = None) -> str | None:
    """Sucht ein passendes Logo im Asset-Ordner anhand der ISIN als Dateiname."""
    clean_isin = (isin or "").strip().upper()
    if not clean_isin:
        return None
    target_dir = logos_dir or LOGOS_DIR
    if not target_dir.exists():
        return None
    for ext in _LOGO_EXTENSIONS:
        candidate = target_dir / f"{clean_isin}{ext}"
        if candidate.exists():
            return f"logos/{candidate.name}"
    return None


def _parse_pdf_creation_date(raw: str) -> str:
    """Konvertiert einen PDF-Metadaten-Timestamp (D:YYYYMMDDHHmmSS+HH'mm') in ISO-8601."""
    val = (raw or "").strip()
    if not val:
        return ""
    m = _PDF_DATE_RE.match(val)
    if not m:
        return ""
    year, month, day, hour, minute, second, tz_raw = m.groups()
    base = f"{year}-{month}-{day}T{hour}:{minute}:{second}"
    if not tz_raw:
        return base
    if tz_raw == "Z":
        return f"{base}Z"
    tz_digits = tz_raw.replace("'", "")
    if len(tz_digits) == 5:
        return f"{base}{tz_digits[:3]}:{tz_digits[3:]}"
    return base


def _extract_publication_date(doc: pymupdf.Document, pdf_created_at: str) -> str:
    """Ermittelt das Ausgabedatum (YYYY-MM-DD) aus Seite 1, Fusszeilen oder Metadaten."""
    first_page_text = doc[0].get_text("text") if len(doc) > 0 else ""
    m_title = re.search(r"Morgeninfo\s+vom\s+(\d{2})\.(\d{2})\.(\d{4})", first_page_text)
    if m_title:
        d, mo, y = m_title.groups()
        return f"{y}-{mo}-{d}"

    for page in doc:
        for line in page.get_text("text").splitlines():
            m_ch = _CH_DATE_RE.search(line.strip())
            if m_ch:
                d, mo, y = m_ch.groups()
                return f"{y}-{mo}-{d}"

    if len(pdf_created_at) >= 10:
        return pdf_created_at[:10]
    return datetime.date.today().isoformat()


def _normalize_whitespace(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


_FAZIT_PREFIX_RE = re.compile(r"^Fazit\s*:", re.IGNORECASE)
_TRAILING_AUTHOR_RE = re.compile(
    r"\(([A-ZÄÖÜ][A-Za-zÀ-ÖØ-öø-ÿ.\-']+(?:\s+[A-ZÄÖÜ][A-Za-zÀ-ÖØ-öø-ÿ.\-']+){1,4})\)\s*[.!?]?$"
)


def extract_author_from_paragraphs(paragraphs: list[str]) -> str:
    """
    Extrahiert den Autor aus dem Ende des Fazit-Absatzes (oder des letzten Absatzes),
    sofern dieser in Klammern steht, z. B. '(Daniel Bosshard)'.
    """
    if not paragraphs:
        return ""
    # Bevorzugt im Fazit-Absatz suchen (von hinten nach vorne)
    candidates = [p for p in reversed(paragraphs) if _FAZIT_PREFIX_RE.match(p.strip())]
    if not candidates:
        candidates = [paragraphs[-1]]
    for text in candidates:
        m = _TRAILING_AUTHOR_RE.search(text.strip())
        if m:
            return m.group(1).strip()
    return ""


def _append_or_merge_paragraph(
    paragraphs: list[str],
    para_text: str,
    is_cross_break: bool,
) -> None:
    """
    Hängt einen Absatz an oder führt ihn bei einem Seiten-/Spaltenumbruch mit dem
    vorangehenden Absatz zusammen (insbesondere wenn ein 'Fazit:' über den Umbruch läuft).
    """
    if not para_text:
        return
    if is_cross_break and paragraphs:
        prev = paragraphs[-1]
        prev_is_fazit = bool(_FAZIT_PREFIX_RE.match(prev))
        next_is_fazit = bool(_FAZIT_PREFIX_RE.match(para_text))
        incomplete_sentence = not re.search(r'[.!?»"\)]$', prev)
        if (prev_is_fazit and not next_is_fazit) or incomplete_sentence:
            paragraphs[-1] = f"{prev} {para_text}"
            return
    paragraphs.append(para_text)


def _join_block_lines(lines: list[dict[str, Any]]) -> str:
    """Fügt Zeilen eines PDF-Textblocks sauber zu einem bereinigten Absatz zusammen."""
    parts: list[str] = []
    for line in lines:
        raw_line = "".join(s.get("text", "") for s in line.get("spans", []))
        clean_line = _normalize_whitespace(raw_line)
        if clean_line:
            parts.append(clean_line)
    return " ".join(parts)


def _block_max_font_size(block: dict[str, Any]) -> float:
    sizes = [
        float(s.get("size", 0.0))
        for line in block.get("lines", [])
        for s in line.get("spans", [])
    ]
    return max(sizes) if sizes else 0.0


def _line_is_bold(line: dict[str, Any]) -> bool:
    spans = [s for s in line.get("spans", []) if s.get("text", "").strip()]
    if not spans:
        return False
    return all("bold" in str(s.get("font", "")).lower() for s in spans)


def _line_text(line: dict[str, Any]) -> str:
    return _normalize_whitespace("".join(s.get("text", "") for s in line.get("spans", [])))


def _is_footer_or_noise_block(block: dict[str, Any], in_part3: bool) -> bool:
    """Filtert Logos, Seitenzahlen, Fusszeilen, Sektionsbanner und Teil-3-Disclaimer heraus."""
    if block.get("type") != 0:
        return True

    _, y0, _, _ = block["bbox"]
    if y0 < _HEADER_LOGO_MAX_Y:
        return True

    max_size = _block_max_font_size(block)
    if max_size >= _SECTION_BANNER_MIN_FONT:
        return True

    full_text = _join_block_lines(block.get("lines", []))
    if not full_text:
        return True

    if y0 >= _FOOTER_MIN_Y or max_size <= 7.5:
        if (
            "Luzerner Kantonalbank" in full_text
            or _PAGE_NUMBER_RE.match(full_text)
            or _CH_DATE_RE.search(full_text)
        ):
            return True

    if in_part3:
        if y0 >= _PART3_DISCLAIMER_MIN_Y and (
            "Beratungscenter:" in full_text
            or "Die in diesem Dokument verwendeten Informationen" in full_text
            or max_size <= 8.2
        ):
            return True
        if y0 < 188.0 and _GERMAN_LONG_DATE_RE.match(full_text):
            return True

    return False


def _detect_page_sections(doc: pymupdf.Document) -> list[int]:
    """Ordnet jeder Seite (0-basiert) ihren Abschnitt zu: 1, 2 oder 3."""
    sections: list[int] = []
    current_section = 1
    for idx, page in enumerate(doc):
        if idx == 0:
            sections.append(1)
            continue

        page_text = page.get_text("text")
        if "Aktuelle News zu Anlageinstrumenten" in page_text:
            current_section = 2
        elif "Aktuelle Informationen zu Fokus und Makro" in page_text:
            current_section = 3
        elif current_section == 1:
            current_section = 2
        sections.append(current_section)
    return sections


def _parse_company_left_anchors(left_blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """
    Gruppiert die kleinen Metadaten-Blöcke der linken Spalte (x0 < 165) in Teil 2
    anhand vertikaler Nähe zu je einem Unternehmens-Anker.
    """
    if not left_blocks:
        return []

    sorted_blocks = sorted(left_blocks, key=lambda b: (b["bbox"][1], b["bbox"][0]))
    clusters: list[list[dict[str, Any]]] = []
    for blk in sorted_blocks:
        if not clusters:
            clusters.append([blk])
            continue
        prev_bottom = max(item["bbox"][3] for item in clusters[-1])
        blk_lines = [_line_text(l) for l in blk.get("lines", []) if _line_text(l)]
        starts_new_rating = bool(blk_lines and blk_lines[0].startswith("LUKB Anlagequalität"))
        if starts_new_rating or (blk["bbox"][1] - prev_bottom > 40.0):
            clusters.append([blk])
        else:
            clusters[-1].append(blk)

    anchors: list[dict[str, Any]] = []
    for cluster in clusters:
        y_top = min(item["bbox"][1] for item in cluster)
        y_bottom = max(item["bbox"][3] for item in cluster)
        rating = ""
        price = ""
        isin = ""
        company_lines: list[str] = []

        for item in cluster:
            lines = [_line_text(l) for l in item.get("lines", []) if _line_text(l)]
            if not lines:
                continue
            joined = " ".join(lines)
            if lines[0].startswith("LUKB Anlagequalität"):
                rating = " ".join(lines[1:]).strip() or joined.split(":", 1)[-1].strip()
            elif lines[0] == "Kurs":
                price = " ".join(lines[1:]).strip()
            elif lines[0] == "ISIN":
                isin = " ".join(lines[1:]).strip()
            else:
                if not isin and len(lines) == 1:
                    m_isin = _ISIN_CODE_RE.fullmatch(lines[0].strip())
                    if m_isin:
                        isin = m_isin.group(1)
                        continue
                company_lines.extend(lines)

        anchors.append(
            {
                "y_top": y_top,
                "y_bottom": y_bottom,
                "company_name": " ".join(company_lines).strip(),
                "isin": isin,
                "rating": rating,
                "price": price,
            }
        )
    return anchors


def _extract_image_bytes_and_ext(doc: pymupdf.Document, xref: int) -> tuple[bytes, str] | None:
    """Extrahiert Bildbytes und Dateiendung aus einem PDF-XRef (inkl. Alpha-Maske)."""
    if xref <= 0:
        return None
    img = doc.extract_image(xref)
    if not img or not img.get("image"):
        return None
    smask = int(img.get("smask") or 0)
    if smask > 0:
        base_pix = pymupdf.Pixmap(doc, xref)
        mask_pix = pymupdf.Pixmap(doc, smask)
        rgba_pix = pymupdf.Pixmap(base_pix, mask_pix)
        return rgba_pix.tobytes("png"), "png"
    ext = str(img.get("ext") or "png").lower()
    if ext == "jpeg":
        ext = "jpg"
    return bytes(img["image"]), ext


def _save_extracted_logo(
    doc: pymupdf.Document,
    xref: int,
    isin: str,
    logos_dir: Path,
) -> str | None:
    """
    Speichert ein extrahiertes Logo unter `assets/logos/`.
    - Besteht ein manuelles `.svg`-Logo für die ISIN, wird dieses beibehalten.
    - Das erste Logo einer ISIN wird als `<ISIN>.<ext>` gespeichert.
    - Ändert sich das Logo in einer späteren Ausgabe (anderer SHA-1-Hash), wird es als
      `<ISIN>_<sha1[:8]>.<ext>` versioniert gespeichert, sodass historische Artikel ihr Logo behalten.
    """
    clean_isin = (isin or "").strip().upper()
    if not clean_isin:
        return None

    svg_candidate = logos_dir / f"{clean_isin}.svg"
    if svg_candidate.exists():
        return f"logos/{svg_candidate.name}"

    extracted = _extract_image_bytes_and_ext(doc, xref)
    if not extracted:
        return resolve_isin_logo_asset(clean_isin, logos_dir=logos_dir)
    raw_bytes, ext = extracted
    new_hash = hashlib.sha1(raw_bytes).hexdigest()[:8]

    logos_dir.mkdir(parents=True, exist_ok=True)
    existing_for_isin = [
        p
        for p in sorted(logos_dir.iterdir())
        if p.is_file()
        and p.suffix.lower() in _LOGO_EXTENSIONS
        and (p.stem.upper() == clean_isin or p.stem.upper().startswith(f"{clean_isin}_"))
    ]

    for existing_path in existing_for_isin:
        try:
            if hashlib.sha1(existing_path.read_bytes()).hexdigest()[:8] == new_hash:
                return f"logos/{existing_path.name}"
        except OSError:
            continue

    if not any(p.stem.upper() == clean_isin for p in existing_for_isin):
        target_path = logos_dir / f"{clean_isin}.{ext}"
    else:
        target_path = logos_dir / f"{clean_isin}_{new_hash}.{ext}"

    target_path.write_bytes(raw_bytes)
    return f"logos/{target_path.name}"


def _find_logo_xrefs_for_page(page: pymupdf.Page) -> list[dict[str, Any]]:
    """Findet alle Unternehmens-Logos in der linken Spalte unterhalb des Seitenkopfs."""
    logos: list[dict[str, Any]] = []
    for info in page.get_image_info(xrefs=True):
        xref = int(info.get("xref") or 0)
        bbox = info.get("bbox")
        if xref <= 0 or not bbox:
            continue
        x0, y0, _, y1 = bbox
        if x0 < _PART2_SPLIT_X and y0 >= _HEADER_LOGO_MAX_Y:
            logos.append({"xref": xref, "y0": float(y0), "y1": float(y1)})
    return logos


def _extract_part2_companies(
    doc: pymupdf.Document,
    page_sections: list[int],
    logos_dir: Path | None = None,
    extract_logos: bool = True,
) -> list[CompanyCommentBlock]:
    """Extrahiert alle Unternehmens-Blöcke aus Teil 2 inkl. Seitenumbruch-Fortsetzungen."""
    companies: list[dict[str, Any]] = []
    target_logos_dir = logos_dir or LOGOS_DIR

    for page_idx, section in enumerate(page_sections):
        if section != 2:
            continue
        page_num = page_idx + 1
        page = doc[page_idx]
        blocks = [
            b
            for b in page.get_text("dict").get("blocks", [])
            if not _is_footer_or_noise_block(b, in_part3=False)
        ]

        left_blocks = [b for b in blocks if b["bbox"][0] < _PART2_SPLIT_X]
        right_blocks = sorted(
            [b for b in blocks if b["bbox"][0] >= _PART2_SPLIT_X],
            key=lambda b: b["bbox"][1],
        )

        anchors = _parse_company_left_anchors(left_blocks)
        page_logos = _find_logo_xrefs_for_page(page) if extract_logos else []
        for anchor in anchors:
            matching_logo = next(
                (
                    lg
                    for lg in page_logos
                    if -10.0 <= (anchor["y_top"] - lg["y1"]) <= 45.0
                ),
                None,
            )
            anchor["logo_xref"] = matching_logo["xref"] if matching_logo else 0

        used_anchor_indices: set[int] = set()
        prev_company_idx = len(companies) - 1
        first_headline_y: float | None = None
        page_company_y0s: list[tuple[int, float]] = []

        for rblk in right_blocks:
            lines = rblk.get("lines", [])
            if not lines:
                continue
            first_line = lines[0]
            first_is_bold_headline = _line_is_bold(first_line) and (
                max((s.get("size", 0.0) for s in first_line.get("spans", [])), default=0.0) >= 9.8
            )

            if first_is_bold_headline:
                if first_headline_y is None:
                    first_headline_y = float(rblk["bbox"][1])
                headline = _line_text(first_line)
                body_text = _join_block_lines(lines[1:])

                # Passenden linken Unternehmens-Anker suchen
                r_y0 = rblk["bbox"][1]
                best_idx = None
                best_dist = float("inf")
                for a_idx, anchor in enumerate(anchors):
                    if a_idx in used_anchor_indices:
                        continue
                    dist = abs(anchor["y_top"] - r_y0)
                    if dist < best_dist and dist <= 120.0:
                        best_dist = dist
                        best_idx = a_idx

                anchor_data: dict[str, Any] = {}
                if best_idx is not None:
                    used_anchor_indices.add(best_idx)
                    anchor_data = anchors[best_idx]

                companies.append(
                    {
                        "company_name": anchor_data.get("company_name", ""),
                        "isin": anchor_data.get("isin", ""),
                        "rating": anchor_data.get("rating", ""),
                        "price": anchor_data.get("price", ""),
                        "logo_xref": int(anchor_data.get("logo_xref") or 0),
                        "headline": headline,
                        "paragraphs": [body_text] if body_text else [],
                        "source_pages": [page_num],
                    }
                )
                page_company_y0s.append((len(companies) - 1, float(r_y0)))
            else:
                para_text = _join_block_lines(lines)
                if not para_text:
                    continue
                # Fortsetzungsabsatz (z. B. nach Seitenumbruch) an letztes Unternehmen anhängen
                if companies:
                    is_cross_page = page_num not in companies[-1]["source_pages"]
                    _append_or_merge_paragraph(
                        companies[-1]["paragraphs"],
                        para_text,
                        is_cross_break=is_cross_page,
                    )
                    if is_cross_page:
                        companies[-1]["source_pages"].append(page_num)
                else:
                        companies.append(
                        {
                            "company_name": "",
                            "isin": "",
                            "rating": "",
                            "price": "",
                            "headline": "",
                            "paragraphs": [para_text],
                            "source_pages": [page_num],
                        }
                    )

        # Verwaiste linke Anker (z. B. ISIN/Kurs auf Folgeseite oberhalb der ersten neuen
        # Überschrift ODER auf derselben Seite weiter unten auf Höhe des Fazits) nachziehen.
        for a_idx, anchor in enumerate(anchors):
            if a_idx in used_anchor_indices:
                continue

            target_idx: int | None = None
            if first_headline_y is None or anchor["y_top"] < first_headline_y:
                if prev_company_idx >= 0:
                    target_idx = prev_company_idx
            else:
                for comp_idx, comp_y0 in reversed(page_company_y0s):
                    if comp_y0 <= anchor["y_top"] + 15.0:
                        target_idx = comp_idx
                        break

            if target_idx is None:
                continue

            used_anchor_indices.add(a_idx)
            target_comp = companies[target_idx]
            for field in ("company_name", "isin", "rating", "price"):
                if not target_comp.get(field) and anchor.get(field):
                    target_comp[field] = anchor[field]
            if not target_comp.get("logo_xref") and anchor.get("logo_xref"):
                target_comp["logo_xref"] = int(anchor["logo_xref"])
            if page_num not in target_comp["source_pages"]:
                target_comp["source_pages"].append(page_num)

    result: list[CompanyCommentBlock] = []
    for idx, comp in enumerate(companies, start=1):
        paragraphs = [p for p in comp["paragraphs"] if p]
        full_text = "\n\n".join(
            ([comp["headline"]] if comp["headline"] else []) + paragraphs
        )
        logo_asset = (
            _save_extracted_logo(doc, int(comp.get("logo_xref") or 0), comp["isin"], target_logos_dir)
            if extract_logos and comp.get("logo_xref")
            else resolve_isin_logo_asset(comp["isin"], logos_dir=target_logos_dir)
        )
        if not logo_asset:
            logo_asset = resolve_isin_logo_asset(comp["isin"], logos_dir=target_logos_dir)

        result.append(
            CompanyCommentBlock(
                id=f"comp_{idx:02d}",
                order=idx,
                company_name=comp["company_name"],
                isin=comp["isin"],
                rating=comp["rating"],
                price=comp["price"],
                headline=comp["headline"],
                author=extract_author_from_paragraphs(paragraphs),
                paragraphs=paragraphs,
                full_text=full_text,
                logo_asset=logo_asset,
                source_pages=comp["source_pages"],
            )
        )
    return result


def _save_extracted_macro_figure(
    doc: pymupdf.Document,
    xref: int,
    doc_hash_prefix: str,
    page_num: int,
    target_dir: Path,
) -> str | None:
    """Extrahiert einen Chart/eine Abbildung aus Teil 3 in `assets/macro_charts/`."""
    if xref <= 0:
        return None
    try:
        info = doc.extract_image(xref)
    except Exception:
        return None
    if not info or not info.get("image"):
        return None
    ext = str(info.get("ext") or "png").lower()
    if ext == "jpeg":
        ext = "jpg"
    target_dir.mkdir(parents=True, exist_ok=True)
    prefix = doc_hash_prefix or "macro"
    filename = f"{prefix}_p{page_num}_x{xref}.{ext}"
    out_path = target_dir / filename
    if not out_path.exists():
        out_path.write_bytes(info["image"])
    return f"macro_charts/{filename}"


def _extract_part3_macro_news(
    doc: pymupdf.Document,
    page_sections: list[int],
    doc_hash_prefix: str = "",
    macro_charts_dir: Path | None = None,
    extract_figures: bool = True,
) -> list[MacroNewsBlock]:
    """Extrahiert die News-Spalten inkl. eingebetteter Charts aus Teil 3 (Fokus und Makro)."""
    news_items: list[dict[str, Any]] = []
    target_charts_dir = macro_charts_dir or (ASSETS_DIR / "macro_charts")

    for page_idx, section in enumerate(page_sections):
        if section != 3:
            continue
        page_num = page_idx + 1
        page = doc[page_idx]
        text_blocks = [
            b
            for b in page.get_text("dict").get("blocks", [])
            if not _is_footer_or_noise_block(b, in_part3=True)
        ]

        image_blocks: list[dict[str, Any]] = []
        if extract_figures:
            for img in page.get_image_info(xrefs=True):
                xref = int(img.get("xref") or 0)
                bbox = img.get("bbox") or (0.0, 0.0, 0.0, 0.0)
                w = float(img.get("width") or 0)
                h = float(img.get("height") or 0)
                if xref <= 0 or w < 40 or h < 30:
                    continue
                if bbox[1] < _HEADER_LOGO_MAX_Y or bbox[1] >= _PART3_DISCLAIMER_MIN_Y:
                    continue
                image_blocks.append({"_kind": "image", "bbox": bbox, "xref": xref})

        all_blocks = text_blocks + image_blocks
        columns: dict[str, list[dict[str, Any]]] = {
            "left": sorted(
                [b for b in all_blocks if b["bbox"][0] < _PART3_SPLIT_X],
                key=lambda b: b["bbox"][1],
            ),
            "right": sorted(
                [b for b in all_blocks if b["bbox"][0] >= _PART3_SPLIT_X],
                key=lambda b: b["bbox"][1],
            ),
        }

        for col_name in ("left", "right"):
            current_item: dict[str, Any] | None = None
            for blk in columns[col_name]:
                if blk.get("_kind") == "image":
                    if current_item is not None:
                        asset_rel = _save_extracted_macro_figure(
                            doc,
                            int(blk["xref"]),
                            doc_hash_prefix,
                            page_num,
                            target_charts_dir,
                        )
                        if asset_rel and asset_rel not in current_item["figure_assets"]:
                            current_item["figure_assets"].append(asset_rel)
                    continue

                lines = blk.get("lines", [])
                if not lines:
                    continue
                first_text = _line_text(lines[0])
                max_size = _block_max_font_size(blk)

                # Abbildungslegenden getrennt erfassen, nicht in Fliesstext mischen
                if _FIGURE_CAPTION_RE.match(first_text) and max_size <= 8.5:
                    if current_item is not None:
                        current_item["figure_captions"].append(_join_block_lines(lines))
                    continue

                if _line_is_bold(lines[0]) and max_size >= 9.0:
                    headline = first_text
                    rest = _join_block_lines(lines[1:])
                    current_item = {
                        "column": col_name,
                        "headline": headline,
                        "paragraphs": [rest] if rest else [],
                        "figure_captions": [],
                        "figure_assets": [],
                        "source_pages": [page_num],
                    }
                    news_items.append(current_item)
                else:
                    body = _join_block_lines(lines)
                    if not body:
                        continue
                    if current_item is None:
                        if news_items:
                            current_item = news_items[-1]
                            _append_or_merge_paragraph(
                                current_item["paragraphs"],
                                body,
                                is_cross_break=True,
                            )
                            if page_num not in current_item["source_pages"]:
                                current_item["source_pages"].append(page_num)
                        else:
                            current_item = {
                                "column": col_name,
                                "headline": "",
                                "paragraphs": [body],
                                "figure_captions": [],
                                "figure_assets": [],
                                "source_pages": [page_num],
                            }
                            news_items.append(current_item)
                    else:
                        _append_or_merge_paragraph(
                            current_item["paragraphs"],
                            body,
                            is_cross_break=False,
                        )

    result: list[MacroNewsBlock] = []
    for idx, item in enumerate(news_items, start=1):
        paragraphs = [p for p in item["paragraphs"] if p]
        full_text = "\n\n".join(
            ([item["headline"]] if item["headline"] else []) + paragraphs
        )
        result.append(
            MacroNewsBlock(
                id=f"macro_{idx:02d}",
                order=idx,
                column=item["column"],
                headline=item["headline"],
                author=extract_author_from_paragraphs(paragraphs),
                paragraphs=paragraphs,
                full_text=full_text,
                figure_captions=item["figure_captions"],
                figure_assets=item["figure_assets"],
                source_pages=item["source_pages"],
            )
        )
    return result


def parse_morgeninfo_pdf_bytes(
    pdf_bytes: bytes,
    filename: str = "LUKB-Morgeninfo.pdf",
    logos_dir: Path | None = None,
    extract_logos: bool = True,
) -> MorgeninfoDocument:
    """Parst ein LUKB-Morgeninfo-PDF aus Bytes und gibt ein validiertes MorgeninfoDocument zurück."""
    if not pdf_bytes:
        raise ValueError("Die hochgeladene PDF-Datei ist leer.")

    sha256 = hashlib.sha256(pdf_bytes).hexdigest()
    doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    try:
        if len(doc) == 0:
            raise ValueError("Das PDF enthält keine Seiten.")

        pdf_created_at = _parse_pdf_creation_date(doc.metadata.get("creationDate", ""))
        publication_date = _extract_publication_date(doc, pdf_created_at)
        imported_at = datetime.datetime.now().astimezone().isoformat(timespec="seconds")

        page_sections = _detect_page_sections(doc)
        market_tables = extract_part1_market_tables(doc)
        companies = _extract_part2_companies(
            doc,
            page_sections,
            logos_dir=logos_dir,
            extract_logos=extract_logos,
        )
        macro_news = _extract_part3_macro_news(
            doc,
            page_sections,
            doc_hash_prefix=sha256[:8],
            extract_figures=extract_logos,
        )

        doc_id = f"{publication_date}_{sha256[:8]}"
        return MorgeninfoDocument(
            schema_version="1.0",
            id=doc_id,
            source=ImportSourceMetadata(
                filename=filename,
                sha256=sha256,
                page_count=len(doc),
                publication_date=publication_date,
                pdf_created_at=pdf_created_at,
                imported_at=imported_at,
            ),
            part1_market_tables=market_tables,
            part2_companies=companies,
            part3_macro_news=macro_news,
        )
    finally:
        doc.close()


@dataclass
class BulkImportResult:
    """Ergebnis eines Einzel- oder Bulk-Imports (mehrere PDFs / ZIP-Archive)."""

    documents: list[MorgeninfoDocument] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    new_logos_count: int = 0


def _snapshot_logo_isins(logos_dir: Path) -> set[str]:
    if not logos_dir.exists():
        return set()
    return {
        p.stem.upper()
        for p in logos_dir.iterdir()
        if p.is_file() and p.suffix.lower() in _LOGO_EXTENSIONS
    }


def import_pdf_or_zip_batch(
    files: list[tuple[str, bytes]],
    logos_dir: Path | None = None,
    extract_logos: bool = True,
    on_progress: Callable[[int, int, str], None] | None = None,
) -> BulkImportResult:
    """
    Verarbeitet eine Liste hochgeladener Dateien (.pdf oder .zip mit PDFs).
    Pro ISIN wird höchstens ein Logo in `logos_dir` hinterlegt.
    """
    target_logos_dir = logos_dir or LOGOS_DIR
    before_isins = _snapshot_logo_isins(target_logos_dir) if extract_logos else set()
    result = BulkImportResult()

    # Zuerst alle PDF-Einträge (inkl. aus ZIPs) sammeln, damit Gesamtanzahl für den Fortschritt bekannt ist
    pdf_entries: list[tuple[str, bytes]] = []
    for orig_name, raw_bytes in files:
        suffix = Path(orig_name).suffix.lower()
        if suffix == ".pdf":
            pdf_entries.append((Path(orig_name).name, raw_bytes))
        elif suffix == ".zip":
            try:
                with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
                    pdf_members = [
                        info
                        for info in zf.infolist()
                        if not info.is_dir()
                        and not info.filename.startswith("__MACOSX/")
                        and info.filename.lower().endswith(".pdf")
                    ]
                    if not pdf_members:
                        result.errors.append(f"{orig_name}: Keine PDF-Dateien im ZIP-Archiv gefunden.")
                        continue
                    for member in pdf_members:
                        pdf_entries.append((Path(member.filename).name, zf.read(member.filename)))
            except zipfile.BadZipFile:
                result.errors.append(f"{orig_name}: Ungültiges oder beschädigtes ZIP-Archiv.")
        else:
            result.errors.append(f"{orig_name}: Nicht unterstütztes Format (erlaubt: .pdf, .zip).")

    total = len(pdf_entries)
    for idx, (name, data) in enumerate(pdf_entries, start=1):
        if on_progress is not None:
            try:
                on_progress(idx - 1, total, name)
            except Exception:
                pass
        try:
            doc = parse_morgeninfo_pdf_bytes(
                data,
                filename=name,
                logos_dir=target_logos_dir,
                extract_logos=extract_logos,
            )
            result.documents.append(doc)
        except Exception as exc:
            result.errors.append(f"{name}: {exc}")
        if on_progress is not None:
            try:
                on_progress(idx, total, name)
            except Exception:
                pass

    if extract_logos:
        after_isins = _snapshot_logo_isins(target_logos_dir)
        result.new_logos_count = len(after_isins - before_isins)

    result.documents.sort(
        key=lambda d: (d.source.publication_date, d.source.imported_at, d.id),
        reverse=True,
    )
    return result
