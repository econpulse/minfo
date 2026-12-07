"""
LUKB-Morgeninfo — Separater Einstiegspunkt für das Teamleiter-Dashboard (Analysten-Evaluation).
Starten z. B. mit: shiny run analyst_app.py --port 8001
"""

from __future__ import annotations

import logging
from shiny import App, Inputs, Outputs, Session

from config import WWW_DIR
from server.analyst_handlers import register_analyst_handlers
from ui.analyst_dashboard import analyst_app_ui

logging.basicConfig(level=logging.INFO)


def server(input: Inputs, output: Outputs, session: Session) -> None:
    register_analyst_handlers(input, output, session)


app = App(analyst_app_ui, server, static_assets=WWW_DIR)
