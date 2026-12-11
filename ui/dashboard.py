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
                    "Einlese-Resultate",
                    ui.div(
                        ui.navset_pill(
                            ui.nav_panel(
                                "Extrahierte Blöcke (Teil 2 & 3)",
                                ui.output_ui("extracted_blocks_view"),
                            ),
                            ui.nav_panel(
                                "JSON-Output",
                                ui.output_ui("raw_json_view"),
                            ),
                            id="ingest_results_subtabs",
                        ),
                        style="padding-top: 12px;",
                    ),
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
                                    width="155px",
                                    language="de",
                                    format="yyyy-mm-dd",
                                ),
                                ui.input_text(
                                    "rating_search",
                                    "Titel / ISIN / Analyst",
                                    placeholder="Name, ISIN oder Analyst…",
                                    width="210px",
                                ),
                                ui.input_select(
                                    "rating_change_window",
                                    "Wechsel-Filter",
                                    choices={
                                        "all": "Alle Titel",
                                        "any": "Alle mit Wechsel",
                                        "30": "Wechsel ≤ 30 Tage",
                                        "90": "Wechsel ≤ 90 Tage",
                                        "365": "Wechsel ≤ 365 Tage",
                                    },
                                    selected="all",
                                    width="175px",
                                ),
                                ui.input_select(
                                    "rating_view_mode",
                                    "Ansicht",
                                    choices={
                                        "snapshots": "Stand je Titel",
                                        "changes": "Letzte Wechsel",
                                    },
                                    selected="snapshots",
                                    width="160px",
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
                        ui.output_ui("ratings_kpi_view"),
                        ui.div(
                            ui.output_ui("ratings_master_view"),
                            ui.output_ui("ratings_detail_view"),
                            class_="mi-rating-grid",
                        ),
                        style="padding-top: 12px;",
                    ),
                ),
                ui.nav_panel(
                    "Admin",
                    ui.div(
                        ui.output_ui("analyst_gate_view"),
                        style="padding-top: 12px;",
                    ),
                ),
                ui.nav_panel(
                    "Mapping",
                    ui.div(
                        ui.navset_pill(
                            ui.nav_panel(
                                "Unternehmen & ISIN",
                                ui.div(
                                    ui.h4("Unternehmens- & ISIN-Mapping", class_="mi-section-heading"),
                                    ui.p(
                                        "Verknüpft unterschiedliche ISINs (z. B. nach Aktiensplit) oder historische "
                                        "Namensänderungen auf ein einheitliches Unternehmen für Ratings, Filter, Autoren-Vorschläge und Charts.",
                                        style="font-size: 13px; color: #5A687C; margin-bottom: 12px;",
                                    ),
                                    ui.div(
                                        ui.div(
                                            ui.input_text(
                                                "map_canonical_name",
                                                "Kanonischer Name *",
                                                placeholder="z. B. Holcim Ltd",
                                                width="100%",
                                            ),
                                            ui.input_text(
                                                "map_primary_isin",
                                                "Primäre ISIN",
                                                placeholder="z. B. CH0012214059",
                                                width="100%",
                                            ),
                                            class_="mi-map-row-2col",
                                        ),
                                        ui.div(
                                            ui.input_text(
                                                "map_isins",
                                                "Verknüpfte ISINs (kommagetrennt)",
                                                placeholder="z. B. CH0012214059, CH9999999999",
                                                width="100%",
                                            ),
                                            ui.input_text(
                                                "map_aliases",
                                                "Namens-Aliase (kommagetrennt)",
                                                placeholder="z. B. LafargeHolcim, Holcim AG",
                                                width="100%",
                                            ),
                                            ui.input_text(
                                                "map_note",
                                                "Notiz (optional)",
                                                placeholder="z. B. Aktiensplit / Umbenennung",
                                                width="100%",
                                            ),
                                            class_="mi-map-row-3col",
                                        ),
                                        ui.div(
                                            ui.input_action_button(
                                                "save_company_mapping",
                                                "Mapping speichern & Index aktualisieren",
                                                class_="btn btn-primary btn-sm",
                                            ),
                                            class_="mi-map-actions",
                                        ),
                                        class_="mi-map-card",
                                    ),
                                    ui.output_ui("mapping_candidates_list"),
                                    ui.output_ui("company_mappings_list"),
                                    style="padding-top: 12px;",
                                ),
                            ),
                            ui.nav_panel(
                                "Autoren (Typos & Schreibweisen)",
                                ui.div(
                                    ui.h4("Autoren-Mapping", class_="mi-section-heading"),
                                    ui.p(
                                        "Führt unterschiedliche Schreibweisen, Initialen-Varianten oder Typos bei Autorennamen "
                                        "auf einen gemeinsamen kanonischen Namen für Filter, Ratings und Analysten-Evaluation zusammen.",
                                        style="font-size: 13px; color: #5A687C; margin-bottom: 12px;",
                                    ),
                                    ui.div(
                                        ui.div(
                                            ui.input_text(
                                                "author_map_canonical_name",
                                                "Kanonischer Autorenname *",
                                                placeholder="z. B. Max Müller",
                                                width="100%",
                                            ),
                                            ui.input_text(
                                                "author_map_note",
                                                "Notiz (optional)",
                                                placeholder="z. B. Typo / Initialen-Variante",
                                                width="100%",
                                            ),
                                            class_="mi-map-row-2col",
                                        ),
                                        ui.input_text(
                                            "author_map_aliases",
                                            "Schreibweisen / Aliase (kommagetrennt) *",
                                            placeholder="z. B. M. Müller, Max Mueller, Max MülIer",
                                            width="100%",
                                        ),
                                        ui.div(
                                            ui.input_action_button(
                                                "save_author_mapping",
                                                "Autoren-Mapping speichern & Index aktualisieren",
                                                class_="btn btn-primary btn-sm",
                                            ),
                                            class_="mi-map-actions",
                                        ),
                                        class_="mi-map-card",
                                    ),
                                    ui.output_ui("author_mapping_candidates_list"),
                                    ui.output_ui("author_mappings_list"),
                                    style="padding-top: 12px;",
                                ),
                            ),
                            id="mapping_subtabs",
                        ),
                        style="padding-top: 12px;",
                    ),
                ),
                ui.nav_panel(
                    "Zeitreihen",
                    ui.div(
                        ui.h4("Zeitreihen-Parquet aktualisieren", class_="mi-section-heading"),
                        ui.p(
                            "Lädt eine neue Parquet-Datei mit der vollständigen Zeitreihen-Historie "
                            "(erwartete Spalten: isin oder ticker, date, value; optional name). "
                            "Der genaue Dateiname spielt keine Rolle — die neue Datei ersetzt die bisherige "
                            "Historie sofort und ohne Redeploy.",
                            style="font-size: 13px; color: #5A687C; margin-bottom: 12px;",
                        ),
                        ui.output_ui("timeseries_status_view"),
                        ui.div(
                            ui.input_file(
                                "timeseries_parquet_upload",
                                "Zeitreihen-Parquet hochladen (.parquet)",
                                accept=[".parquet"],
                                multiple=False,
                                button_label="Parquet wählen…",
                                placeholder="Beliebige .parquet-Datei laden",
                                width="380px",
                            ),
                            style="margin-top: 14px;",
                        ),
                        style="padding-top: 12px; max-width: 720px;",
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
