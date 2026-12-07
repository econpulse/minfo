"""Server-Handler für das separate Analysten-Evaluations-Dashboard."""

from __future__ import annotations

import hmac
import json
import math
from typing import Any

from shiny import Inputs, Outputs, Session, reactive, render, ui

from config import get_analyst_dashboard_password
from services.analyst_evaluation import (
    build_analyst_evaluation_data,
    export_analyst_phases_csv,
    export_analyst_scorecard_csv,
    render_rating_performance_svg,
    render_rolling_changes_svg,
)
from services.rating_tracker import query_company_rating_observations, render_rating_phase_chart_svg
from ui.analyst_dashboard import analyst_dashboard_panel_ui


def _fmt_pct(val: float | None, *, signed: bool = True) -> str:
    if val is None or not math.isfinite(val):
        return "—"
    return f"{val:+.1f}%" if signed else f"{val:.1f}%"


def _fmt_num(val: float | None, decimals: int = 2) -> str:
    if val is None or not math.isfinite(val):
        return "—"
    return f"{val:.{decimals}f}"


def _num_sort(val: float | int | None) -> str:
    if val is None or not math.isfinite(float(val)):
        return ""
    return f"{float(val):.6f}"


def _rating_badge(rating: str) -> ui.Tag:
    low = (rating or "").strip().lower()
    if not low:
        return ui.span("ohne Rating", class_="mi-rating-badge")
    cls = "mi-rating-badge"
    if "favor" in low:
        cls += " is-fav"
    elif low == "gut":
        cls += " is-gut"
    elif low in ("neutral", "halten"):
        cls += " is-neutral"
    elif low in ("schwach", "unattraktiv", "reduzieren", "verkaufen"):
        cls += " is-weak"
    return ui.span(rating, class_=cls)


def _pct_span(val: float | None) -> ui.Tag:
    if val is None or not math.isfinite(val):
        return ui.span("—", style="color: #94A3B8;")
    color = "#15803D" if val >= 0 else "#B91C1C"
    return ui.span(f"{val:+.1f}%", style=f"font-weight: 600; color: {color};")


