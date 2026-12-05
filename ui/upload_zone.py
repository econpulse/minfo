"""UI-Komponente für PDF/ZIP Drag-and-Drop Bulk-Upload und gespeicherte Tagesimporte."""

from __future__ import annotations

from shiny import ui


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
            ui.h3("PDF zusammenstellen & Filter", class_="mi-panel-title"),
            ui.div(
                ui.input_select(
                    "filter_mode",
                    "Filter",
                    choices={
                        "date": "Datum",
                        "author": "Autor",
                        "company": "Unternehmen",
                        "keyword": "Schlagwort",
                    },
                    selected="date",
                    width="100%",
                ),
                ui.output_ui("filter_secondary_control"),
                style="display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin-bottom: 10px;",
            ),
            ui.panel_conditional(
                "input.filter_mode === 'author' || input.filter_mode === 'company'",
                ui.div(
                    ui.input_select(
                        "filter_sort",
                        "Sortierung",
                        choices={
                            "alpha_asc": "Alphabet (A–Z)",
                            "alpha_desc": "Alphabet (Z–A)",
                            "count_desc": "Kommentare (absteigend)",
                            "count_asc": "Kommentare (aufsteigend)",
                        },
                        selected="alpha_asc",
                        width="100%",
                    ),
                    style="margin-bottom: 8px;",
                ),
            ),
            ui.panel_conditional(
                "input.filter_mode !== 'date'",
                ui.div(
                    ui.tags.input(
                        id="filter_search",
                        type="search",
                        list="mi-filter-datalist",
                        placeholder="Suchen (z. B. SNB, Fed, Name, ISIN)…",
                        class_="form-control form-control-sm",
                        autocomplete="off",
                        oninput=(
                            "clearTimeout(window._miSearchTimer);"
                            "var v=this.value;"
                            "window._miSearchTimer=setTimeout(function(){"
                            "if(window.Shiny&&window.Shiny.setInputValue){window.Shiny.setInputValue('filter_search',v);}"
                            "},280);"
                        ),
                        onkeydown=(
                            "if(event.key==='Enter'){"
                            "clearTimeout(window._miSearchTimer);"
                            "if(window.Shiny&&window.Shiny.setInputValue){window.Shiny.setInputValue('filter_search',this.value,{priority:'event'});}"
                            "}"
                        ),
                    ),
                    ui.output_ui("filter_datalist_ui"),
                    style="margin-bottom: 10px;",
                ),
            ),
            ui.output_ui("saved_imports_list"),
            class_="mi-panel",
        ),
        class_="mi-sidebar",
    )
