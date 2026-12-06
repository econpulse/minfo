"""UI-Komponente für das Dashboard (Template-Switch, PDF-Export, Typst-Vorschau & Blöcke)."""

from __future__ import annotations

from datetime import date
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
                ui.nav_panel(
                    "Ratings",
                    ui.div(
                        ui.div(
                            ui.div(
                                ui.input_date(
                                    "rating_as_of_date",
                                    "Stichtag",
                                    value=date.today().isoformat(),
                                    width="160px",
                                    language="de",
                                    format="yyyy-mm-dd",
                                ),
                                ui.input_selectize(
                                    "rating_selected_company",
                                    "Unternehmen (Kurschart)",
                                    choices={"__none__": "— Unternehmen wählen —"},
                                    selected="__none__",
                                    width="240px",
                                    options={"openOnFocus": True},
                                ),
                                ui.input_text(
                                    "rating_search",
                                    "Titel / ISIN / Rating",
                                    placeholder="z. B. Swiss Re, favorisiert…",
                                    width="200px",
                                ),
                                ui.div(
                                    ui.input_checkbox(
                                        "rating_only_changes",
                                        "Nur Rating-Wechsel",
                                        value=False,
                                    ),
                                    style="padding-top: 24px;",
                                ),
                                class_="mi-rating-controls",
                            ),
                            ui.div(
                                ui.download_button(
                                    "download_rating_snapshot_csv",
                                    "Snapshot (CSV)",
                                    class_="btn btn-primary btn-sm",
                                ),
                                ui.download_button(
                                    "download_rating_history_csv",
                                    "Historie (CSV)",
                                    class_="btn btn-outline-primary btn-sm",
                                ),
                                class_="mi-rating-exports",
                            ),
                            class_="mi-rating-toolbar",
                        ),
                        ui.output_ui("ratings_dashboard_view"),
                        style="padding-top: 12px;",
                    ),
                ),
                ui.nav_panel(
                    "Backup & Wiederherstellung",
                    ui.div(
                        ui.h4("Backup exportieren", class_="mi-section-heading"),
                        ui.p(
                            "Sichert alle importierten Ausgaben (JSON inkl. nachgetragener Autoren), "
                            "Makro-Charts und Unternehmens-Logos als ZIP-Archiv.",
                            style="font-size: 13px; color: #5A687C; margin-bottom: 10px;",
                        ),
                        ui.download_button(
                            "download_backup_zip",
                            "Backup exportieren (.zip)",
                            class_="btn btn-outline-primary btn-sm",
                            style="margin-bottom: 20px;",
                        ),
                        ui.h4("Backup wiederherstellen", class_="mi-section-heading"),
                        ui.p(
                            "Lädt ein zuvor exportiertes Backup-.zip und baut den SQLite-Suchindex automatisch neu auf.",
                            style="font-size: 13px; color: #5A687C; margin-bottom: 10px;",
                        ),
                        ui.input_radio_buttons(
                            "backup_import_mode",
                            "Import-Modus",
                            choices={
                                "merge": "Zusammenführen (bestehende behalten)",
                                "replace": "Ersetzen (Bestand überschreiben)",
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
                            width="360px",
                        ),
                        style="padding-top: 12px; max-width: 640px;",
                    ),
                ),
                id="main_tabs",
            ),
            class_="mi-panel",
        ),
        class_="mi-main",
    )