def register_analyst_handlers(
    input: Inputs,
    output: Outputs,
    session: Session,
    *,
    require_password: bool = False,
) -> None:
    unlocked = reactive.Value(not require_password)
    auth_error = reactive.Value("")
    selected_author = reactive.Value("")
    selected_company_key = reactive.Value("")

    @reactive.Effect
    @reactive.event(input.analyst_unlock_btn)
    def _on_unlock() -> None:
        entered = str(input.analyst_unlock_password() or "").strip()
        expected = get_analyst_dashboard_password()
        if expected and hmac.compare_digest(entered, expected):
            unlocked.set(True)
            auth_error.set("")
        else:
            auth_error.set("Passwort ist nicht korrekt.")

    @reactive.Effect
    @reactive.event(input.analyst_lock_btn)
    def _on_lock() -> None:
        if require_password:
            unlocked.set(False)
            auth_error.set("")

    @output
    @render.ui
    def analyst_gate_view() -> ui.Tag:
        if unlocked.get():
            return analyst_dashboard_panel_ui(show_lock_button=require_password)
        err = auth_error.get()
        return ui.div(
            ui.div(
                ui.h4("Geschützter Bereich — Teamleitung", class_="mi-section-heading"),
                ui.p(
                    "Bitte Passwort eingeben, um das Analysten-Evaluations-Dashboard freizuschalten.",
                    style="font-size: 13px; color: #5A687C; margin-bottom: 12px;",
                ),
                ui.input_password(
                    "analyst_unlock_password",
                    "Passwort",
                    placeholder="Passwort eingeben…",
                    width="100%",
                ),
                ui.div(err, style="color: #B91C1C; font-size: 12.5px; margin: 6px 0;")
                if err
                else ui.div(),
                ui.div(
                    ui.input_action_button(
                        "analyst_unlock_btn",
                        "Freischalten",
                        class_="btn btn-primary btn-sm",
                    ),
                    style="margin-top: 10px;",
                ),
                class_="mi-map-card",
                style="max-width: 420px; margin: 24px auto;",
            )
        )

    @reactive.Calc
    def eval_data() -> dict[str, Any]:
        if not unlocked.get():
            return {
                "as_of_date": "",
                "lookback_months": 0,
                "rolling_perf_months": 6,
                "scorecard": [],
                "team_medians": {"perf_by_rating": {}},
                "analyst_details": {},
                "quality": {"total_observations": 0, "missing_author_count": 0},
            }
        raw_dt = input.analyst_as_of_date()
        as_of = raw_dt.isoformat() if hasattr(raw_dt, "isoformat") else str(raw_dt or "").strip()
        try:
            lookback = int(input.analyst_lookback_months() or 0)
        except (TypeError, ValueError):
            lookback = 0
        try:
            rolling_m = int(input.analyst_rolling_months() or 6)
        except (TypeError, ValueError):
            rolling_m = 6
        return build_analyst_evaluation_data(
            as_of_date=as_of or None,
            lookback_months=lookback,
            rolling_perf_months=rolling_m,
        )

    @reactive.Effect
    @reactive.event(input.analyst_pick_author)
    def _on_pick_author() -> None:
        payload = input.analyst_pick_author()
        author = str(payload.get("author") if isinstance(payload, dict) else payload or "").strip()
        if author:
            selected_author.set(author)
            selected_company_key.set("")

    @reactive.Effect
    @reactive.event(input.analyst_pick_company)
    def _on_pick_company() -> None:
        payload = input.analyst_pick_company()
        comp_key = str(payload.get("key") if isinstance(payload, dict) else payload or "").strip()
        if comp_key:
            selected_company_key.set(comp_key)

    @reactive.Calc
    def filtered_scorecard() -> list[dict[str, Any]]:
        data = eval_data()
        q = (input.analyst_search() or "").strip().lower()
        rows = data["scorecard"]
        if not q:
            return rows
        return [r for r in rows if q in r["author"].lower()]

    @output
    @render.ui
    def analyst_team_kpi_view() -> ui.Tag:
        data = eval_data()
        scorecard = data["scorecard"]
        medians = data["team_medians"]
        quality = data["quality"]

        total_changes = sum(r["changes_count"] for r in scorecard)
        total_r12 = sum(r["changes_rolling_12m"] for r in scorecard)
        missing_authors = int(quality.get("missing_author_count") or 0)

        warn_banner = (
            ui.div(
                f"Hinweis zur Datenqualität: {missing_authors} Unternehmens-Kommentare haben noch keinen zugewiesenen Autor "
                "(im Haupt-Dashboard unter «Fehlende Autoren» nachtragbar) und bleiben hier unberücksichtigt.",
                class_="mi-analyst-warn",
            )
            if missing_authors > 0
            else ui.div()
        )

        return ui.div(
            warn_banner,
            ui.div(
                ui.div(
                    ui.div(str(len(scorecard)), class_="mi-kpi-val"),
                    ui.div("Analysten", class_="mi-kpi-lbl"),
                    class_="mi-kpi-card",
                ),
                ui.div(
                    ui.div(f"{total_changes} ({total_r12} roll. 12M)", class_="mi-kpi-val"),
                    ui.div("Rating-Wechsel Team", class_="mi-kpi-lbl"),
                    class_="mi-kpi-card",
                ),
                ui.div(
                    ui.div(_fmt_pct(medians.get("hit_rate_pct"), signed=False), class_="mi-kpi-val"),
                    ui.div("Team-Median Trefferquote", class_="mi-kpi-lbl"),
                    class_="mi-kpi-card",
                ),
                ui.div(
                    ui.div(_fmt_pct(medians.get("rating_spread_pct")), class_="mi-kpi-val"),
                    ui.div("Team-Median Rating-Spread", class_="mi-kpi-lbl"),
                    class_="mi-kpi-card",
                ),
                ui.div(
                    ui.div(_fmt_pct(medians.get("stale_90_pct"), signed=False), class_="mi-kpi-val"),
                    ui.div("Team-Median Stale >90T", class_="mi-kpi-lbl"),
                    class_="mi-kpi-card",
                ),
                class_="mi-kpi-grid",
            ),
        )

    @output
    @render.ui
    def analyst_scorecard_view() -> ui.Tag:
        rows = filtered_scorecard()
        if not rows:
            return ui.p(
                "Keine Analysten-Daten für den gewählten Zeitraum und Filter gefunden.",
                style="color: #5A687C; margin-top: 12px;",
            )

        with reactive.isolate():
            cur_author = selected_author.get()
        valid = {r["author"] for r in rows}
        if cur_author not in valid:
            cur_author = rows[0]["author"]

        tr_list = []
        for r in rows:
            pick_payload = json.dumps({"author": r["author"], "ts": 0})
            row_cls = "is-clickable is-selected-row" if r["author"] == cur_author else "is-clickable"
            sample_hint = f" (n={r['directional_sample_n']})" if r["directional_sample_n"] > 0 else ""
            tr_list.append(
                ui.tags.tr(
                    ui.tags.td(
                        ui.div(r["author"], style="font-weight: 600; color: #002855;"),
                        ui.div(
                            f"{r['observations_count']} Kommentare · {r['phases_count']} Phasen",
                            style="font-size: 11px; color: #64748B;",
                        ),
                        **{"data-sort": r["author"]},
                    ),
                    ui.tags.td(
                        f"{r['active_coverage_count']} / {r['coverage_count']}",
                        **{"data-sort": _num_sort(r["coverage_count"])},
                    ),
                    ui.tags.td(
                        ui.div(f"{r['changes_count']} ({r['upgrades_count']}↑ / {r['downgrades_count']}↓)"),
                        ui.div(
                            f"roll. 12M: {r['changes_rolling_12m']} · {r['changes_per_year']:.1f}/J",
                            style="font-size: 11px; color: #64748B;",
                        ),
                        **{"data-sort": _num_sort(r["changes_count"])},
                    ),
                    ui.tags.td(
                        _fmt_pct(r["churn_rate_12m_pct"], signed=False),
                        **{"data-sort": _num_sort(r["churn_rate_12m_pct"])},
                    ),
                    ui.tags.td(
                        _fmt_pct(r["flip_flop_rate_pct"], signed=False),
                        **{"data-sort": _num_sort(r["flip_flop_rate_pct"])},
                    ),
                    ui.tags.td(
                        f"{_fmt_pct(r['stale_90_pct'], signed=False)} ({r['stale_90_count']})"
                        if r["stale_90_pct"] is not None
                        else "—",
                        **{"data-sort": _num_sort(r["stale_90_pct"])},
                    ),
                    ui.tags.td(
                        f"{_fmt_pct(r['hit_rate_pct'], signed=False)}{sample_hint}",
                        **{"data-sort": _num_sort(r["hit_rate_pct"])},
                    ),
                    ui.tags.td(
                        _pct_span(r["rating_spread_pct"]),
                        **{"data-sort": _num_sort(r["rating_spread_pct"])},
                    ),
                    ui.tags.td(
                        _fmt_num(r["payoff_ratio"], 2),
                        **{"data-sort": _num_sort(r["payoff_ratio"])},
                    ),
                    ui.tags.td(
                        _fmt_num(r["rank_ic"], 2),
                        **{"data-sort": _num_sort(r["rank_ic"])},
                    ),
                    class_=row_cls,
                    title="Klicken für Analysten-Deep-Dive",
                    onclick=(
                        "var tbody=this.parentElement;"
                        "if(tbody){tbody.querySelectorAll('tr.is-selected-row').forEach(function(x){x.classList.remove('is-selected-row');});}"
                        "this.classList.add('is-selected-row');"
                        "if(window.Shiny&&window.Shiny.setInputValue)"
                        f"{{var p={pick_payload};p.ts=Date.now();window.Shiny.setInputValue('analyst_pick_author',p,{{priority:'event'}});}}"
                    ),
                )
            )

        return ui.div(
            ui.div(f"Team-Scorecard ({len(rows)} Analysten) — Zeile anklicken für Details", class_="mi-rating-panel-title"),
            ui.div(
                ui.tags.table(
                    ui.tags.thead(
                        ui.tags.tr(
                            ui.tags.th("Analyst", **{"data-sort-type": "text"}),
                            ui.tags.th("Coverage (Aktiv/Ges.)", **{"data-sort-type": "num"}),
                            ui.tags.th("Rating-Wechsel", **{"data-sort-type": "num"}),
                            ui.tags.th("Turnover 12M", **{"data-sort-type": "num"}),
                            ui.tags.th("Flip-Flop ≤90T", **{"data-sort-type": "num"}),
                            ui.tags.th("Stale >90T", **{"data-sort-type": "num"}),
                            ui.tags.th("Trefferquote", **{"data-sort-type": "num"}),
                            ui.tags.th("Rating-Spread", **{"data-sort-type": "num"}),
                            ui.tags.th("Payoff", **{"data-sort-type": "num"}),
                            ui.tags.th("Rank-IC", **{"data-sort-type": "num"}),
                        )
                    ),
                    ui.tags.tbody(*tr_list),
                    class_="table table-sm table-hover mi-rating-table mi-sortable-table",
                ),
                class_="mi-rating-table-wrap",
                style="max-height: 320px; margin-bottom: 16px;",
            ),
        )

    @output
    @render.ui
    def analyst_detail_view() -> ui.Tag:
        data = eval_data()
        rows = filtered_scorecard()
        if not rows:
            return ui.div()

        cur_author = selected_author.get()
        valid = {r["author"] for r in rows}
        if cur_author not in valid:
            cur_author = rows[0]["author"]

        detail = data["analyst_details"].get(cur_author)
        if not detail:
            return ui.div()

        summary = detail["summary"]
        phases = detail["phases"]
        events = detail["events"]
        rolling_m = data["rolling_perf_months"]

        svg_changes = render_rolling_changes_svg(detail["rolling_changes_series"], cur_author)
        svg_perf = render_rating_performance_svg(
            summary["perf_by_rating"],
            data["team_medians"]["perf_by_rating"],
            rolling_months=rolling_m,
        )

        # Phasen-Tabelle (inkl. unveränderter Coverage-Phasen)
        with reactive.isolate():
            cur_comp = selected_company_key.get()
        if not cur_comp and phases:
            cur_comp = phases[0]["company_key"]

        phase_rows = []
        for ph in phases:
            pick_comp = json.dumps({"key": ph["company_key"], "ts": 0})
            p_cls = "is-clickable is-selected-row" if ph["company_key"] == cur_comp else "is-clickable"
            phase_rows.append(
                ui.tags.tr(
                    ui.tags.td(
                        ui.div(ph["company_name"], style="font-weight: 600; color: #002855;"),
                        ui.div(ph["isin"] or "ohne ISIN", style="font-family: monospace; font-size: 11px; color: #64748B;"),
                        **{"data-sort": ph["company_name"]},
                    ),
                    ui.tags.td(
                        _rating_badge(ph["rating"]),
                        **{"data-sort": _num_sort(ph["rating_score"])},
                    ),
                    ui.tags.td(ph["trigger"], **{"data-sort": ph["trigger"]}),
                    ui.tags.td(
                        f"{ph['eval_start_date'].isoformat()} → {ph['eval_end_date'].isoformat()}",
                        ui.div(
                            f"{ph['duration_days']} T · {ph['observations_count']}× · {'Aktiv' if ph['is_active'] else 'Beendet'}",
                            style="font-size: 11px; color: #64748B;",
                        ),
                        **{"data-sort": ph["eval_start_date"].isoformat()},
                    ),
                    ui.tags.td(_pct_span(ph["phase_return_pct"]), **{"data-sort": _num_sort(ph["phase_return_pct"])}),
                    ui.tags.td(
                        _pct_span(ph["rolling_return_avg_pct"]),
                        ui.div(f"({ph['rolling_windows_count']} Fenster)", style="font-size: 11px; color: #64748B;")
                        if ph["rolling_windows_count"] > 0
                        else ui.div(),
                        **{"data-sort": _num_sort(ph["rolling_return_avg_pct"])},
                    ),
                    ui.tags.td(_pct_span(ph["max_drawdown_pct"]), **{"data-sort": _num_sort(ph["max_drawdown_pct"])}),
                    class_=p_cls,
                    title="Klicken für Kurschart mit Rating-Phasen",
                    onclick=(
                        "var tbody=this.parentElement;"
                        "if(tbody){tbody.querySelectorAll('tr.is-selected-row').forEach(function(x){x.classList.remove('is-selected-row');});}"
                        "this.classList.add('is-selected-row');"
                        "if(window.Shiny&&window.Shiny.setInputValue)"
                        f"{{var p={pick_comp};p.ts=Date.now();window.Shiny.setInputValue('analyst_pick_company',p,{{priority:'event'}});}}"
                    ),
                )
            )

        event_rows = []
        for ev in events:
            pick_comp = json.dumps({"key": ev["company_key"], "ts": 0})
            event_rows.append(
                ui.tags.tr(
                    ui.tags.td(ev["event_date"].isoformat(), **{"data-sort": ev["event_date"].isoformat()}),
                    ui.tags.td(
                        ui.div(ev["company_name"], style="font-weight: 600; color: #002855;"),
                        ui.div(ev["isin"] or "ohne ISIN", style="font-family: monospace; font-size: 11px; color: #64748B;"),
                        **{"data-sort": ev["company_name"]},
                    ),
                    ui.tags.td(
                        f"{ev['from_rating']} → {ev['to_rating']}",
                        **{"data-sort": f"{ev['from_rating']} -> {ev['to_rating']}"},
                    ),
                    ui.tags.td(ev["direction"], **{"data-sort": ev["direction"]}),
                    ui.tags.td(_pct_span(ev["return_1m_pct"]), **{"data-sort": _num_sort(ev["return_1m_pct"])}),
                    ui.tags.td(_pct_span(ev["return_3m_pct"]), **{"data-sort": _num_sort(ev["return_3m_pct"])}),
                    ui.tags.td(_pct_span(ev["return_6m_pct"]), **{"data-sort": _num_sort(ev["return_6m_pct"])}),
                    ui.tags.td(_pct_span(ev["return_12m_pct"]), **{"data-sort": _num_sort(ev["return_12m_pct"])}),
                    ui.tags.td(_pct_span(ev["return_since_change_pct"]), **{"data-sort": _num_sort(ev["return_since_change_pct"])}),
                    class_="is-clickable",
                    title="Klicken für Kurschart",
                    onclick=(
                        "var tbody=this.parentElement;"
                        "if(tbody){tbody.querySelectorAll('tr.is-selected-row').forEach(function(x){x.classList.remove('is-selected-row');});}"
                        "this.classList.add('is-selected-row');"
                        "if(window.Shiny&&window.Shiny.setInputValue)"
                        f"{{var p={pick_comp};p.ts=Date.now();window.Shiny.setInputValue('analyst_pick_company',p,{{priority:'event'}});}}"
                    ),
                )
            )

        return ui.div(
            ui.div(f"Deep-Dive: {cur_author}", class_="mi-rating-panel-title"),
            ui.div(
                ui.div(
                    ui.div(str(summary["changes_rolling_12m"]), class_="mi-kpi-val"),
                    ui.div("Wechsel (roll. 12M)", class_="mi-kpi-lbl"),
                    class_="mi-kpi-card",
                ),
                ui.div(
                    ui.div(_pct_span(summary["avg_upgrade_return_pct"]), class_="mi-kpi-val"),
                    ui.div("Ø Upgrade-Rendite", class_="mi-kpi-lbl"),
                    class_="mi-kpi-card",
                ),
                ui.div(
                    ui.div(_pct_span(summary["avg_downgrade_return_pct"]), class_="mi-kpi-val"),
                    ui.div("Ø Downgrade-Rendite", class_="mi-kpi-lbl"),
                    class_="mi-kpi-card",
                ),
                ui.div(
                    ui.div(_pct_span(summary["avg_fav_drawdown_pct"]), class_="mi-kpi-val"),
                    ui.div("Ø Max DD (favorisiert)", class_="mi-kpi-lbl"),
                    class_="mi-kpi-card",
                ),
                class_="mi-kpi-grid",
            ),
            ui.div(
                ui.div(ui.HTML(svg_changes), class_="mi-rating-chart-card"),
                ui.div(ui.HTML(svg_perf), class_="mi-rating-chart-card"),
                class_="mi-analyst-charts-grid",
            ),
            ui.navset_tab(
                ui.nav_panel(
                    f"Rating-Phasen ({len(phases)})",
                    ui.div(
                        ui.tags.table(
                            ui.tags.thead(
                                ui.tags.tr(
                                    ui.tags.th("Titel", **{"data-sort-type": "text"}),
                                    ui.tags.th("Rating", **{"data-sort-type": "num"}),
                                    ui.tags.th("Auslöser", **{"data-sort-type": "text"}),
                                    ui.tags.th("Zeitraum", **{"data-sort-type": "text"}),
                                    ui.tags.th("Phasen-Rendite", **{"data-sort-type": "num"}),
                                    ui.tags.th(f"Ø Roll. {rolling_m}M", **{"data-sort-type": "num"}),
                                    ui.tags.th("Max Drawdown", **{"data-sort-type": "num"}),
                                )
                            ),
                            ui.tags.tbody(*phase_rows),
                            class_="table table-sm table-hover mi-rating-table mi-sortable-table",
                        ),
                        class_="mi-rating-table-wrap",
                        style="margin-top: 8px; max-height: 320px;",
                    ),
                ),
                ui.nav_panel(
                    f"Rating-Wechsel ({len(events)})",
                    ui.div(
                        ui.tags.table(
                            ui.tags.thead(
                                ui.tags.tr(
                                    ui.tags.th("Datum", **{"data-sort-type": "text"}),
                                    ui.tags.th("Titel", **{"data-sort-type": "text"}),
                                    ui.tags.th("Wechsel", **{"data-sort-type": "text"}),
                                    ui.tags.th("Richtung", **{"data-sort-type": "text"}),
                                    ui.tags.th("+1M", **{"data-sort-type": "num"}),
                                    ui.tags.th("+3M", **{"data-sort-type": "num"}),
                                    ui.tags.th("+6M", **{"data-sort-type": "num"}),
                                    ui.tags.th("+12M", **{"data-sort-type": "num"}),
                                    ui.tags.th("Seit Wechsel", **{"data-sort-type": "num"}),
                                )
                            ),
                            ui.tags.tbody(*event_rows)
                            if event_rows
                            else ui.tags.tbody(
                                ui.tags.tr(
                                    ui.tags.td(
                                        "Keine Rating-Wechsel im gewählten Zeitraum.",
                                        colspan="9",
                                        style="color: #64748B; text-align: center; padding: 14px;",
                                    )
                                )
                            ),
                            class_="table table-sm table-hover mi-rating-table mi-sortable-table",
                        ),
                        class_="mi-rating-table-wrap",
                        style="margin-top: 8px; max-height: 320px;",
                    ),
                ),
            ),
            ui.output_ui("analyst_company_chart_view"),
        )

    @output
    @render.ui
    def analyst_company_chart_view() -> ui.Tag:
        data = eval_data()
        rows = filtered_scorecard()
        if not rows:
            return ui.div()
        cur_author = selected_author.get()
        valid = {r["author"] for r in rows}
        if cur_author not in valid:
            cur_author = rows[0]["author"]
        detail = data["analyst_details"].get(cur_author)
        if not detail:
            return ui.div()
        phases = detail["phases"]
        events = detail["events"]
        cur_comp = selected_company_key.get()
        valid_comps = {p["company_key"] for p in phases} | {e["company_key"] for e in events}
        if cur_comp not in valid_comps:
            cur_comp = phases[0]["company_key"] if phases else (events[0]["company_key"] if events else "")
        return _build_company_chart_card(cur_comp, phases, data["as_of_date"])

    @render.download(filename=lambda: f"analysten_scorecard_{eval_data()['as_of_date']}.csv")
    def download_analyst_scorecard_csv():
        yield export_analyst_scorecard_csv(eval_data())

    @render.download(filename=lambda: f"analysten_phasen_{eval_data()['as_of_date']}.csv")
    def download_analyst_phases_csv():
        yield export_analyst_phases_csv(eval_data())


def _build_company_chart_card(
    company_key: str,
    phases: list[dict[str, Any]],
    as_of_date: str,
) -> ui.Tag:
    if not company_key:
        return ui.div()
    match = next((p for p in phases if p["company_key"] == company_key), None)
    if not match:
        return ui.div()

    all_obs = query_company_rating_observations(as_of_date=as_of_date)
    comp_obs = [o for o in all_obs if o["company_key"] == company_key]
    svg = render_rating_phase_chart_svg(
        match["isin"],
        match["company_name"],
        comp_obs,
        as_of_date=as_of_date,
    )
    if svg:
        return ui.div(
            ui.div(
                ui.span(
                    f"Kursverlauf & Rating-Phasen: {match['company_name']}",
                    style="font-weight: 600; color: #002855; font-size: 13px;",
                ),
                class_="mi-rating-chart-header",
            ),
            ui.HTML(svg),
            class_="mi-rating-chart-card",
            style="margin-top: 14px;",
        )
    return ui.div(
        f"Für {match['company_name']} ({match['isin'] or 'ohne ISIN'}) liegen zu wenige Kursdaten in ts_db vor.",
        style="font-size: 12.5px; color: #64748B; margin-top: 12px;",
    )
