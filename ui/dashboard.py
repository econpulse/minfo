"""UI-Komponente für das Dashboard (Template-Switch, PDF-Export, Typst-Vorschau & Blöcke)."""

from __future__ import annotations

from shiny import ui

from services.renderer import DEFAULT_TEMPLATE_ID, list_available_templates


def dashboard_ui() -> ui.Tag:
    template_choices = {t["id"]: t["name"] for t in list_available_templates()}

    return ui.tags.main(
        ui.div(
            ui.div(
                ui.output_ui("document_summary_header"),
                ui.div(
                    ui.div(
                        ui.input_select(
                            "selected_template_id",
                            None,
                            choices=template_choices,
                            selected=DEFAULT_TEMPLATE_ID,
                            width="240px",
                        ),
                        class_="mi-template-select",
                    ),
                    ui.div(
                        ui.input_select(
                            "chart_months",
                            None,
                            choices={
                                "12": "Kurschart 12M",
                                "6": "Kurschart 6M",
                                "24": "Kurschart 24M",
                                "0": "Ohne Kurschart",
                            },
                            selected="12",
                            width="150px",
                        ),
                        class_="mi-template-select",
                    ),
                    ui.download_button(
                        "download_typst_pdf",
                        "PDF exportieren",
                        class_="btn btn-primary btn-sm",
                    ),
                    ui.download_button(
                        "download_json",
                        "JSON",
                        class_="btn btn-outline-secondary btn-sm",
                    ),
                    class_="mi-summary-actions",
                ),
                class_="mi-summary-bar",
            ),
            class_="mi-panel",
        ),
        ui.div(
            ui.navset_tab(
                ui.nav_panel(
                    "Typst-Vorschau (PDF)",
                    ui.output_ui("typst_preview_view"),
                ),
                ui.nav_panel(
                    "Extrahierte Blöcke (Teil 2 & 3)",
                    ui.output_ui("extracted_blocks_view"),
                ),
                ui.nav_panel(
                    "JSON-Output",
                    ui.output_ui("raw_json_view"),
                ),
                ui.nav_panel(
                    "Fehlende Autoren",
                    ui.output_ui("missing_authors_view"),
                ),
                id="main_tabs",
            ),
            class_="mi-panel",
        ),
        class_="mi-main",
    )
