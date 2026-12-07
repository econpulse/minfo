"""Dashboard-UI für die Teamleitung (Analysten-Evaluation) — wiederverwendbar als Tab oder eigene App."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from shiny import ui

from config import WWW_DIR


def _asset_url(rel_path: str) -> str:
    p = Path(WWW_DIR) / rel_path
    try:
        ver = int(p.stat().st_mtime)
    except OSError:
        ver = 1
    return f"{rel_path}?v={ver}"


def analyst_dashboard_panel_ui(*, show_lock_button: bool = False) -> ui.Tag:
    """Inhalts-Panel des Analysten-Evaluations-Dashboards (Steuerleiste, KPIs, Scorecard, Deep-Dive)."""
    export_buttons: list[ui.Tag] = [
        ui.download_button(
            "download_analyst_scorecard_csv",
            "Scorecard (CSV)",
            class_="btn btn-primary btn-sm",
        ),
        ui.download_button(
            "download_analyst_phases_csv",
            "Phasen (CSV)",
            class_="btn btn-outline-primary btn-sm",
        ),
    ]
    if show_lock_button:
        export_buttons.append(
            ui.input_action_button(
                "analyst_lock_btn",
                "Sperren",
                class_="btn btn-outline-secondary btn-sm",
            )
        )

    return ui.div(
        ui.div(
            ui.div(
                ui.input_date(
                    "analyst_as_of_date",
                    "Stichtag",
                    value=date.today().isoformat(),
                    width="150px",
                    language="de",
                    format="yyyy-mm-dd",
                ),
                ui.input_select(
                    "analyst_lookback_months",
                    "Analysezeitraum",
                    choices={
                        "0": "Gesamte Historie",
                        "12": "Letzte 12 Monate",
                        "24": "Letzte 24 Monate",
                        "36": "Letzte 36 Monate",
                        "60": "Letzte 60 Monate",
                    },
                    selected="0",
                    width="180px",
                ),
                ui.input_select(
                    "analyst_rolling_months",
                    "Roll. Performance-Fenster",
                    choices={
                        "3": "Rollierend 3M",
                        "6": "Rollierend 6M",
                        "12": "Rollierend 12M",
                    },
                    selected="6",
                    width="175px",
                ),
                ui.input_text(
                    "analyst_search",
                    "Analyst suchen",
                    placeholder="Name…",
                    width="200px",
                ),
                class_="mi-rating-controls",
            ),
            ui.div(*export_buttons, class_="mi-rating-exports"),
            class_="mi-rating-toolbar",
        ),
        ui.output_ui("analyst_team_kpi_view"),
        ui.output_ui("analyst_scorecard_view"),
        ui.output_ui("analyst_detail_view"),
    )


def analyst_app_ui_factory() -> ui.Tag:
    return ui.page_fluid(
        ui.tags.head(
            ui.tags.title("LUKB-Morgeninfo — Analysten-Evaluation"),
            ui.tags.link(rel="stylesheet", href=_asset_url("css/app.css")),
            ui.tags.script(src=_asset_url("js/table_sort.js")),
        ),
        ui.tags.header(
            ui.div(
                ui.tags.img(src="img/LUKB-Logo.svg", alt="LUKB", class_="mi-brand-logo"),
                ui.span("Analysten-Evaluation", class_="mi-brand-title"),
                ui.span("Teamleitung · Ratings & Performance", class_="mi-brand-badge"),
                class_="mi-brand",
            ),
            class_="mi-topbar",
        ),
        ui.tags.main(
            ui.div(analyst_dashboard_panel_ui(show_lock_button=False), class_="mi-panel"),
            class_="mi-analyst-main",
        ),
        padding="0",
    )


analyst_app_ui = analyst_app_ui_factory()
