"""Haupt-Layout der Shiny-Applikation LUKB-Morgeninfo."""

from __future__ import annotations

from shiny import ui

from ui.dashboard import dashboard_ui
from ui.upload_zone import upload_sidebar_ui


def app_ui_factory() -> ui.Tag:
    return ui.page_fluid(
        ui.tags.head(
            ui.tags.title("LUKB-Morgeninfo — PDF-Importer & Dashboard"),
            ui.tags.link(rel="stylesheet", href="css/app.css"),
            ui.tags.script(src="js/dropzone.js"),
        ),
        ui.tags.header(
            ui.div(
                ui.tags.img(src="img/LUKB-Logo.svg", alt="LUKB", class_="mi-brand-logo"),
                ui.span("Morgeninfo", class_="mi-brand-title"),
                ui.span("Phase 1 · PDF-Importer & JSON", class_="mi-brand-badge"),
                class_="mi-brand",
            ),
            class_="mi-topbar",
        ),
        ui.div(
            upload_sidebar_ui(),
            dashboard_ui(),
            class_="mi-shell",
        ),
        padding="0",
    )


app_ui = app_ui_factory()
