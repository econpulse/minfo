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
    compose_document_filtered,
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

    # Beim Session-Start einmalig den neuesten gespeicherten Import laden (falls vorhanden)
    startup_loaded = False

    @reactive.effect
    def _load_latest_on_startup() -> None:
        nonlocal startup_loaded
        if startup_loaded:
            return
        startup_loaded = True
        with reactive.isolate():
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

    active_keyword: reactive.Value[str] = reactive.Value("")

    def _active_filter_days() -> int:
        try:
            val = input.filter_days()
            return int(val) if str(val) in ("30", "90", "180", "360", "0") else 30
        except Exception:
            return 30

    def _filter_imports_by_window(items: list[dict], days: int, date_val: str) -> list[dict]:
        cutoff = (date.today() - timedelta(days=days)).isoformat() if days > 0 else None
        out: list[dict] = []
        for it in items:
            pub = str(it.get("publication_date") or "").strip()
            if cutoff and pub and pub < cutoff:
                continue
            if date_val and date_val != "__all__" and pub != date_val:
                continue
            out.append(it)
        return out

    def _active_filter_date() -> str:
        try:
            val = input.filter_date()
            return str(val) if val else "__all__"
        except Exception:
            return "__all__"

    def _active_filter_author() -> str:
        try:
            val = input.filter_author()
            return str(val) if val else "__all__"
        except Exception:
            return "__all__"

    def _active_filter_company() -> str:
        try:
            val = input.filter_company()
            return str(val) if val else "__all__"
        except Exception:
            return "__all__"

    def _active_filter_keyword() -> str:
        try:
            val = input.filter_keyword()
            return str(val or "").strip()
        except Exception:
            return ""

    @reactive.effect
    def _sync_filter_choices() -> None:
        _ = state.imports_version.get()
        days = _active_filter_days()
        dates: list[str] = []
        seen: set[str] = set()
        for item in list_imports():
            d = str(item.get("publication_date") or "").strip()
            if d and d not in seen:
                seen.add(d)
                dates.append(d)
        date_choices: dict[str, str] = {"__all__": "Alle"}
        for d in dates:
            date_choices[d] = d

        author_choices: dict[str, str] = {"__all__": "Alle", "__none__": "Ohne Autor"}
        for a in list_available_authors(days=days, sort_by="alpha_asc"):
            name = str(a.get("author") or "").strip()
            if name:
                author_choices[name] = name

        company_choices: dict[str, str] = {"__all__": "Alle"}
        for c in list_available_companies(days=days, sort_by="alpha_asc"):
            key = str(c.get("key") or "").strip()
            name = str(c.get("company_name") or key).strip()
            isin = str(c.get("isin") or "").strip()
            if key:
                company_choices[key] = f"{name} ({isin})" if isin else name

        with reactive.isolate():
            cur_date = _active_filter_date()
            cur_author = _active_filter_author()
            cur_company = _active_filter_company()

        ui.update_select(
            "filter_date",
            choices=date_choices,
            selected=cur_date if cur_date in date_choices else "__all__",
        )
        ui.update_selectize(
            "filter_author",
            choices=author_choices,
            selected=cur_author if cur_author in author_choices else "__all__",
        )
        ui.update_selectize(
            "filter_company",
            choices=company_choices,
            selected=cur_company if cur_company in company_choices else "__all__",
        )

    @reactive.effect
    @reactive.event(input.selected_import_id)
    def _on_select_import() -> None:
        payload = input.selected_import_id()
        val = str(payload.get("id") or "") if isinstance(payload, dict) else str(payload or "")
        if not val:
            return
        try:
            state.active_filter_value.set(val)
            state.current_doc.set(load_import(val))
        except Exception as exc:
            ui.notification_show(f"Auswahl konnte nicht geladen werden: {exc}", type="error", duration=5)

    prev_filter_date = "__all__"
    prev_filter_days = 30

    @reactive.effect
    def _on_filter_changed() -> None:
        nonlocal prev_filter_date, prev_filter_days
        _ = state.imports_version.get()
        days = _active_filter_days()
        date_val = _active_filter_date()

        if date_val != "__all__" and days > 0:
            cutoff = (date.today() - timedelta(days=days)).isoformat()
            if date_val < cutoff:
                if date_val != prev_filter_date:
                    days = 0
                    ui.update_select("filter_days", selected="0")
                elif days != prev_filter_days:
                    date_val = "__all__"
                    ui.update_select("filter_date", selected="__all__")

        prev_filter_date = date_val
        prev_filter_days = days

        author_val = _active_filter_author()
        company_val = _active_filter_company()
        keyword_val = _active_filter_keyword()
        active_keyword.set(keyword_val)

        if author_val != "__all__" or company_val != "__all__" or keyword_val:
            doc = compose_document_filtered(
                publication_date=date_val,
                author=author_val,
                company_key=company_val,
                keyword=keyword_val,
                days=days,
            )
            state.current_doc.set(doc)
            return

        items = _filter_imports_by_window(list_imports(), days, date_val)
        if not items:
            state.current_doc.set(None)
            return
        valid_ids = {it["id"] for it in items}
        with reactive.isolate():
            current = state.current_doc.get()
        if current is None or current.source.sha256 == "composed" or current.id not in valid_ids:
            try:
                state.active_filter_value.set(items[0]["id"])
                state.current_doc.set(load_import(items[0]["id"]))
            except Exception:
                pass

    @output
    @render.ui
    def saved_imports_list() -> ui.Tag:
        _ = state.imports_version.get()
        days = _active_filter_days()
        date_val = _active_filter_date()
        author_val = _active_filter_author()
        company_val = _active_filter_company()
        keyword_val = active_keyword.get()
        current = state.current_doc.get()

        def _make_item_button(title: str, meta: str, item_id: str, is_active: bool) -> ui.Tag:
            cls = "mi-import-item active" if is_active else "mi-import-item"
            payload_js = json.dumps({"id": item_id, "ts": 0})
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

        if author_val != "__all__" or company_val != "__all__" or keyword_val:
            if current is None or not (current.part2_companies or current.part3_macro_news):
                return ui.p(
                    "Keine Treffer für die gewählten Filter.",
                    style="font-size: 12.5px; color: #5A687C; margin: 0;",
                )
            cards = []
            for comp in current.part2_companies:
                cards.append(
                    ui.div(
                        ui.div(comp.company_name, class_="mi-import-date"),
                        ui.div(f"{comp.publication_date} · {comp.headline}", class_="mi-import-meta"),
                        class_="mi-import-item active",
                    )
                )
            for macro in current.part3_macro_news:
                cards.append(
                    ui.div(
                        ui.div(macro.headline or "Makro-Kommentar", class_="mi-import-date"),
                        ui.div(f"{macro.publication_date} · Fokus & Makro", class_="mi-import-meta"),
                        class_="mi-import-item active",
                    )
                )
            return ui.div(*cards, class_="mi-import-list")

        current_id = current.id if current else ""
        items = _filter_imports_by_window(list_imports(), days, date_val)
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
        highlight_kw = active_keyword.get()
        try:
            svg_pages = await asyncio.to_thread(
                compile_morgeninfo_svg,
                preview_doc,
                tpl_id,
                chart_months,
                highlight_kw,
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
