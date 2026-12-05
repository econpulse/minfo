"""
Server-Handler für PDF-Upload, Import-Verarbeitung, JSON-Auswahl & Dashboard-Rendering.
"""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import date, timedelta
from pathlib import Path
from shiny import Inputs, Outputs, Session, reactive, render, ui

from database.repository import parse_flexible_date
from schemas.morgeninfo import MorgeninfoDocument
from server.state import SessionState
from services.composer import (
    compose_document_by_author,
    compose_document_by_company,
    compose_document_by_keyword,
    list_available_authors,
    list_available_companies,
)
from services.pdf_importer import import_pdf_or_zip_batch
from services.renderer import (
    DEFAULT_CHART_MONTHS,
    DEFAULT_TEMPLATE_ID,
    compile_morgeninfo_pdf,
    compile_morgeninfo_svg,
    invalidate_assets_cache,
)
from services.storage import list_imports, load_import, save_import

logger = logging.getLogger("lukb_morgeninfo.import_handlers")
_PREVIEW_MAX_COMPOSED_BLOCKS = 15


def register_import_handlers(input: Inputs, output: Outputs, session: Session, state: SessionState) -> None:
    """Registriert Upload-, Auswahl-, Download- und Render-Handler."""

    # Beim Session-Start automatisch den neuesten gespeicherten Import laden (falls vorhanden)
    @reactive.effect
    def _load_latest_on_startup() -> None:
        if state.current_doc.get() is not None:
            return
        items = list_imports()
        if items:
            try:
                state.current_doc.set(load_import(items[0]["id"]))
            except Exception as exc:
                logger.warning("Konnte letzten Import nicht laden: %s", exc)

    @reactive.effect
    @reactive.event(input.pdf_upload)
    async def _on_pdf_uploaded() -> None:
        file_infos = input.pdf_upload()
        if not file_infos or not isinstance(file_infos, list):
            return

        batch_files: list[tuple[str, bytes]] = []
        pre_errors: list[str] = []
        for info in file_infos:
            orig_name = str(info.get("name") or "LUKB-Morgeninfo.pdf")
            datapath = str(info.get("datapath") or "")
            ext = Path(orig_name).suffix.lower()
            if ext not in (".pdf", ".zip"):
                pre_errors.append(f"{orig_name}: Nicht unterstütztes Format (nur .pdf oder .zip).")
                continue
            if not datapath or not Path(datapath).exists():
                pre_errors.append(f"{orig_name}: Temporäre Upload-Datei nicht gefunden.")
                continue
            raw_bytes = await asyncio.to_thread(Path(datapath).read_bytes)
            batch_files.append((orig_name, raw_bytes))

        if not batch_files:
            ui.notification_show(
                " ".join(pre_errors) if pre_errors else "Keine gültigen PDF- oder ZIP-Dateien gefunden.",
                type="warning",
                duration=6,
            )
            return

        try:
            loop = asyncio.get_running_loop()
            with ui.Progress(min=0, max=1) as progress:
                progress.set(0.0, message="PDFs werden vorbereitet…")

                def _on_progress(done: int, total: int, current_name: str) -> None:
                    frac = (done / total) * 0.85 if total > 0 else 0.0
                    loop.call_soon_threadsafe(
                        progress.set,
                        frac,
                        "PDFs werden analysiert…",
                        f"{done} / {total}: {current_name}",
                    )

                batch_res = await asyncio.to_thread(
                    import_pdf_or_zip_batch,
                    batch_files,
                    on_progress=_on_progress,
                )
                doc_count = len(batch_res.documents)
                for idx, doc in enumerate(batch_res.documents, start=1):
                    progress.set(
                        0.85 + (idx / max(doc_count, 1)) * 0.15,
                        message="Speichere & indexiere Ausgaben…",
                        detail=f"{idx} / {doc_count}: {doc.source.filename}",
                    )
                    await asyncio.to_thread(save_import, doc)

            all_errors = pre_errors + batch_res.errors
            if batch_res.documents:
                invalidate_assets_cache()
                state.current_doc.set(batch_res.documents[0])
                state.imports_version.set(state.imports_version.get() + 1)

                if len(batch_res.documents) == 1 and not all_errors:
                    d0 = batch_res.documents[0]
                    msg = (
                        f"Import erfolgreich ({d0.source.publication_date}): "
                        f"{len(d0.part2_companies)} Unternehmen, {len(d0.part3_macro_news)} Makro-Spalten."
                    )
                else:
                    msg = (
                        f"Bulk-Import abgeschlossen: {len(batch_res.documents)} Ausgaben importiert"
                        + (f", {batch_res.new_logos_count} neue Logos" if batch_res.new_logos_count else "")
                        + (f" ({len(all_errors)} Fehler)" if all_errors else ".")
                    )
                ui.notification_show(msg, type="warning" if all_errors else "message", duration=6)
            else:
                ui.notification_show(
                    f"Import fehlgeschlagen: {'; '.join(all_errors)}",
                    type="error",
                    duration=8,
                )
        except Exception as exc:
            logger.exception("PDF/ZIP-Import fehlgeschlagen")
            ui.notification_show(f"Fehler beim Import: {exc}", type="error", duration=7)

    def _active_filter_mode() -> str:
        try:
            val = input.filter_mode()
            return str(val) if val in ("date", "author", "company", "keyword") else "date"
        except Exception:
            return "date"

    def _active_filter_days() -> int:
        try:
            val = input.filter_days()
            return int(val) if val in ("30", "90", "180") else 30
        except Exception:
            return 30

    def _active_filter_sort() -> str:
        try:
            val = input.filter_sort()
            return (
                str(val)
                if val in ("alpha_asc", "alpha_desc", "count_desc", "count_asc")
                else "alpha_asc"
            )
        except Exception:
            return "alpha_asc"

    def _active_filter_date() -> str:
        try:
            val = input.filter_date_value()
            return str(val) if val else "__all__"
        except Exception:
            return "__all__"

    def _active_filter_search() -> str:
        try:
            val = input.filter_search()
            return str(val or "").strip()
        except Exception:
            return ""

    @output
    @render.ui
    def filter_datalist_ui() -> ui.Tag:
        _ = state.imports_version.get()
        mode = _active_filter_mode()
        days = _active_filter_days()
        options: list[ui.Tag] = []
        if mode == "author":
            for a in list_available_authors(days=days):
                options.append(ui.tags.option(value=a["author"]))
        elif mode == "company":
            for c in list_available_companies(days=days, sort_by=_active_filter_sort()):
                options.append(
                    ui.tags.option(
                        value=c["company_name"],
                        label=c["isin"] or c["company_name"],
                    )
                )
        elif mode == "keyword":
            for kw in ("SNB", "Fed", "EZB", "Zins", "Inflation", "KI", "Aktienrückkauf", "Dividende"):
                options.append(ui.tags.option(value=kw))
        return ui.tags.datalist(*options, id="mi-filter-datalist")

    @output
    @render.ui
    def filter_secondary_control() -> ui.Tag:
        _ = state.imports_version.get()
        mode = _active_filter_mode()
        if mode == "date":
            dates = []
            seen: set[str] = set()
            for item in list_imports():
                d = str(item.get("publication_date") or "").strip()
                if d and d not in seen:
                    seen.add(d)
                    dates.append(d)
            choices = {"__all__": "Alle Daten"}
            for d in dates:
                choices[d] = d
            return ui.input_select(
                "filter_date_value",
                "Verfügbare Daten",
                choices=choices,
                selected="__all__",
                width="100%",
            )
        return ui.input_select(
            "filter_days",
            "Zeitraum",
            choices={
                "30": "Letzte 30 Tage",
                "90": "Letzte 90 Tage",
                "180": "Letzte 180 Tage",
            },
            selected="30",
            width="100%",
        )

    def _apply_filter_selection(mode: str, value: str, days: int) -> None:
        if mode == "date":
            if value:
                state.active_filter_value.set(value)
                state.current_doc.set(load_import(value))
        elif mode == "author":
            if value:
                state.active_filter_value.set(value)
                doc = compose_document_by_author(value, days=days)
                if doc is not None:
                    state.current_doc.set(doc)
        elif mode == "company":
            if value:
                state.active_filter_value.set(value)
                doc = compose_document_by_company(value, days=days)
                if doc is not None:
                    state.current_doc.set(doc)
        elif mode == "keyword":
            if value:
                state.active_filter_value.set(value)
                state.current_doc.set(compose_document_by_keyword(value, days=days))

    @reactive.effect
    @reactive.event(input.selected_import_id)
    def _on_select_import() -> None:
        payload = input.selected_import_id()
        if isinstance(payload, dict):
            val = str(payload.get("id") or "")
            mode = str(payload.get("mode") or _active_filter_mode())
        else:
            val = str(payload or "")
            mode = _active_filter_mode()
        if not val:
            return
        try:
            _apply_filter_selection(mode, val, _active_filter_days())
        except Exception as exc:
            ui.notification_show(f"Auswahl konnte nicht geladen werden: {exc}", type="error", duration=5)

    @reactive.effect
    @reactive.event(input.filter_mode, input.filter_days, input.filter_date_value, input.filter_sort)
    def _on_filter_changed() -> None:
        _ = state.imports_version.get()
        mode = _active_filter_mode()
        days = _active_filter_days()
        sort_by = _active_filter_sort()
        selected_date = _active_filter_date()
        current_val = state.active_filter_value.get()

        if mode == "date":
            all_items = list_imports()
            if selected_date and selected_date != "__all__":
                items = [it for it in all_items if (it.get("publication_date") or "") == selected_date]
            else:
                items = all_items
            if not items:
                return
            valid_ids = {it["id"] for it in items}
            target_id = current_val if current_val in valid_ids else items[0]["id"]
            try:
                _apply_filter_selection("date", target_id, days)
            except Exception:
                pass
        elif mode == "author":
            authors = list_available_authors(days=days, sort_by=sort_by)
            if not authors:
                state.current_doc.set(None)
                return
            valid_authors = {a["author"].lower(): a["author"] for a in authors}
            target = valid_authors.get(current_val.lower(), authors[0]["author"])
            _apply_filter_selection("author", target, days)
        elif mode == "company":
            companies = list_available_companies(days=days, sort_by=sort_by)
            if not companies:
                state.current_doc.set(None)
                return
            valid_keys = {c["key"].lower(): c["key"] for c in companies}
            target = valid_keys.get(current_val.lower(), companies[0]["key"])
            _apply_filter_selection("company", target, days)
        elif mode == "keyword":
            q = _active_filter_search()
            if q:
                _apply_filter_selection("keyword", q, days)

    @reactive.effect
    @reactive.event(input.filter_search)
    def _on_filter_search_match() -> None:
        q = _active_filter_search()
        mode = _active_filter_mode()
        days = _active_filter_days()
        if mode == "keyword":
            if q:
                _apply_filter_selection("keyword", q, days)
            return
        q_low = q.lower()
        if not q_low:
            return
        if mode == "author":
            for a in list_available_authors(days=days):
                if a["author"].lower() == q_low:
                    _apply_filter_selection("author", a["author"], days)
                    return
        elif mode == "company":
            for c in list_available_companies(days=days):
                if c["company_name"].lower() == q_low or (c["isin"] and c["isin"].lower() == q_low):
                    _apply_filter_selection("company", c["key"], days)
                    return

    @output
    @render.ui
    def saved_imports_list() -> ui.Tag:
        _ = state.imports_version.get()
        mode = _active_filter_mode()
        days = _active_filter_days()
        sort_by = _active_filter_sort()
        search_q = _active_filter_search().lower()
        current = state.current_doc.get()
        active_val = state.active_filter_value.get()

        def _make_item_button(title: str, meta: str, item_id: str, is_active: bool) -> ui.Tag:
            cls = "mi-import-item active" if is_active else "mi-import-item"
            payload_js = json.dumps({"id": item_id, "mode": mode, "ts": 0})
            return ui.tags.button(
                ui.div(title, class_="mi-import-date"),
                ui.div(meta, class_="mi-import-meta"),
                type="button",
                class_=cls,
                onclick=(
                    f"if(window.Shiny&&window.Shiny.setInputValue)"
                    f"{{var p={payload_js};p.ts=Date.now();window.Shiny.setInputValue('selected_import_id',p,{{priority:'event'}});}}"
                ),
            )

        if mode == "keyword":
            raw_kw = _active_filter_search()
            if not raw_kw:
                return ui.p(
                    f"Geben Sie oben ein Schlagwort ein (z. B. SNB, Fed), um alle Treffer der letzten {days} Tage zusammenzustellen.",
                    style="font-size: 12.5px; color: #5A687C; margin: 0;",
                )
            matched_doc = current if (current and current.id.startswith("schlagwort_")) else compose_document_by_keyword(raw_kw, days=days)
            if matched_doc is None:
                return ui.p(
                    f"Keine Treffer für «{raw_kw}» in den letzten {days} Tagen.",
                    style="font-size: 12.5px; color: #5A687C; margin: 0;",
                )
            cards = []
            for comp in matched_doc.part2_companies:
                cards.append(
                    ui.div(
                        ui.div(comp.company_name, class_="mi-import-date"),
                        ui.div(f"{comp.publication_date} · {comp.headline}", class_="mi-import-meta"),
                        class_="mi-import-item active",
                    )
                )
            for macro in matched_doc.part3_macro_news:
                cards.append(
                    ui.div(
                        ui.div(macro.headline or "Makro-Kommentar", class_="mi-import-date"),
                        ui.div(f"{macro.publication_date} · Fokus & Makro", class_="mi-import-meta"),
                        class_="mi-import-item active",
                    )
                )
            return ui.div(*cards, class_="mi-import-list")

        if mode == "author":
            authors = list_available_authors(days=days, sort_by=sort_by)
            if search_q:
                authors = [a for a in authors if search_q in a["author"].lower()]
            if not authors:
                return ui.p(
                    f"Keine Autoren-Beiträge in den letzten {days} Tagen gefunden.",
                    style="font-size: 12.5px; color: #5A687C; margin: 0;",
                )
            buttons = [
                _make_item_button(
                    a["author"],
                    f"{a['count']} Beitrag" if a["count"] == 1 else f"{a['count']} Beiträge · letzte {days} Tage",
                    a["author"],
                    a["author"].lower() == active_val.lower(),
                )
                for a in authors
            ]
            return ui.div(*buttons, class_="mi-import-list")

        if mode == "company":
            companies = list_available_companies(days=days, sort_by=sort_by)
            if search_q:
                companies = [
                    c
                    for c in companies
                    if search_q in c["company_name"].lower() or (c["isin"] and search_q in c["isin"].lower())
                ]
            if not companies:
                return ui.p(
                    f"Keine Unternehmens-Kommentare in den letzten {days} Tagen gefunden.",
                    style="font-size: 12.5px; color: #5A687C; margin: 0;",
                )
            buttons = [
                _make_item_button(
                    c["company_name"],
                    (f"{c['isin']} · " if c["isin"] else "")
                    + (f"{c['count']} Kommentar" if c["count"] == 1 else f"{c['count']} Kommentare"),
                    c["key"],
                    c["key"].lower() == active_val.lower(),
                )
                for c in companies
            ]
            return ui.div(*buttons, class_="mi-import-list")

        # Default: mode == "date"
        selected_date = _active_filter_date()
        current_id = current.id if current else ""
        all_items = list_imports()
        if selected_date and selected_date != "__all__":
            items = [it for it in all_items if (it.get("publication_date") or "") == selected_date]
        else:
            items = all_items
        if not items:
            return ui.p(
                "Keine Ausgaben für das gewählte Datum vorhanden.",
                style="font-size: 12.5px; color: #5A687C; margin: 0;",
            )

        buttons = [
            _make_item_button(
                item["publication_date"] or item["id"],
                f"{item['company_count']} Unternehmen · {item['macro_count']} Makro · {item['filename']}",
                item["id"],
                item["id"] == current_id,
            )
            for item in items
        ]
        return ui.div(*buttons, class_="mi-import-list")

    @output
    @render.ui
    def document_summary_header() -> ui.Tag:
        doc = state.current_doc.get()
        if doc is None:
            return ui.div(
                ui.h3("Kein Morgeninfo geladen", class_="mi-panel-title"),
                ui.p(
                    "Laden Sie links ein LUKB-Morgeninfo-PDF hoch, um die Textblöcke aus Teil 2 und Teil 3 als JSON zu extrahieren.",
                    style="font-size: 13px; color: #5A687C; margin: 0;",
                ),
            )

        src = doc.source
        return ui.div(
            ui.h3(f"Morgeninfo vom {src.publication_date}", class_="mi-panel-title", style="margin-bottom: 2px;"),
            ui.div(
                ui.span(f"📄 {src.filename}", class_="mi-pill"),
                ui.span(f"🕒 PDF-Timestamp: {src.pdf_created_at or 'n/a'}", class_="mi-pill"),
                ui.span(f"📊 Teil 1: {len(doc.part1_market_tables)} Tabellen", class_="mi-pill"),
                ui.span(f"🏢 Teil 2: {len(doc.part2_companies)} Blöcke", class_="mi-pill"),
                ui.span(f"🌍 Teil 3: {len(doc.part3_macro_news)} Spalten", class_="mi-pill"),
                class_="mi-meta-pills",
            ),
        )

    def _active_template_id() -> str:
        try:
            val = input.selected_template_id()
            return str(val) if val else DEFAULT_TEMPLATE_ID
        except Exception:
            return DEFAULT_TEMPLATE_ID

    def _active_chart_months() -> int:
        try:
            val = input.chart_months()
            return int(val) if val is not None else DEFAULT_CHART_MONTHS
        except Exception:
            return DEFAULT_CHART_MONTHS

    @render.download(
        filename=lambda: (
            f"{state.current_doc.get().id}_{_active_template_id()}.pdf"
            if state.current_doc.get()
            else "morgeninfo.pdf"
        )
    )
    def download_typst_pdf():
        doc = state.current_doc.get()
        if doc is None:
            yield b""
            return
        yield compile_morgeninfo_pdf(
            doc,
            template_id=_active_template_id(),
            chart_months=_active_chart_months(),
        )

    @render.download(
        filename=lambda: f"{state.current_doc.get().id}.json" if state.current_doc.get() else "morgeninfo.json"
    )
    def download_json():
        doc = state.current_doc.get()
        if doc is None:
            yield "{}"
            return
        yield doc.model_dump_json(indent=2)

    @output
    @render.ui
    async def typst_preview_view() -> ui.Tag:
        doc = state.current_doc.get()
        if doc is None:
            return ui.p("Noch keine Daten vorhanden.", style="color: #5A687C; margin-top: 12px;")

        preview_doc = doc
        preview_notice = None
        total_blocks = len(doc.part2_companies) + len(doc.part3_macro_news)
        if doc.source.sha256 == "composed" and total_blocks > _PREVIEW_MAX_COMPOSED_BLOCKS:
            comp_slice = doc.part2_companies[:_PREVIEW_MAX_COMPOSED_BLOCKS]
            rem = max(0, _PREVIEW_MAX_COMPOSED_BLOCKS - len(comp_slice))
            macro_slice = doc.part3_macro_news[:rem]
            preview_doc = doc.model_copy(
                update={
                    "part2_companies": comp_slice,
                    "part3_macro_news": macro_slice,
                }
            )
            preview_notice = ui.div(
                f"Live-Vorschau zeigt die ersten {_PREVIEW_MAX_COMPOSED_BLOCKS} von {total_blocks} Treffern "
                f"(der PDF-Export enthält alle {total_blocks} Treffer).",
                style=(
                    "margin: 10px 0 6px 0; padding: 8px 12px; border-radius: 6px; "
                    "background: #EEF6FC; border: 1px solid #99D4ED; color: #002855; font-size: 12.5px;"
                ),
            )

        tpl_id = _active_template_id()
        chart_months = _active_chart_months()
        try:
            svg_pages = await asyncio.to_thread(
                compile_morgeninfo_svg,
                preview_doc,
                tpl_id,
                chart_months,
            )
        except Exception as exc:
            logger.exception("Typst-Vorschau fehlgeschlagen")
            return ui.div(
                ui.p(f"Typst-Kompilierung fehlgeschlagen: {exc}", style="color: #B91C1C; margin: 12px 0;"),
            )

        page_nodes = []
        for idx, svg_markup in enumerate(svg_pages, start=1):
            page_nodes.append(
                ui.div(
                    ui.div(f"Seite {idx} / {len(svg_pages)}", class_="mi-typst-page-label"),
                    ui.div(ui.HTML(svg_markup), class_="mi-typst-page"),
                )
            )
        if preview_notice is not None:
            return ui.div(preview_notice, ui.div(*page_nodes, class_="mi-typst-viewport"))
        return ui.div(*page_nodes, class_="mi-typst-viewport")

    @output
    @render.ui
    def extracted_blocks_view() -> ui.Tag:
        doc = state.current_doc.get()
        if doc is None:
            return ui.p("Noch keine Daten vorhanden.", style="color: #5A687C; margin-top: 12px;")

        company_cards = []
        for comp in doc.part2_companies:
            badges = []
            if comp.isin:
                badges.append(ui.span(f"ISIN: {comp.isin}", class_="mi-badge"))
            if comp.rating:
                badges.append(ui.span(f"Qualität: {comp.rating}", class_="mi-badge"))
            if comp.price:
                badges.append(ui.span(comp.price, class_="mi-badge"))
            if comp.author:
                badges.append(ui.span(f"Autor: {comp.author}", class_="mi-badge"))
            if comp.publication_date:
                badges.append(ui.span(f"Datum: {comp.publication_date}", class_="mi-badge"))
            if comp.logo_asset:
                badges.append(ui.span(f"Logo: {comp.logo_asset}", class_="mi-badge"))
            badges.append(
                ui.span(
                    f"S. {', '.join(str(p) for p in comp.source_pages)}",
                    class_="mi-badge",
                )
            )

            company_cards.append(
                ui.div(
                    ui.div(
                        ui.span(comp.company_name or comp.id, class_="mi-block-company"),
                        ui.div(*badges, class_="mi-block-badges"),
                        class_="mi-block-header",
                    ),
                    ui.div(comp.headline, class_="mi-block-headline") if comp.headline else None,
                    *[ui.p(p, class_="mi-block-para") for p in comp.paragraphs],
                    class_="mi-block-card",
                )
            )

        macro_cards = []
        for macro in doc.part3_macro_news:
            col_label = "Linke Spalte" if macro.column == "left" else "Rechte Spalte"
            macro_cards.append(
                ui.div(
                    ui.div(
                        ui.span(macro.headline or macro.id, class_="mi-block-company"),
                        ui.div(
                            ui.span(col_label, class_="mi-badge"),
                            *(
                                [ui.span(f"Autor: {macro.author}", class_="mi-badge")]
                                if macro.author
                                else []
                            ),
                            *(
                                [ui.span(f"Datum: {macro.publication_date}", class_="mi-badge")]
                                if macro.publication_date
                                else []
                            ),
                            *(
                                [ui.span(f"{len(macro.figure_assets)} Chart(s)", class_="mi-badge")]
                                if macro.figure_assets
                                else []
                            ),
                            ui.span(
                                f"S. {', '.join(str(p) for p in macro.source_pages)}",
                                class_="mi-badge",
                            ),
                            class_="mi-block-badges",
                        ),
                        class_="mi-block-header",
                    ),
                    *[ui.p(p, class_="mi-block-para") for p in macro.paragraphs],
                    class_="mi-block-card is-macro",
                )
            )

        market_cards = []
        for tbl in doc.part1_market_tables:
            table_rows = [
                ui.tags.tr(
                    ui.tags.td(r.instrument, style="padding: 3px 8px 3px 0;"),
                    ui.tags.td(r.value, style="padding: 3px 8px; text-align: right;"),
                    ui.tags.td(r.change_1d, style="padding: 3px 8px; text-align: right;"),
                    ui.tags.td(r.change_ytd, style="padding: 3px 0 3px 8px; text-align: right;"),
                    style="border-bottom: 1px solid #E2E8F0;",
                )
                for r in tbl.rows
            ]
            market_cards.append(
                ui.div(
                    ui.div(
                        ui.span(tbl.title, class_="mi-block-company"),
                        ui.div(ui.span(f"{len(tbl.rows)} Werte", class_="mi-badge"), class_="mi-block-badges"),
                        class_="mi-block-header",
                    ),
                    ui.tags.table(
                        ui.tags.thead(
                            ui.tags.tr(
                                ui.tags.th("", style="padding: 4px 8px 4px 0;"),
                                ui.tags.th(tbl.value_label, style="padding: 4px 8px; text-align: right;"),
                                ui.tags.th(tbl.change_1d_label, style="padding: 4px 8px; text-align: right;"),
                                ui.tags.th(tbl.change_ytd_label, style="padding: 4px 0 4px 8px; text-align: right;"),
                                style="border-bottom: 2px solid #009FE3; font-size: 11.5px; color: #5A687C;",
                            )
                        ),
                        ui.tags.tbody(*table_rows, style="font-size: 12.5px;"),
                        style="width: 100%; border-collapse: collapse;",
                    ),
                    class_="mi-block-card",
                )
            )

        return ui.div(
            ui.h4("Teil 1 — Marktdaten (Seite 1)", class_="mi-section-heading"),
            *(market_cards or [ui.p("Keine Marktdaten-Tabellen erkannt.", style="color:#5A687C;")]),
            ui.h4("Teil 2 — Unternehmens-Kommentare", class_="mi-section-heading", style="margin-top: 20px;"),
            *(company_cards or [ui.p("Keine Unternehmens-Kommentare erkannt.", style="color:#5A687C;")]),
            ui.h4("Teil 3 — Fokus & Makro (News-Spalten)", class_="mi-section-heading", style="margin-top: 20px;"),
            *(macro_cards or [ui.p("Keine Makro-Spalten erkannt.", style="color:#5A687C;")]),
            style="padding-top: 12px;",
        )

    @output
    @render.ui
    def raw_json_view() -> ui.Tag:
        doc = state.current_doc.get()
        if doc is None:
            return ui.p("Noch keine Daten vorhanden.", style="color: #5A687C; margin-top: 12px;")
        return ui.div(
            ui.tags.pre(doc.model_dump_json(indent=2), class_="mi-json-pre"),
            style="padding-top: 12px;",
        )
