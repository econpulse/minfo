"""UI-Komponente für PDF/ZIP Drag-and-Drop Bulk-Upload und gespeicherte Tagesimporte."""

from __future__ import annotations

from shiny import ui

from services.composer import list_available_dates


def upload_sidebar_ui() -> ui.Tag:
    return ui.tags.aside(
        ui.div(
            ui.h3("PDF-Importer (Einzel & Bulk)", class_="mi-panel-title"),
            ui.div(
                ui.div("📄", class_="mi-dropzone-icon"),
                ui.div("Morgeninfo-PDF(s) oder ZIP hier ablegen", class_="mi-dropzone-title"),
                ui.div(
                    "Drag & Drop (Einzel-PDF, Mehrfachauswahl oder .zip) oder klicken",
                    class_="mi-dropzone-hint",
                ),
                ui.div(
                    ui.input_file(
                        "pdf_upload",
                        "",
                        accept=[".pdf", ".zip"],
                        multiple=True,
                        button_label="Dateien wählen…",
                        placeholder="PDF(s) oder .zip wählen",
                        width="100%",
                    ),
                    class_="mi-hidden-file-input",
                ),
                id="pdf-dropzone",
                class_="mi-dropzone",
            ),
            class_="mi-panel",
        ),
        ui.div(
            ui.div(
                ui.h3("PDF zusammenstellen & Filter", class_="mi-panel-title", style="margin-bottom: 0;"),
                ui.tags.button(
                    "Zurücksetzen",
                    id="filter_reset_btn",
                    type="button",
                    title="Alle Filter zurücksetzen",
                    class_="mi-reset-link",
                ),
                class_="mi-panel-header-row",
            ),
            ui.div(
                ui.div(
                    ui.tags.label(
                        "Datum",
                        for_="filter_date_btn",
                        class_="control-label",
                    ),
                    ui.div(
                        ui.tags.button(
                            ui.span("Alle", id="filter_date_label"),
                            id="filter_date_btn",
                            type="button",
                            class_="form-select mi-cal-trigger",
                            aria_haspopup="dialog",
                            aria_expanded="false",
                        ),
                        ui.div(
                            id="filter_date_popover",
                            class_="mi-cal-popover",
                            role="dialog",
                            aria_label="Ausgabedatum wählen",
                            style="display: none;",
                            **{"data-init-dates": ",".join(list_available_dates(days=30))},
                        ),
                        ui.output_ui("calendar_dates_data"),
                        class_="mi-cal-wrapper",
                    ),
                    class_="form-group shiny-input-container",
                    style="width: 100%; min-width: 0;",
                ),
                ui.input_select(
                    "filter_days",
                    "Zeitraum",
                    choices={
                        "30": "Letzte 30 Tage",
                        "90": "Letzte 90 Tage",
                        "180": "Letzte 180 Tage",
                        "360": "Letzte 360 Tage",
                        "0": "Alle",
                    },
                    selected="30",
                    width="100%",
                ),
                style="display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 8px; margin-bottom: 8px;",
            ),
            ui.div(
                ui.input_selectize(
                    "filter_author",
                    "Autor",
                    choices={"__all__": "Alle", "__none__": "Ohne Autor"},
                    selected="__all__",
                    width="100%",
                    options={
                        "openOnFocus": True,
                        "selectOnTab": True,
                        "placeholder": "Autor suchen…",
                    },
                ),
                ui.input_selectize(
                    "filter_company",
                    "Unternehmen",
                    choices={"__all__": "Alle"},
                    selected="__all__",
                    width="100%",
                    options={
                        "openOnFocus": True,
                        "selectOnTab": True,
                        "placeholder": "Unternehmen suchen…",
                    },
                ),
                style="display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin-bottom: 8px;",
            ),
            ui.div(
                ui.tags.label(
                    "Stichwortsuche (AND, OR, \"Phrase\", -Ausschluss)",
                    for_="filter_keyword",
                    class_="control-label",
                    style="font-size: 12px; margin-bottom: 4px; display: block;",
                ),
                ui.div(
                    ui.tags.input(
                        id="filter_keyword",
                        type="text",
                        placeholder="Keyword (z. B. SNB, Fed OR EZB, \"Zins\")…",
                        class_="form-control form-control-sm",
                        style="padding-right: 26px;",
                        autocomplete="off",
                    ),
                    ui.tags.button(
                        "×",
                        id="filter_keyword_clear",
                        type="button",
                        title="Keyword löschen",
                        aria_label="Keyword löschen",
                        class_="mi-keyword-clear",
                    ),
                    style="position: relative;",
                ),
                style="margin-bottom: 10px;",
            ),
            ui.output_ui("saved_imports_list"),
            class_="mi-panel",
        ),
        ui.div(
            ui.h3("Backup & Wiederherstellung", class_="mi-panel-title"),
            ui.download_button(
                "download_backup_zip",
                "Backup exportieren (.zip)",
                class_="btn btn-outline-primary btn-sm w-100",
                style="margin-bottom: 10px;",
            ),
            ui.input_radio_buttons(
                "backup_import_mode",
                "Import-Modus",
                choices={
                    "merge": "Zusammenführen",
                    "replace": "Ersetzen",
                },
                selected="merge",
                inline=True,
            ),
            ui.input_file(
                "backup_zip_upload",
                "Backup wiederherstellen (.zip)",
                accept=[".zip"],
                multiple=False,
                button_label="ZIP wählen…",
                placeholder="Backup-.zip laden",
                width="100%",
            ),
            class_="mi-panel",
        ),
        class_="mi-sidebar",
    )
