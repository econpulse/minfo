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
                    "filter_date",
                    "Datum",
                    choices={"__all__": "Alle"},
                    selected="__all__",
                    width="100%",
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
                style="display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin-bottom: 8px;",
            ),
            ui.div(
                ui.input_selectize(
                    "filter_author",
                    "Autor",
                    choices={"__all__": "Alle", "__none__": "Ohne Autor"},
                    selected="__all__",
                    width="100%",
                    options={"openOnFocus": True, "selectOnTab": True},
                ),
                ui.input_selectize(
                    "filter_company",
                    "Unternehmen",
                    choices={"__all__": "Alle"},
                    selected="__all__",
                    width="100%",
                    options={"openOnFocus": True, "selectOnTab": True},
                ),
                style="display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin-bottom: 8px;",
            ),
            ui.div(
                ui.div(
                    ui.tags.input(
                        id="filter_keyword",
                        type="text",
                        list="mi-keyword-datalist",
                        placeholder="Keyword (z. B. SNB, Fed, Zins)…",
                        class_="form-control form-control-sm",
                        style="padding-right: 26px;",
                        autocomplete="off",
                        oninput=(
                            "clearTimeout(window._miSearchTimer);"
                            "var v=this.value;"
                            "var clr=document.getElementById('filter_keyword_clear');"
                            "if(clr){clr.style.display=v?'flex':'none';}"
                            "window._miSearchTimer=setTimeout(function(){"
                            "if(window.Shiny&&window.Shiny.setInputValue){window.Shiny.setInputValue('filter_keyword',v);}"
                            "},280);"
                        ),
                        onkeydown=(
                            "if(event.key==='Enter'){"
                            "clearTimeout(window._miSearchTimer);"
                            "if(window.Shiny&&window.Shiny.setInputValue){window.Shiny.setInputValue('filter_keyword',this.value,{priority:'event'});}"
                            "}else if(event.key==='Escape'){"
                            "clearTimeout(window._miSearchTimer);"
                            "this.value='';"
                            "var clr=document.getElementById('filter_keyword_clear');"
                            "if(clr){clr.style.display='none';}"
                            "if(window.Shiny&&window.Shiny.setInputValue){window.Shiny.setInputValue('filter_keyword','',{priority:'event'});}"
                            "}"
                        ),
                    ),
                    ui.tags.button(
                        "×",
                        id="filter_keyword_clear",
                        type="button",
                        title="Keyword löschen",
                        aria_label="Keyword löschen",
                        style=(
                            "display: none; position: absolute; right: 6px; top: 50%; transform: translateY(-50%); "
                            "border: none; background: transparent; color: #5A687C; font-size: 16px; "
                            "line-height: 1; padding: 0 4px; cursor: pointer; align-items: center; justify-content: center;"
                        ),
                        onclick=(
                            "clearTimeout(window._miSearchTimer);"
                            "var inp=document.getElementById('filter_keyword');"
                            "if(inp){inp.value='';inp.focus();}"
                            "this.style.display='none';"
                            "if(window.Shiny&&window.Shiny.setInputValue){window.Shiny.setInputValue('filter_keyword','',{priority:'event'});}"
                        ),
                    ),
                    style="position: relative;",
                ),
                ui.tags.datalist(
                    *[
                        ui.tags.option(value=kw)
                        for kw in ("SNB", "Fed", "EZB", "Zins", "Inflation", "KI", "Aktienrückkauf", "Dividende")
                    ],
                    id="mi-keyword-datalist",
                ),
                ui.tags.script(
                    "document.addEventListener('shiny:connected', function(){"
                    "var el=document.getElementById('filter_keyword');"
                    "if(window.Shiny&&window.Shiny.setInputValue){window.Shiny.setInputValue('filter_keyword', el?el.value:'');}"
                    "});"
                ),
                style="margin-bottom: 10px;",
            ),
            ui.output_ui("saved_imports_list"),
            class_="mi-panel",
        ),
        class_="mi-sidebar",
    )
