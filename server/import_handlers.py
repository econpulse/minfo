"""
Server-Handler für PDF-Upload, Import-Verarbeitung, JSON-Auswahl & Dashboard-Rendering.
"""

from __future__ import annotations

import asyncio
import html
import json
import logging
import re
from datetime import date, timedelta
from pathlib import Path
from shiny import Inputs, Outputs, Session, reactive, render, ui

from database.repository import (
    get_timeseries_status,
    parse_flexible_date,
    save_uploaded_timeseries_parquet,
)
from schemas.morgeninfo import MorgeninfoDocument
from server.state import SessionState
from services.author_backfill import (
    assign_authors_in_imports,
    get_missing_authors_overview,
)
from services.author_mapping import (
    delete_author_mapping,
    find_author_mapping_candidates,
    load_author_mappings,
    upsert_author_mapping,
)
from services.backup import export_backup_zip, import_backup_zip
from services.company_mapping import (
    delete_mapping,
    find_mapping_candidates,
    load_mappings,
    upsert_mapping,
)
from services.rating_tracker import (
    build_rating_dashboard_data,
    export_rating_history_csv,
    export_rating_snapshot_csv,
    render_rating_phase_chart_svg,
)
from services.composer import (
    compose_document_filtered,
    list_available_authors,
    list_available_companies,
    list_available_dates,
)
from services.pdf_importer import import_pdf_or_zip_batch
from services.renderer import (
    DEFAULT_CHART_MONTHS,
    DEFAULT_TEMPLATE_ID,
    compile_morgeninfo_pdf,
    compile_morgeninfo_svg,
    invalidate_assets_cache,
)
from services.search_index import (
    reapply_author_mappings_in_index,
    reapply_company_mappings_in_index,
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

    def _highlight_html(text: str, kw: str) -> ui.HTML | str:
        if not kw or not text:
            return text
        raw_tokens = [t.strip().strip('"').lstrip("-") for t in kw.split() if t.strip() and t not in ("OR", "||")]
        tokens = [re.escape(t) for t in raw_tokens if t]
        if not tokens:
            return text
        pattern = re.compile("(" + "|".join(tokens) + ")", re.IGNORECASE)
        escaped = html.escape(text)
        marked = pattern.sub(r'<mark class="mi-hl">\1</mark>', escaped)
        return ui.HTML(marked)

    @output
    @render.ui
    def calendar_dates_data() -> ui.Tag:
        _ = state.imports_version.get()
        days = _active_filter_days()
        cur_date = _active_filter_date()
        dates = list_available_dates(days=days)
        selected_date = cur_date if cur_date in dates else "__all__"
        return ui.div(
            id="mi-cal-data",
            style="display: none;",
            **{
                "data-dates": json.dumps(dates),
                "data-selected": selected_date,
            },
        )

    last_author_choices: dict[str, str] | None = None
    last_author_selected: str | None = None
    last_company_choices: dict[str, str] | None = None
    last_company_selected: str | None = None

    @reactive.effect
    def _sync_filter_choices() -> None:
        nonlocal last_author_choices, last_author_selected, last_company_choices, last_company_selected
        _ = state.imports_version.get()
        days = _active_filter_days()
        cur_date = _active_filter_date()
        cur_author = _active_filter_author()
        cur_company = _active_filter_company()
        cur_keyword = _active_filter_keyword()

        author_choices: dict[str, str] = {"__all__": "Alle", "__none__": "Ohne Autor"}
        for a in list_available_authors(
            days=days,
            sort_by="alpha_asc",
            publication_date=cur_date,
            company_key=cur_company,
            keyword=cur_keyword,
        ):
            name = str(a.get("author") or "").strip()
            cnt = int(a.get("count") or 0)
            if name:
                author_choices[name] = f"{name} ({cnt})"

        company_choices: dict[str, str] = {"__all__": "Alle"}
        for c in list_available_companies(
            days=days,
            sort_by="alpha_asc",
            publication_date=cur_date,
            author=cur_author,
            keyword=cur_keyword,
        ):
            key = str(c.get("key") or "").strip()
            name = str(c.get("company_name") or key).strip()
            isin = str(c.get("isin") or "").strip()
            cnt = int(c.get("count") or 0)
            if key:
                label = f"{name} ({isin})" if isin else name
                company_choices[key] = f"{label} · {cnt}"

        sel_author = cur_author if cur_author in author_choices else "__all__"
        if author_choices != last_author_choices or sel_author != last_author_selected:
            last_author_choices = author_choices
            last_author_selected = sel_author
            ui.update_selectize(
                "filter_author",
                choices=author_choices,
                selected=sel_author,
            )

        sel_company = cur_company if cur_company in company_choices else "__all__"
        if company_choices != last_company_choices or sel_company != last_company_selected:
            last_company_choices = company_choices
            last_company_selected = sel_company
            ui.update_selectize(
                "filter_company",
                choices=company_choices,
                selected=sel_company,
            )

    @reactive.effect
    @reactive.event(input.reset_filters)
    async def _on_reset_filters() -> None:
        ui.update_select("filter_days", selected="30")
        ui.update_selectize("filter_author", selected="__all__")
        ui.update_selectize("filter_company", selected="__all__")
        state.active_keyword.set("")
        state.is_filtered_mode.set(False)
        state.filter_total_count.set(0)
        await session.send_custom_message("mi-reset-keyword", {})

    @reactive.effect
    @reactive.event(input.selected_import_id)
    def _on_select_import() -> None:
        payload = input.selected_import_id()
        val = str(payload.get("id") or "") if isinstance(payload, dict) else str(payload or "")
        if not val:
            return
        try:
            state.active_filter_value.set(val)
            state.is_filtered_mode.set(False)
            state.current_doc.set(load_import(val))
        except Exception as exc:
            ui.notification_show(f"Auswahl konnte nicht geladen werden: {exc}", type="error", duration=5)

    @reactive.effect
    async def _on_filter_changed() -> None:
        _ = state.imports_version.get()
        days = _active_filter_days()
        date_val = _active_filter_date()
        author_val = _active_filter_author()
        company_val = _active_filter_company()
        keyword_val = _active_filter_keyword()

        if author_val != "__all__" or company_val != "__all__" or keyword_val:
            doc = await asyncio.to_thread(
                compose_document_filtered,
                publication_date=date_val,
                author=author_val,
                company_key=company_val,
                keyword=keyword_val,
                days=days,
            )
            total = (len(doc.part2_companies) + len(doc.part3_macro_news)) if doc else 0
            state.active_keyword.set(keyword_val)
            state.is_filtered_mode.set(True)
            state.filter_total_count.set(total)
            state.current_doc.set(doc)
            return

        state.active_keyword.set("")
        state.is_filtered_mode.set(False)
        state.filter_total_count.set(0)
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
        is_filtered = state.is_filtered_mode.get()
        total_count = state.filter_total_count.get()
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

        if is_filtered:
            if current is None or not (current.part2_companies or current.part3_macro_news):
                return ui.div(
                    ui.p(
                        "Keine Treffer für die gewählten Filter.",
                        style="font-size: 12.5px; color: #5A687C; margin: 0 0 8px 0;",
                    ),
                    ui.tags.button(
                        "Filter zurücksetzen",
                        type="button",
                        class_="btn btn-sm btn-outline-secondary",
                        onclick="if(window.Shiny&&window.Shiny.setInputValue){window.Shiny.setInputValue('reset_filters',Date.now(),{priority:'event'});}",
                    ),
                )
            summary = ui.div(
                f"{total_count} Treffer ({len(current.part2_companies)} Unternehmen · {len(current.part3_macro_news)} Makro)",
                class_="mi-filter-summary",
            )
            cards = []
            for comp in current.part2_companies:
                if comp.source_doc_id:
                    cards.append(
                        _make_item_button(
                            comp.company_name,
                            f"{comp.publication_date} · {comp.headline}",
                            comp.source_doc_id,
                            True,
                        )
                    )
                else:
                    cards.append(
                        ui.div(
                            ui.div(comp.company_name, class_="mi-import-date"),
                            ui.div(f"{comp.publication_date} · {comp.headline}", class_="mi-import-meta"),
                            class_="mi-import-item active",
                        )
                    )
            for macro in current.part3_macro_news:
                if macro.source_doc_id:
                    cards.append(
                        _make_item_button(
                            macro.headline or "Makro-Kommentar",
                            f"{macro.publication_date} · Fokus & Makro",
                            macro.source_doc_id,
                            True,
                        )
                    )
                else:
                    cards.append(
                        ui.div(
                            ui.div(macro.headline or "Makro-Kommentar", class_="mi-import-date"),
                            ui.div(f"{macro.publication_date} · Fokus & Makro", class_="mi-import-meta"),
                            class_="mi-import-item active",
                        )
                    )
            return ui.div(summary, ui.div(*cards, class_="mi-import-list"))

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
            if state.is_filtered_mode.get():
                return ui.div(
                    ui.h3("Keine Treffer für die aktuellen Filter", class_="mi-panel-title"),
                    ui.p(
                        "Passen Sie die Filterkriterien links an oder setzen Sie alle Filter zurück.",
                        style="font-size: 13px; color: #5A687C; margin: 0 0 8px 0;",
                    ),
                    ui.tags.button(
                        "Filter zurücksetzen",
                        type="button",
                        class_="btn btn-sm btn-outline-primary",
                        onclick="if(window.Shiny&&window.Shiny.setInputValue){window.Shiny.setInputValue('reset_filters',Date.now(),{priority:'event'});}",
                    ),
                )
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

    @render.download(
        filename=lambda: f"morgeninfo_backup_{date.today().isoformat()}.zip"
    )
    def download_backup_zip():
        yield export_backup_zip()

    def _active_rating_as_of() -> str:
        try:
            val = input.rating_as_of_date()
            if hasattr(val, "isoformat"):
                return val.isoformat()
            return str(val or "").strip()
        except Exception:
            return ""

    @render.download(
        filename=lambda: f"lukb_rating_snapshot_{_active_rating_as_of() or date.today().isoformat()}.csv"
    )
    def download_rating_snapshot_csv():
        yield export_rating_snapshot_csv(as_of_date=_active_rating_as_of() or None)

    @render.download(
        filename=lambda: f"lukb_rating_historie_{_active_rating_as_of() or date.today().isoformat()}.csv"
    )
    def download_rating_history_csv():
        yield export_rating_history_csv(as_of_date=_active_rating_as_of() or None)

    @reactive.effect
    @reactive.event(input.backup_zip_upload)
    async def _on_backup_zip_upload() -> None:
        files = input.backup_zip_upload()
        if not files:
            return
        file_info = files[0]
        datapath = file_info.get("datapath")
        if not datapath:
            return
        mode = "replace" if str(input.backup_import_mode() or "merge") == "replace" else "merge"
        try:
            zip_bytes = Path(datapath).read_bytes()
            stats = await asyncio.to_thread(import_backup_zip, zip_bytes, mode=mode)
            if mode == "replace":
                state.current_doc.set(None)
                state.active_filter_value.set("")
            state.imports_version.set(state.imports_version.get() + 1)
            ui.notification_show(
                f"Backup wiederhergestellt ({mode}): "
                f"{stats['imports']} Ausgaben, {stats['macro_charts']} Charts, {stats['logos']} Logos.",
                type="message",
                duration=6,
            )
        except Exception as exc:
            logger.exception("Backup-Import fehlgeschlagen")
            ui.notification_show(f"Fehler beim Backup-Import: {exc}", type="error", duration=7)

    @reactive.effect
    @reactive.event(input.timeseries_parquet_upload)
    async def _on_timeseries_parquet_upload() -> None:
        files = input.timeseries_parquet_upload()
        if not files:
            return
        file_info = files[0]
        orig_name = str(file_info.get("name") or "Zeitreihen.parquet")
        datapath = file_info.get("datapath")
        if not datapath or not Path(datapath).exists():
            ui.notification_show("Temporäre Upload-Datei nicht gefunden.", type="warning", duration=5)
            return
        if Path(orig_name).suffix.lower() != ".parquet":
            ui.notification_show(
                f"{orig_name}: Bitte eine gültige .parquet-Datei auswählen.",
                type="warning",
                duration=6,
            )
            return
        try:
            raw_bytes = await asyncio.to_thread(Path(datapath).read_bytes)
            meta = await asyncio.to_thread(save_uploaded_timeseries_parquet, raw_bytes, orig_name)
            invalidate_assets_cache()
            state.timeseries_version.set(state.timeseries_version.get() + 1)
            date_span = (
                f"{meta['date_min']} bis {meta['date_max']}"
                if meta.get("date_min") and meta.get("date_max")
                else "unbekannt"
            )
            ui.notification_show(
                f"Zeitreihen aktualisiert ({meta['original_filename']}): "
                f"{meta['isin_count']} Titel, {meta['point_count']} Datenpunkte ({date_span}).",
                type="message",
                duration=7,
            )
        except Exception as exc:
            logger.exception("Zeitreihen-Parquet-Upload fehlgeschlagen")
            ui.notification_show(f"Fehler beim Parquet-Upload: {exc}", type="error", duration=8)

    @output
    @render.ui
    def timeseries_status_view() -> ui.Tag:
        state.timeseries_version.get()
        status = get_timeseries_status()

        def _fmt_size(num_bytes: int) -> str:
            if num_bytes >= 1024 * 1024:
                return f"{num_bytes / (1024 * 1024):.2f} MB"
            if num_bytes >= 1024:
                return f"{num_bytes / 1024:.1f} KB"
            return f"{num_bytes} B"

        if status["source_type"] == "database":
            return ui.div(
                ui.div(
                    ui.strong("Aktive Quelle: "),
                    ui.span(status["source_label"]),
                    style="margin-bottom: 4px;",
                ),
                ui.div(
                    "Aktuell ist keine Parquet-Datei hinterlegt; Kurscharts nutzen den Datenbank-Fallback.",
                    style="font-size: 12.5px; color: #5A687C;",
                ),
                class_="mi-map-card",
            )

        date_span = (
            f"{status['date_min']} bis {status['date_max']}"
            if status.get("date_min") and status.get("date_max")
            else "—"
        )
        return ui.div(
            ui.div(
                ui.strong("Aktive Quelle: "),
                ui.span(status["source_label"]),
                style="margin-bottom: 6px;",
            ),
            ui.div(
                ui.div(ui.strong("Dateiname: "), ui.code(str(status["original_filename"] or "—"))),
                ui.div(ui.strong("Aktualisiert: "), str(status["uploaded_at"] or "—")),
                ui.div(ui.strong("Grösse: "), _fmt_size(status["size_bytes"])),
                ui.div(ui.strong("Titel (ISIN/Ticker): "), f"{status['isin_count']:,}".replace(",", "'")),
                ui.div(ui.strong("Datenpunkte: "), f"{status['point_count']:,}".replace(",", "'")),
                ui.div(ui.strong("Zeitraum: "), date_span),
                style="display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 6px 14px; font-size: 13px;",
            ),
            class_="mi-map-card",
        )

    @output
    @render.ui
    async def typst_preview_view() -> ui.Tag:
        state.timeseries_version.get()
        doc = state.current_doc.get()
        if doc is None:
            if state.is_filtered_mode.get():
                return ui.p("Keine Treffer für die aktuellen Filter.", style="color: #5A687C; margin-top: 12px;")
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
        highlight_kw = state.active_keyword.get()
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
            if state.is_filtered_mode.get():
                return ui.p("Keine Treffer für die aktuellen Filter.", style="color: #5A687C; margin-top: 12px;")
            return ui.p("Noch keine Daten vorhanden.", style="color: #5A687C; margin-top: 12px;")

        kw = state.active_keyword.get()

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
                    ui.div(_highlight_html(comp.headline, kw), class_="mi-block-headline") if comp.headline else None,
                    *[ui.p(_highlight_html(p, kw), class_="mi-block-para") for p in comp.paragraphs],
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
                    *[ui.p(_highlight_html(p, kw), class_="mi-block-para") for p in macro.paragraphs],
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

    def _refresh_after_author_update(updated_docs: list[str]) -> None:
        if updated_docs:
            cur = state.current_doc.get()
            if cur is not None and cur.id in updated_docs:
                try:
                    state.current_doc.set(load_import(cur.id))
                except Exception:
                    pass
        state.imports_version.set(state.imports_version.get() + 1)

    @reactive.effect
    @reactive.event(input.apply_single_author)
    def _on_apply_single_author() -> None:
        payload = input.apply_single_author()
        if not isinstance(payload, dict):
            return
        author = str(payload.get("author") or "").strip()
        if not author:
            ui.notification_show("Kein Autor ausgewählt – Eintrag bleibt offen.", type="warning", duration=3)
            return
        try:
            count, updated_docs = assign_authors_in_imports([payload])
            _refresh_after_author_update(updated_docs)
            if count > 0:
                ui.notification_show(f"Autor «{author}» übernommen.", type="message", duration=3)
        except Exception as exc:
            logger.exception("Autor konnte nicht übernommen werden")
            ui.notification_show(f"Fehler beim Speichern: {exc}", type="error", duration=5)

    @reactive.effect
    @reactive.event(input.apply_all_missing_authors)
    def _on_apply_all_missing_authors() -> None:
        payload = input.apply_all_missing_authors()
        items = payload.get("items") if isinstance(payload, dict) else None
        if not isinstance(items, list):
            return
        try:
            count, updated_docs = assign_authors_in_imports(items)
            _refresh_after_author_update(updated_docs)
            if count > 0:
                ui.notification_show(
                    f"{count} Autor(en) in {len(updated_docs)} Ausgabe(n) übernommen.",
                    type="message",
                    duration=4,
                )
            else:
                ui.notification_show("Keine Autoren zum Übernehmen ausgewählt.", type="warning", duration=3)
        except Exception as exc:
            logger.exception("Massenübernahme der Autoren fehlgeschlagen")
            ui.notification_show(f"Fehler beim Speichern: {exc}", type="error", duration=5)

    @output
    @render.ui
    def missing_authors_view() -> ui.Tag:
        _ = state.imports_version.get()
        overview = get_missing_authors_overview()
        comp_items = overview["companies"]
        macro_items = overview["macros"]
        all_authors: list[str] = overview["all_authors"]

        if not comp_items and not macro_items:
            return ui.div(
                ui.p(
                    "Alle importierten Artikel in Teil 2 und Teil 3 haben bereits einen Autor.",
                    style="color: #5A687C; margin-top: 12px;",
                ),
            )

        def _render_row(item: dict, idx: int) -> ui.Tag:
            select_id = f"ma_select_{idx}"
            custom_id = f"ma_custom_{idx}"
            suggested = str(item.get("suggested_author") or "").strip()
            options_list = [suggested] if suggested and suggested not in all_authors else []
            options_list.extend(all_authors)

            option_tags = [
                ui.tags.option("— offen lassen —", value="", selected=(suggested == "")),
                *[
                    ui.tags.option(
                        auth,
                        value=auth,
                        selected=(auth == suggested),
                    )
                    for auth in options_list
                ],
                ui.tags.option("✏️ Neuen Autor eingeben…", value="__custom__"),
            ]

            title = (
                str(item.get("company_name") or item.get("isin") or "Unternehmen")
                if item["kind"] == "company"
                else str(item.get("headline") or "Makro-Kommentar")
            )
            meta_parts = [str(item.get("publication_date") or "o. D.")]
            if item["kind"] == "company" and item.get("isin"):
                meta_parts.append(str(item["isin"]))
            if item["kind"] == "company" and item.get("headline"):
                meta_parts.append(str(item["headline"]))

            single_payload = json.dumps(
                {
                    "doc_id": item["doc_id"],
                    "kind": item["kind"],
                    "order": int(item["block_order"]),
                }
            )

            return ui.div(
                ui.div(
                    ui.div(
                        ui.span(title, class_="mi-block-company"),
                        *(
                            [ui.span(f"Vorschlag: {suggested}", class_="mi-badge")]
                            if suggested
                            else []
                        ),
                        class_="mi-ma-title-row",
                    ),
                    ui.div(" · ".join(meta_parts), class_="mi-import-meta"),
                    class_="mi-ma-info",
                ),
                ui.div(
                    ui.tags.select(
                        *option_tags,
                        id=select_id,
                        class_="form-select form-select-sm ma-author-select",
                        onchange=(
                            f"var c=document.getElementById('{custom_id}');"
                            f"if(c){{c.style.display=(this.value==='__custom__')?'block':'none';"
                            f"if(this.value==='__custom__'){{c.focus();}}}}"
                        ),
                        **{
                            "data-doc-id": str(item["doc_id"]),
                            "data-kind": str(item["kind"]),
                            "data-order": str(item["block_order"]),
                        },
                    ),
                    ui.tags.input(
                        id=custom_id,
                        type="text",
                        placeholder="Neuer Autorenname…",
                        class_="form-control form-control-sm ma-custom-author",
                        style="display: none;",
                        **{"data-for-select": select_id},
                    ),
                    ui.tags.button(
                        "Autor übernehmen",
                        type="button",
                        class_="btn btn-outline-primary btn-sm",
                        onclick=(
                            f"var sel=document.getElementById('{select_id}');"
                            f"var cus=document.getElementById('{custom_id}');"
                            f"var auth=(sel&&sel.value==='__custom__')?(cus?cus.value.trim():''):(sel?sel.value:'');"
                            f"var p={single_payload};"
                            f"p.author=auth;p.ts=Date.now();"
                            f"if(window.Shiny&&window.Shiny.setInputValue){{window.Shiny.setInputValue('apply_single_author',p,{{priority:'event'}});}}"
                        ),
                    ),
                    class_="mi-ma-actions",
                ),
                class_="mi-ma-row",
            )

        row_counter = 0
        comp_rows = []
        for it in comp_items:
            row_counter += 1
            comp_rows.append(_render_row(it, row_counter))

        macro_rows = []
        for it in macro_items:
            row_counter += 1
            macro_rows.append(_render_row(it, row_counter))

        bulk_js = (
            "var selects=document.querySelectorAll('.ma-author-select');"
            "var items=[];"
            "selects.forEach(function(s){"
            "var val=s.value;"
            "if(val==='__custom__'){"
            "var cus=document.querySelector('.ma-custom-author[data-for-select=\"'+s.id+'\"]');"
            "val=cus?cus.value.trim():'';"
            "}"
            "if(val){items.push({doc_id:s.getAttribute('data-doc-id'),kind:s.getAttribute('data-kind'),order:parseInt(s.getAttribute('data-order')||'0',10),author:val});}"
            "});"
            "if(window.Shiny&&window.Shiny.setInputValue){"
            "window.Shiny.setInputValue('apply_all_missing_authors',{items:items,ts:Date.now()},{priority:'event'});"
            "}"
        )

        return ui.div(
            ui.div(
                ui.span(
                    f"{len(comp_items)} Unternehmen · {len(macro_items)} Fokus & Makro ohne Autor",
                    class_="mi-pill",
                ),
                ui.tags.button(
                    "Alle Autoren übernehmen",
                    type="button",
                    class_="btn btn-primary btn-sm",
                    onclick=bulk_js,
                ),
                class_="mi-ma-toolbar",
            ),
            ui.h4("Teil 2 — Unternehmens-Kommentare ohne Autor", class_="mi-section-heading"),
            *(comp_rows or [ui.p("Alle Unternehmens-Kommentare haben einen Autor.", style="color: #5A687C;")]),
            ui.h4("Teil 3 — Fokus & Makro ohne Autor", class_="mi-section-heading", style="margin-top: 20px;"),
            *(macro_rows or [ui.p("Alle Fokus-&-Makro-Beiträge haben einen Autor.", style="color: #5A687C;")]),
            style="padding-top: 12px;",
        )

    selected_rating_company: reactive.Value[str] = reactive.Value("")
    selected_rating_pill: reactive.Value[str] = reactive.Value("__all__")

    @reactive.effect
    @reactive.event(input.rating_pick_company)
    def _on_rating_pick_company() -> None:
        payload = input.rating_pick_company()
        key = str(payload.get("key") or "") if isinstance(payload, dict) else str(payload or "")
        selected_rating_company.set(key)

    @reactive.effect
    @reactive.event(input.rating_pill_filter)
    def _on_rating_pill_filter() -> None:
        payload = input.rating_pill_filter()
        val = str(payload.get("rating") or "__all__") if isinstance(payload, dict) else str(payload or "__all__")
        selected_rating_pill.set(val)

    def _rating_filter_context():
        _ = state.imports_version.get()
        as_of = _active_rating_as_of()
        active_pill = selected_rating_pill.get()
        try:
            search_q = str(input.rating_search() or "").strip().lower()
        except Exception:
            search_q = ""
        try:
            change_window = str(input.rating_change_window() or "all").strip()
        except Exception:
            change_window = "all"
        try:
            view_mode = str(input.rating_view_mode() or "snapshots").strip()
        except Exception:
            view_mode = "snapshots"

        data = build_rating_dashboard_data(as_of_date=as_of or None)
        snapshots = data["snapshots"]
        history = data["history"]
        summary = data["summary"]
        ref_dt = parse_flexible_date(as_of) or date.today()
        window_days = int(change_window) if change_window.isdigit() else None

        def _matches_search(row: dict) -> bool:
            if not search_q:
                return True
            hay = " ".join(
                [
                    str(row.get("company_name") or ""),
                    str(row.get("isin") or ""),
                    str(row.get("author") or ""),
                    str(row.get("current_rating") or row.get("rating") or ""),
                    str(row.get("previous_rating") or ""),
                ]
            ).lower()
            return search_q in hay

        def _matches_pill(rating_val: str) -> bool:
            if active_pill == "__all__":
                return True
            if active_pill == "ohne Rating":
                return not (rating_val or "").strip()
            return (rating_val or "").strip().lower() == active_pill.lower()

        def _within_change_window(date_str: str) -> bool:
            if window_days is None:
                return True
            dt = parse_flexible_date(date_str)
            if dt is None:
                return False
            return (ref_dt - dt).days <= window_days

        filtered_snaps = [
            s
            for s in snapshots
            if _matches_search(s)
            and _matches_pill(s["current_rating"])
            and (change_window == "all" or (s["changed"] and _within_change_window(s["last_change_date"])))
        ]
        filtered_changes = [
            h
            for h in history
            if h["is_change"]
            and _matches_search(h)
            and _matches_pill(h["rating"])
            and _within_change_window(h["publication_date"])
        ]
        return as_of, active_pill, snapshots, history, summary, filtered_snaps, filtered_changes, view_mode

    def _rating_badge(rating: str) -> ui.Tag:
        low = (rating or "").strip().lower()
        cls = "mi-rating-badge"
        if "favor" in low:
            cls += " is-fav"
        elif low == "gut":
            cls += " is-gut"
        elif low in ("neutral", "halten"):
            cls += " is-neutral"
        elif low in ("schwach", "unattraktiv", "reduzieren", "verkaufen"):
            cls += " is-weak"
        return ui.span(rating or "—", class_=cls)

    def _change_pill(prev_rating: str, new_rating: str, direction: str) -> ui.Tag:
        cls = "mi-change-pill"
        arrow = ""
        if direction == "up":
            cls += " is-up"
            arrow = "↑ "
        elif direction == "down":
            cls += " is-down"
            arrow = "↓ "
        return ui.span(f"{arrow}{prev_rating} → {new_rating}", class_=cls)

    def _date_sort_num(date_str: str) -> str:
        clean = (date_str or "").strip().replace("-", "")
        return clean if clean.isdigit() else ""

    @output
    @render.ui
    def ratings_kpi_view() -> ui.Tag:
        _, active_pill, snapshots, _, summary, _, _, _ = _rating_filter_context()
        if not snapshots:
            return ui.div()

        def _make_pill_btn(label: str, value: str, count: int) -> ui.Tag:
            is_act = active_pill == value
            cls = "mi-filter-pill is-active" if is_act else "mi-filter-pill"
            payload_js = json.dumps({"rating": value, "ts": 0})
            return ui.tags.button(
                f"{label} ({count})",
                type="button",
                class_=cls,
                onclick=(
                    f"if(window.Shiny&&window.Shiny.setInputValue)"
                    f"{{var p={payload_js};p.ts=Date.now();window.Shiny.setInputValue('rating_pill_filter',p,{{priority:'event'}});}}"
                ),
            )

        pill_buttons = [_make_pill_btn("Alle", "__all__", summary["total_companies"])]
        for r, cnt in summary["rating_distribution"].items():
            pill_buttons.append(_make_pill_btn(r, r, cnt))

        return ui.div(
            ui.div(
                ui.div(str(summary["total_companies"]), class_="mi-kpi-val"),
                ui.div("Titel", class_="mi-kpi-lbl"),
                class_="mi-kpi-card",
            ),
            ui.div(
                ui.div(str(summary["total_observations"]), class_="mi-kpi-val"),
                ui.div("Snapshots", class_="mi-kpi-lbl"),
                class_="mi-kpi-card",
            ),
            ui.div(
                ui.div(str(summary["total_changes"]), class_="mi-kpi-val"),
                ui.div("Wechsel", class_="mi-kpi-lbl"),
                class_="mi-kpi-card",
            ),
            ui.div(*pill_buttons, class_="mi-filter-pills"),
            class_="mi-kpi-grid",
        )

    @output
    @render.ui
    def ratings_master_view() -> ui.Tag:
        as_of, _, snapshots, _, _, filtered_snaps, filtered_changes, view_mode = _rating_filter_context()
        if not snapshots:
            return ui.p(
                "Keine Unternehmens-Ratings bis zum gewählten Stichtag vorhanden.",
                style="color: #5A687C; margin-top: 12px;",
            )

        with reactive.isolate():
            selected_comp = selected_rating_company.get()

        if view_mode == "changes":
            valid_keys = {h["company_key"] for h in filtered_changes}
            if filtered_changes and selected_comp not in valid_keys:
                selected_comp = filtered_changes[0]["company_key"]
            elif not filtered_changes:
                selected_comp = ""

            change_rows = []
            for h in filtered_changes:
                pick_payload = json.dumps({"key": h["company_key"], "ts": 0})
                row_cls = "is-clickable is-selected-row" if h["company_key"] == selected_comp else "is-clickable"
                change_rows.append(
                    ui.tags.tr(
                        ui.tags.td(
                            h["publication_date"] or "—",
                            style="white-space: nowrap; font-size: 12px;",
                            **{"data-sort": _date_sort_num(h["publication_date"])},
                        ),
                        ui.tags.td(
                            ui.div(h["company_name"], style="font-weight: 600; color: #002855;"),
                            ui.div(h["isin"] or "ohne ISIN", style="font-family: monospace; font-size: 11px; color: #64748B;"),
                            **{"data-sort": h["company_name"]},
                        ),
                        ui.tags.td(
                            _change_pill(h["previous_rating"], h["rating"], h.get("change_direction", "")),
                            **{"data-sort": f"{h['previous_rating']} -> {h['rating']}"},
                        ),
                        ui.tags.td(
                            h["author"] or "—",
                            style="text-align: right; font-weight: 500;",
                            **{"data-sort": h["author"] or ""},
                        ),
                        class_=row_cls,
                        title="Klicken für Kurschart & Historie",
                        onclick=(
                            f"var tbody=this.parentElement;"
                            f"if(tbody){{tbody.querySelectorAll('tr.is-selected-row').forEach(function(r){{r.classList.remove('is-selected-row');}});}}"
                            f"this.classList.add('is-selected-row');"
                            f"if(window.Shiny&&window.Shiny.setInputValue)"
                            f"{{var p={pick_payload};p.ts=Date.now();window.Shiny.setInputValue('rating_pick_company',p,{{priority:'event'}});}}"
                        ),
                    )
                )

            return ui.div(
                ui.div(
                    f"Rating-Wechsel bis {as_of or 'heute'} ({len(filtered_changes)} Wechsel)",
                    class_="mi-rating-panel-title",
                ),
                ui.div(
                    ui.tags.table(
                        ui.tags.thead(
                            ui.tags.tr(
                                ui.tags.th("Datum", **{"data-sort-type": "num"}),
                                ui.tags.th("Titel", **{"data-sort-type": "text"}),
                                ui.tags.th("Wechsel", **{"data-sort-type": "text"}),
                                ui.tags.th("Analyst", style="text-align: right;", **{"data-sort-type": "text"}),
                            )
                        ),
                        ui.tags.tbody(*change_rows),
                        class_="table table-sm table-hover mi-rating-table mi-sortable-table",
                    ),
                    class_="mi-rating-table-wrap",
                )
                if filtered_changes
                else ui.p("Keine Rating-Wechsel für den aktuellen Filter.", style="color: #5A687C; margin-top: 8px;"),
                class_="mi-rating-master",
            )

        valid_keys = {s["company_key"] for s in filtered_snaps}
        if filtered_snaps and selected_comp not in valid_keys:
            selected_comp = filtered_snaps[0]["company_key"]
        elif not filtered_snaps:
            selected_comp = ""

        snap_rows = []
        for s in filtered_snaps:
            if s["changed"]:
                change_cell = ui.div(
                    _change_pill(s["previous_rating"], s["current_rating"], s.get("change_direction", "")),
                    ui.div(s["last_change_date"], style="font-size: 11px; color: #64748B; margin-top: 2px;"),
                )
                change_sort = _date_sort_num(s["last_change_date"])
            else:
                change_cell = ui.span("—", style="color: #94A3B8;")
                change_sort = ""
            pick_payload = json.dumps({"key": s["company_key"], "ts": 0})
            row_cls = "is-clickable is-selected-row" if s["company_key"] == selected_comp else "is-clickable"
            snap_rows.append(
                ui.tags.tr(
                    ui.tags.td(
                        ui.div(s["company_name"], style="font-weight: 600; color: #002855;"),
                        ui.div(s["isin"] or "ohne ISIN", style="font-family: monospace; font-size: 11px; color: #64748B;"),
                        **{"data-sort": s["company_name"]},
                    ),
                    ui.tags.td(
                        _rating_badge(s["current_rating"]),
                        **{"data-sort": str(s.get("rating_score", -1))},
                    ),
                    ui.tags.td(
                        change_cell,
                        **{"data-sort": change_sort},
                    ),
                    ui.tags.td(
                        s["author"] or "—",
                        style="font-weight: 500;",
                        **{"data-sort": s["author"] or ""},
                    ),
                    ui.tags.td(
                        ui.div(s["rating_date"] or "—", style="font-weight: 500; white-space: nowrap;"),
                        ui.div(f"{s['observations_count']}× · {s['changes_count']}W", style="font-size: 11px; color: #64748B;"),
                        style="text-align: right;",
                        **{"data-sort": _date_sort_num(s["rating_date"])},
                    ),
                    class_=row_cls,
                    title="Klicken für Kurschart & Historie",
                    onclick=(
                        f"var tbody=this.parentElement;"
                        f"if(tbody){{tbody.querySelectorAll('tr.is-selected-row').forEach(function(r){{r.classList.remove('is-selected-row');}});}}"
                        f"this.classList.add('is-selected-row');"
                        f"if(window.Shiny&&window.Shiny.setInputValue)"
                        f"{{var p={pick_payload};p.ts=Date.now();window.Shiny.setInputValue('rating_pick_company',p,{{priority:'event'}});}}"
                    ),
                )
            )

        return ui.div(
            ui.div(
                f"Stand per {as_of or 'heute'} ({len(filtered_snaps)} Titel)",
                class_="mi-rating-panel-title",
            ),
            ui.div(
                ui.tags.table(
                    ui.tags.thead(
                        ui.tags.tr(
                            ui.tags.th("Titel", **{"data-sort-type": "text"}),
                            ui.tags.th("Rating", **{"data-sort-type": "num"}),
                            ui.tags.th("Letzter Wechsel", **{"data-sort-type": "num"}),
                            ui.tags.th("Analyst", **{"data-sort-type": "text"}),
                            ui.tags.th("Stand", style="text-align: right;", **{"data-sort-type": "num"}),
                        )
                    ),
                    ui.tags.tbody(*snap_rows),
                    class_="table table-sm table-hover mi-rating-table mi-sortable-table",
                ),
                class_="mi-rating-table-wrap",
            )
            if filtered_snaps
            else ui.p("Keine passenden Titel für den aktuellen Filter.", style="color: #5A687C; margin-top: 8px;"),
            class_="mi-rating-master",
        )

    @output
    @render.ui
    def ratings_detail_view() -> ui.Tag:
        as_of, _, snapshots, history, _, filtered_snaps, filtered_changes, view_mode = _rating_filter_context()
        if not snapshots:
            return ui.div()

        selected_comp = selected_rating_company.get()
        active_list = filtered_changes if view_mode == "changes" else filtered_snaps
        valid_keys = {s["company_key"] for s in active_list}
        if active_list and selected_comp not in valid_keys:
            selected_comp = active_list[0]["company_key"]
        elif not active_list:
            selected_comp = ""

        snap_match = next((s for s in snapshots if s["company_key"] == selected_comp), None)
        if snap_match is None:
            return ui.div(
                ui.p("Wählen Sie links einen Titel aus, um Kursverlauf und Historie zu sehen.", style="color: #5A687C; margin: 0;"),
                class_="mi-rating-detail",
            )

        comp_hist_desc = [h for h in history if h["company_key"] == selected_comp]
        comp_obs_asc = sorted(
            comp_hist_desc,
            key=lambda h: (h["publication_date"], h["doc_id"], h["block_order"]),
        )
        svg_markup = render_rating_phase_chart_svg(
            isin=snap_match["isin"],
            company_name=snap_match["company_name"],
            observations=comp_obs_asc,
            as_of_date=as_of or None,
        )
        chart_body = (
            ui.HTML(svg_markup)
            if svg_markup
            else ui.p(
                f"Keine ausreichenden Kursdaten für {snap_match['isin'] or snap_match['company_name']} in der Zeitreihen-DB.",
                style="color: #5A687C; font-size: 12.5px; margin: 4px 0 8px 0;",
            )
        )

        timeline_items = []
        for h in comp_hist_desc:
            badge = (
                _change_pill(h["previous_rating"], h["rating"], h.get("change_direction", ""))
                if h["is_change"]
                else _rating_badge(h["rating"])
            )
            timeline_items.append(
                ui.div(
                    ui.div(
                        ui.span(h["publication_date"], style="font-weight: 600; color: #002855; font-size: 12px;"),
                        badge,
                        ui.span(h["price"] or "", style="font-size: 12px; color: #475569; margin-left: auto;"),
                        class_="mi-timeline-head",
                    ),
                    ui.div(h["headline"], style="font-size: 12.5px; color: #1E293B; margin-top: 2px;")
                    if h["headline"]
                    else None,
                    ui.div(f"Autor: {h['author']}", style="font-size: 11px; color: #64748B; margin-top: 2px;")
                    if h["author"]
                    else None,
                    class_="mi-timeline-item",
                )
            )

        return ui.div(
            ui.div(
                ui.div(
                    ui.strong(snap_match["company_name"]),
                    _rating_badge(snap_match["current_rating"]),
                    style="display: flex; align-items: center; gap: 8px;",
                ),
                ui.span(
                    f"{snap_match['observations_count']} Kommentar(e) · {snap_match['changes_count']} Wechsel",
                    style="font-size: 11.5px; color: #5A687C;",
                ),
                class_="mi-rating-chart-header",
            ),
            chart_body,
            ui.div("Kommentar- & Rating-Verlauf", class_="mi-rating-panel-title", style="margin-top: 12px;"),
            ui.div(*timeline_items, class_="mi-timeline-list"),
            class_="mi-rating-detail",
        )

    @reactive.effect
    @reactive.event(input.save_company_mapping)
    async def _on_save_company_mapping() -> None:
        canon_name = str(input.map_canonical_name() or "").strip()
        if not canon_name:
            ui.notification_show("Bitte einen kanonischen Unternehmensnamen angeben.", type="warning", duration=4)
            return
        prim_isin = str(input.map_primary_isin() or "").strip().upper()
        isins = [s.strip() for s in str(input.map_isins() or "").split(",") if s.strip()]
        aliases = [s.strip() for s in str(input.map_aliases() or "").split(",") if s.strip()]
        note = str(input.map_note() or "").strip()

        try:
            await asyncio.to_thread(
                upsert_mapping,
                canonical_name=canon_name,
                primary_isin=prim_isin,
                isins=isins,
                aliases=aliases,
                note=note,
            )
            await asyncio.to_thread(reapply_company_mappings_in_index)
            ui.update_text("map_canonical_name", value="")
            ui.update_text("map_primary_isin", value="")
            ui.update_text("map_isins", value="")
            ui.update_text("map_aliases", value="")
            ui.update_text("map_note", value="")
            state.imports_version.set(state.imports_version.get() + 1)
            ui.notification_show(f"Mapping für «{canon_name}» gespeichert und Index aktualisiert.", type="message", duration=4)
        except Exception as exc:
            logger.exception("Mapping konnte nicht gespeichert werden")
            ui.notification_show(f"Fehler beim Speichern: {exc}", type="error", duration=5)

    @reactive.effect
    @reactive.event(input.delete_company_mapping)
    async def _on_delete_company_mapping() -> None:
        payload = input.delete_company_mapping()
        mapping_id = str(payload.get("id") or "") if isinstance(payload, dict) else str(payload or "")
        if not mapping_id:
            return
        try:
            removed = await asyncio.to_thread(delete_mapping, mapping_id)
            if removed:
                await asyncio.to_thread(reapply_company_mappings_in_index)
                state.imports_version.set(state.imports_version.get() + 1)
                ui.notification_show("Mapping entfernt und Index aktualisiert.", type="message", duration=3)
        except Exception as exc:
            logger.exception("Mapping konnte nicht gelöscht werden")
            ui.notification_show(f"Fehler beim Löschen: {exc}", type="error", duration=5)

    @reactive.effect
    @reactive.event(input.use_mapping_candidate)
    def _on_use_mapping_candidate() -> None:
        payload = input.use_mapping_candidate()
        if not isinstance(payload, dict):
            return
        ui.update_text("map_canonical_name", value=str(payload.get("canonical_name") or ""))
        ui.update_text("map_primary_isin", value=str(payload.get("primary_isin") or ""))
        ui.update_text("map_isins", value=", ".join(payload.get("isins") or []))
        ui.update_text("map_aliases", value=", ".join(payload.get("aliases") or []))
        ui.update_text("map_note", value=str(payload.get("kind_label") or ""))

    @output
    @render.ui
    def mapping_candidates_list() -> ui.Tag:
        _ = state.imports_version.get()
        candidates = find_mapping_candidates()
        if not candidates:
            return ui.div(
                ui.h4("Erkannte Abweichungen", class_="mi-section-heading", style="margin-top: 18px;"),
                ui.p(
                    "Keine ungemappten Unternehmen mit wechselnden ISINs oder Namen gefunden.",
                    style="color: #5A687C; font-size: 13px; margin: 0;",
                ),
            )

        rows = []
        for cand in candidates:
            cand_payload = json.dumps(
                {
                    "canonical_name": cand["canonical_name"],
                    "primary_isin": cand["primary_isin"],
                    "isins": cand["isins"],
                    "aliases": cand["aliases"],
                    "kind_label": cand["kind_label"],
                    "ts": 0,
                }
            )
            badge_cls = "mi-badge" if cand["kind"] == "same_isin_diff_name" else "mi-change-pill"
            rows.append(
                ui.tags.tr(
                    ui.tags.td(ui.span(str(cand["kind_label"]), class_=badge_cls)),
                    ui.tags.td(", ".join(str(n) for n in cand["names"])),
                    ui.tags.td(
                        ", ".join(str(i) for i in cand["isins"]),
                        style="font-family: monospace; font-size: 12px;",
                    ),
                    ui.tags.td(
                        ui.tags.button(
                            "Als Vorlage übernehmen",
                            type="button",
                            class_="btn btn-outline-primary btn-sm",
                            onclick=(
                                f"if(window.Shiny&&window.Shiny.setInputValue)"
                                f"{{var p={cand_payload};p.ts=Date.now();window.Shiny.setInputValue('use_mapping_candidate',p,{{priority:'event'}});}}"
                            ),
                        ),
                        style="text-align: right;",
                    ),
                )
            )

        return ui.div(
            ui.h4(
                f"Erkannte Abweichungen ({len(candidates)})",
                class_="mi-section-heading",
                style="margin-top: 18px;",
            ),
            ui.div(
                ui.tags.table(
                    ui.tags.thead(
                        ui.tags.tr(
                            ui.tags.th("Typ"),
                            ui.tags.th("Gefundene Namen"),
                            ui.tags.th("Gefundene ISINs"),
                            ui.tags.th("", style="text-align: right;"),
                        )
                    ),
                    ui.tags.tbody(*rows),
                    class_="table table-sm table-hover mi-rating-table",
                ),
                class_="mi-rating-table-wrap",
            ),
        )

    @output
    @render.ui
    def company_mappings_list() -> ui.Tag:
        _ = state.imports_version.get()
        entries = load_mappings()
        if not entries:
            return ui.p(
                "Noch keine Unternehmens-/ISIN-Mappings hinterlegt.",
                style="color: #5A687C; font-size: 13px; margin-top: 12px;",
            )

        rows = []
        for entry in entries:
            del_payload = json.dumps({"id": entry.id, "ts": 0})
            rows.append(
                ui.tags.tr(
                    ui.tags.td(ui.strong(entry.canonical_name)),
                    ui.tags.td(entry.primary_isin or "—", style="font-family: monospace; font-size: 12px;"),
                    ui.tags.td(", ".join(entry.isins) or "—", style="font-family: monospace; font-size: 12px;"),
                    ui.tags.td(", ".join(entry.aliases) or "—"),
                    ui.tags.td(entry.note or "—"),
                    ui.tags.td(
                        ui.tags.button(
                            "Löschen",
                            type="button",
                            class_="btn btn-outline-danger btn-sm",
                            onclick=(
                                f"if(window.Shiny&&window.Shiny.setInputValue)"
                                f"{{var p={del_payload};p.ts=Date.now();window.Shiny.setInputValue('delete_company_mapping',p,{{priority:'event'}});}}"
                            ),
                        ),
                        style="text-align: right;",
                    ),
                )
            )

        return ui.div(
            ui.h4(f"Aktive Mappings ({len(entries)})", class_="mi-section-heading", style="margin-top: 16px;"),
            ui.div(
                ui.tags.table(
                    ui.tags.thead(
                        ui.tags.tr(
                            ui.tags.th("Kanonischer Name"),
                            ui.tags.th("Primäre ISIN"),
                            ui.tags.th("Verknüpfte ISINs"),
                            ui.tags.th("Namens-Aliase"),
                            ui.tags.th("Notiz"),
                            ui.tags.th("", style="text-align: right;"),
                        )
                    ),
                    ui.tags.tbody(*rows),
                    class_="table table-sm table-hover mi-rating-table",
                ),
                class_="mi-rating-table-wrap",
            ),
        )

    @reactive.effect
    @reactive.event(input.save_author_mapping)
    async def _on_save_author_mapping() -> None:
        canon_name = str(input.author_map_canonical_name() or "").strip()
        if not canon_name:
            ui.notification_show("Bitte einen kanonischen Autorennamen angeben.", type="warning", duration=4)
            return
        aliases = [s.strip() for s in str(input.author_map_aliases() or "").split(",") if s.strip()]
        if not aliases:
            ui.notification_show("Bitte mindestens eine abweichende Schreibweise (Alias) angeben.", type="warning", duration=4)
            return
        note = str(input.author_map_note() or "").strip()

        try:
            await asyncio.to_thread(
                upsert_author_mapping,
                canonical_name=canon_name,
                aliases=aliases,
                note=note,
            )
            updated_rows = await asyncio.to_thread(reapply_author_mappings_in_index)
            ui.update_text("author_map_canonical_name", value="")
            ui.update_text("author_map_aliases", value="")
            ui.update_text("author_map_note", value="")
            state.imports_version.set(state.imports_version.get() + 1)
            ui.notification_show(
                f"Autoren-Mapping für «{canon_name}» gespeichert ({updated_rows} Blöcke aktualisiert).",
                type="message",
                duration=4,
            )
        except Exception as exc:
            logger.exception("Autoren-Mapping konnte nicht gespeichert werden")
            ui.notification_show(f"Fehler beim Speichern: {exc}", type="error", duration=5)

    @reactive.effect
    @reactive.event(input.delete_author_mapping)
    async def _on_delete_author_mapping() -> None:
        payload = input.delete_author_mapping()
        mapping_id = str(payload.get("id") or "") if isinstance(payload, dict) else str(payload or "")
        if not mapping_id:
            return
        try:
            removed = await asyncio.to_thread(delete_author_mapping, mapping_id)
            if removed:
                await asyncio.to_thread(reapply_author_mappings_in_index)
                state.imports_version.set(state.imports_version.get() + 1)
                ui.notification_show("Autoren-Mapping entfernt und Index aktualisiert.", type="message", duration=3)
        except Exception as exc:
            logger.exception("Autoren-Mapping konnte nicht gelöscht werden")
            ui.notification_show(f"Fehler beim Löschen: {exc}", type="error", duration=5)

    @reactive.effect
    @reactive.event(input.use_author_mapping_candidate)
    def _on_use_author_mapping_candidate() -> None:
        payload = input.use_author_mapping_candidate()
        if not isinstance(payload, dict):
            return
        ui.update_text("author_map_canonical_name", value=str(payload.get("canonical_name") or ""))
        ui.update_text("author_map_aliases", value=", ".join(payload.get("aliases") or []))
        ui.update_text("author_map_note", value=str(payload.get("kind_label") or ""))

    @output
    @render.ui
    def author_mapping_candidates_list() -> ui.Tag:
        _ = state.imports_version.get()
        candidates = find_author_mapping_candidates()
        if not candidates:
            return ui.div(
                ui.p(
                    "Keine verdächtigen Autoren-Abweichungen oder Typos im Index erkannt.",
                    style="color: #166534; font-size: 13px; margin-top: 12px;",
                )
            )

        rows = []
        for cand in candidates:
            cand_payload = json.dumps(cand)
            counts = cand.get("counts") or {}
            names_desc = ", ".join(
                f"{nm} ({counts.get(nm, 0)}×)" if nm in counts else str(nm)
                for nm in cand["names"]
            )
            rows.append(
                ui.tags.tr(
                    ui.tags.td(ui.span(str(cand["kind_label"]), class_="mi-badge")),
                    ui.tags.td(names_desc),
                    ui.tags.td(ui.strong(str(cand["canonical_name"]))),
                    ui.tags.td(
                        ui.tags.button(
                            "Als Vorlage übernehmen",
                            type="button",
                            class_="btn btn-outline-primary btn-sm",
                            onclick=(
                                f"if(window.Shiny&&window.Shiny.setInputValue)"
                                f"{{var p={cand_payload};p.ts=Date.now();window.Shiny.setInputValue('use_author_mapping_candidate',p,{{priority:'event'}});}}"
                            ),
                        ),
                        style="text-align: right;",
                    ),
                )
            )

        return ui.div(
            ui.h4(
                f"Erkannte Autoren-Abweichungen ({len(candidates)})",
                class_="mi-section-heading",
                style="margin-top: 18px;",
            ),
            ui.div(
                ui.tags.table(
                    ui.tags.thead(
                        ui.tags.tr(
                            ui.tags.th("Erkennung"),
                            ui.tags.th("Gefundene Schreibweisen"),
                            ui.tags.th("Vorschlag (Kanonisch)"),
                            ui.tags.th("", style="text-align: right;"),
                        )
                    ),
                    ui.tags.tbody(*rows),
                    class_="table table-sm table-hover mi-rating-table",
                ),
                class_="mi-rating-table-wrap",
            ),
        )

    @output
    @render.ui
    def author_mappings_list() -> ui.Tag:
        _ = state.imports_version.get()
        entries = load_author_mappings()
        if not entries:
            return ui.p(
                "Noch keine Autoren-Mappings hinterlegt.",
                style="color: #5A687C; font-size: 13px; margin-top: 12px;",
            )

        rows = []
        for entry in entries:
            del_payload = json.dumps({"id": entry.id, "ts": 0})
            rows.append(
                ui.tags.tr(
                    ui.tags.td(ui.strong(entry.canonical_name)),
                    ui.tags.td(", ".join(entry.aliases) or "—"),
                    ui.tags.td(entry.note or "—"),
                    ui.tags.td(
                        ui.tags.button(
                            "Löschen",
                            type="button",
                            class_="btn btn-outline-danger btn-sm",
                            onclick=(
                                f"if(window.Shiny&&window.Shiny.setInputValue)"
                                f"{{var p={del_payload};p.ts=Date.now();window.Shiny.setInputValue('delete_author_mapping',p,{{priority:'event'}});}}"
                            ),
                        ),
                        style="text-align: right;",
                    ),
                )
            )

        return ui.div(
            ui.h4(f"Aktive Autoren-Mappings ({len(entries)})", class_="mi-section-heading", style="margin-top: 16px;"),
            ui.div(
                ui.tags.table(
                    ui.tags.thead(
                        ui.tags.tr(
                            ui.tags.th("Kanonischer Autorenname"),
                            ui.tags.th("Zusammengeführte Schreibweisen / Typos"),
                            ui.tags.th("Notiz"),
                            ui.tags.th("", style="text-align: right;"),
                        )
                    ),
                    ui.tags.tbody(*rows),
                    class_="table table-sm table-hover mi-rating-table",
                ),
                class_="mi-rating-table-wrap",
            ),
        )
