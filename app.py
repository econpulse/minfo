"""
LUKB-Morgeninfo — Shiny for Python Einstiegspunkt.
"""

from __future__ import annotations

import logging
from shiny import App, Inputs, Outputs, Session

from config import WWW_DIR
from server import SessionState, register_import_handlers
from ui import app_ui

logging.basicConfig(level=logging.INFO)


def server(input: Inputs, output: Outputs, session: Session) -> None:
    state = SessionState()
    register_import_handlers(input, output, session, state)


app = App(app_ui, server, static_assets=WWW_DIR)
