"""Reaktiver Session-Zustand für LUKB-Morgeninfo."""

from __future__ import annotations

from shiny import reactive
from schemas.morgeninfo import MorgeninfoDocument


class SessionState:
    def __init__(self) -> None:
        self.current_doc: reactive.Value[MorgeninfoDocument | None] = reactive.Value(None)
        self.imports_version: reactive.Value[int] = reactive.Value(0)
        self.active_filter_value: reactive.Value[str] = reactive.Value("")
        self.active_keyword: reactive.Value[str] = reactive.Value("")
        self.is_filtered_mode: reactive.Value[bool] = reactive.Value(False)
        self.filter_total_count: reactive.Value[int] = reactive.Value(0)
        self.timeseries_version: reactive.Value[int] = reactive.Value(0)
