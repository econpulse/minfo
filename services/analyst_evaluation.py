"""
Analysten-Evaluations-Service für LUKB-Morgeninfo.

Berechnet KPIs, Ratingänderungs-Häufigkeiten (jährlich & rollierend 12M),
Event-Performance seit Ratingänderung sowie rollierende Performance unter
gleichem Rating auf Basis von `blocks_meta` und `ts_db`.
"""

from __future__ import annotations

import calendar
import csv
import html
import io
import math
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Sequence

from database.repository import parse_flexible_date, query_timeseries_data, subtract_months
from services.company_mapping import get_linked_isins
from services.rating_tracker import _rating_phase_palette, query_company_rating_observations

RATING_ORDER: tuple[str, ...] = ("favorisiert", "gut", "neutral", "schwach")


def add_months(ref_date: date, months: int) -> date:
    """Addiert `months` Monate zu `ref_date` mit Monatsende-Clamping."""
    if months <= 0:
        return ref_date
    total_months = ref_date.year * 12 + (ref_date.month - 1) + months
    year = total_months // 12
    month = (total_months % 12) + 1
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(ref_date.day, last_day))


def normalize_rating(rating: str) -> tuple[str, int | None]:
    """
    Normalisiert ein LUKB-Rating auf `(kanonisches_label, numerischer_score)`.
    Score: favorisiert=+2, gut=+1, neutral/halten=0, schwach/unattraktiv/reduzieren/verkaufen=-1.
    """
    raw = (rating or "").strip()
    low = raw.lower()
    if not low:
        return "", None
    if "favor" in low:
        return "favorisiert", 2
    if low == "gut":
        return "gut", 1
    if low in ("neutral", "halten"):
        return "neutral", 0
    if low in ("schwach", "unattraktiv", "reduzieren", "verkaufen"):
        return "schwach", -1
    return raw, None


def _median(values: Sequence[float]) -> float | None:
    clean = sorted(v for v in values if v is not None and math.isfinite(v))
    if not clean:
        return None
    n = len(clean)
    mid = n // 2
    if n % 2 == 1:
        return clean[mid]
    return (clean[mid - 1] + clean[mid]) / 2.0


def _mean(values: Sequence[float]) -> float | None:
    clean = [v for v in values if v is not None and math.isfinite(v)]
    if not clean:
        return None
    return sum(clean) / len(clean)


def _spearman_rank_ic(scores: Sequence[float], returns: Sequence[float]) -> float | None:
    """Berechnet die Spearman-Rangkorrelation ohne externe Statistik-Bibliothek."""
    pairs = [
        (float(s), float(r))
        for s, r in zip(scores, returns)
        if s is not None and r is not None and math.isfinite(s) and math.isfinite(r)
    ]
    n = len(pairs)
    if n < 5:
        return None

    def _ranks(vals: list[float]) -> list[float]:
        indexed = sorted(enumerate(vals), key=lambda x: x[1])
        ranks = [0.0] * n
        i = 0
        while i < n:
            j = i
            while j + 1 < n and indexed[j + 1][1] == indexed[i][1]:
                j += 1
            avg_rank = (i + j) / 2.0 + 1.0
            for k in range(i, j + 1):
                ranks[indexed[k][0]] = avg_rank
            i = j + 1
        return ranks

    rx = _ranks([p[0] for p in pairs])
    ry = _ranks([p[1] for p in pairs])
    mx = sum(rx) / n
    my = sum(ry) / n
    num = sum((x - mx) * (y - my) for x, y in zip(rx, ry))
    den_x = math.sqrt(sum((x - mx) ** 2 for x in rx))
    den_y = math.sqrt(sum((y - my) ** 2 for y in ry))
    if den_x <= 1e-12 or den_y <= 1e-12:
        return None
    return num / (den_x * den_y)


def _lookup_price_near(
    dates: Sequence[date],
    values: Sequence[float],
    target_dt: date,
    *,
    prefer: str = "forward",
    max_days: int = 5,
) -> tuple[date, float] | None:
    """
    Sucht den nächstgelegenen Kursdatenpunkt um `target_dt` innerhalb `max_days` Kalendertagen.
    `prefer="forward"` bevorzugt `>= target_dt` (Startdatum), `prefer="backward"` bevorzugt `<= target_dt` (Enddatum).
    """
    if not dates:
        return None
    if prefer == "forward":
        idx = bisect_left(dates, target_dt)
        if idx < len(dates) and (dates[idx] - target_dt).days <= max_days:
            return dates[idx], values[idx]
        if idx > 0 and (target_dt - dates[idx - 1]).days <= max_days:
            return dates[idx - 1], values[idx - 1]
    else:
        idx = bisect_right(dates, target_dt) - 1
        if idx >= 0 and (target_dt - dates[idx]).days <= max_days:
            return dates[idx], values[idx]
        if idx + 1 < len(dates) and (dates[idx + 1] - target_dt).days <= max_days:
            return dates[idx + 1], values[idx + 1]
    return None


def _compute_return_pct(
    dates: Sequence[date],
    values: Sequence[float],
    start_dt: date,
    end_dt: date,
) -> float | None:
    if end_dt <= start_dt or len(dates) < 2:
        return None
    p0 = _lookup_price_near(dates, values, start_dt, prefer="forward")
    p1 = _lookup_price_near(dates, values, end_dt, prefer="backward")
    if p0 is None or p1 is None or p1[0] <= p0[0] or abs(p0[1]) <= 1e-12:
        return None
    return ((p1[1] - p0[1]) / abs(p0[1])) * 100.0


def _compute_max_drawdown_pct(
    dates: Sequence[date],
    values: Sequence[float],
    start_dt: date,
    end_dt: date,
) -> float | None:
    if end_dt <= start_dt or len(dates) < 2:
        return None
    i0 = bisect_left(dates, start_dt)
    i1 = bisect_right(dates, end_dt)
    window_vals = values[i0:i1]
    if len(window_vals) < 2:
        return None
    peak = window_vals[0]
    max_dd = 0.0
    for v in window_vals[1:]:
        if v > peak:
            peak = v
        elif peak > 1e-12:
            dd = ((v - peak) / peak) * 100.0
            if dd < max_dd:
                max_dd = dd
    return max_dd


def _load_merged_timeseries_by_company(
    companies: Sequence[tuple[str, str, str]],
    *,
    start_date: date,
    end_date: date,
    timeseries_override: dict[str, Sequence[tuple[date, float]]] | None = None,
) -> dict[str, tuple[list[date], list[float]]]:
    """
    Lädt Kurszeitreihen batchweise für alle `(company_key, isin, company_name)`-Tupel.
    Gibt `{company_key: (sorted_dates, sorted_values)}` zurück.
    """
    linked_map: dict[str, list[str]] = {}
    all_symbols: list[str] = []
    seen_sym: set[str] = set()

    for comp_key, isin, comp_name in companies:
        if comp_key in linked_map:
            continue
        clean_isin = (isin or "").strip().upper()
        syms = get_linked_isins(clean_isin, comp_name) if clean_isin else []
        if not syms and clean_isin:
            syms = [clean_isin]
        linked_map[comp_key] = syms
        for s in syms:
            if s and s not in seen_sym:
                seen_sym.add(s)
                all_symbols.append(s)

    if timeseries_override is not None:
        raw_ts: dict[str, dict[str, Any]] = {
            k.strip().upper(): {"points": list(v)} for k, v in timeseries_override.items()
        }
    elif all_symbols:
        raw_ts = query_timeseries_data(all_symbols, start_date=start_date, end_date=end_date)
    else:
        raw_ts = {}

    out: dict[str, tuple[list[date], list[float]]] = {}
    for comp_key, syms in linked_map.items():
        merged: dict[date, float] = {}
        for sym in reversed(syms):
            for d, v in raw_ts.get(sym, {}).get("points", []):
                if isinstance(d, date) and math.isfinite(float(v)):
                    merged[d] = float(v)
        if merged:
            pts = sorted(merged.items(), key=lambda x: x[0])
            out[comp_key] = ([p[0] for p in pts], [p[1] for p in pts])
    return out


def build_analyst_phases_and_events(
    observations: Sequence[dict[str, Any]],
    *,
    as_of_dt: date,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    """
    Erzeugt aus chronologischen Unternehmens-Kommentaren:
    - `phases`: Zusammenhängende Rating-Phasen gesplittet nach `(company_key, rating, author)`
      (auch wenn im Zeitraum keine Rating-Änderung stattfand).
    - `events`: Echte Rating-Wechsel (`rating != prev_rating`).
    - `quality`: Datenqualitäts-Kennzahlen (z. B. fehlende Autoren).
    """
    by_company: dict[str, list[dict[str, Any]]] = defaultdict(list)
    missing_author_count = 0
    total_obs = 0

    for obs in observations:
        dt = parse_flexible_date(obs.get("publication_date"))
        if dt is None or dt > as_of_dt:
            continue
        total_obs += 1
        if not str(obs.get("author") or "").strip():
            missing_author_count += 1
        by_company[str(obs["company_key"])].append({**obs, "_dt": dt})

    phases: list[dict[str, Any]] = []
    events: list[dict[str, Any]] = []

    for comp_key, comp_obs in by_company.items():
        comp_obs.sort(key=lambda o: (o["_dt"], str(o.get("doc_id") or ""), int(o.get("block_order") or 0)))

        comp_phases: list[dict[str, Any]] = []
        last_rated_canon = ""
        last_rated_score: int | None = None
        last_author = ""

        for obs in comp_obs:
            dt: date = obs["_dt"]
            author = " ".join(str(obs.get("author") or "").split()).strip()
            canon_rating, score = normalize_rating(str(obs.get("rating") or ""))
            if not canon_rating:
                # Beobachtung ohne Rating: falls aktiver Autor derselbe ist, Stale-Datum aktualisieren
                if comp_phases and author and author.lower() == comp_phases[-1]["author"].lower():
                    comp_phases[-1]["last_comment_date"] = max(comp_phases[-1]["last_comment_date"], dt)
                    comp_phases[-1]["observations_count"] += 1
                continue

            is_rating_change = bool(last_rated_canon and canon_rating.lower() != last_rated_canon.lower())
            if is_rating_change and author:
                direction = "Wechsel"
                if score is not None and last_rated_score is not None:
                    if score > last_rated_score:
                        direction = "Upgrade"
                    elif score < last_rated_score:
                        direction = "Downgrade"
                events.append(
                    {
                        "event_date": dt,
                        "author": author,
                        "company_key": comp_key,
                        "company_name": str(obs.get("company_name") or comp_key),
                        "isin": str(obs.get("isin") or ""),
                        "from_rating": last_rated_canon,
                        "to_rating": canon_rating,
                        "from_score": last_rated_score,
                        "to_score": score,
                        "direction": direction,
                        "headline": str(obs.get("headline") or ""),
                    }
                )

            if author:
                need_new_phase = (
                    not comp_phases
                    or comp_phases[-1]["rating"].lower() != canon_rating.lower()
                    or comp_phases[-1]["author"].lower() != author.lower()
                )
                if need_new_phase:
                    if comp_phases:
                        comp_phases[-1]["end_date"] = dt
                        comp_phases[-1]["is_active"] = False

                    if not last_rated_canon:
                        trigger = "Erst-Coverage"
                    elif is_rating_change:
                        if score is not None and last_rated_score is not None:
                            trigger = "Upgrade" if score > last_rated_score else "Downgrade"
                        else:
                            trigger = "Rating-Wechsel"
                    elif last_author and last_author.lower() != author.lower():
                        trigger = "Analysten-Übernahme"
                    else:
                        trigger = "Coverage"

                    comp_phases.append(
                        {
                            "phase_id": f"{comp_key}__{len(comp_phases) + 1}",
                            "author": author,
                            "company_key": comp_key,
                            "company_name": str(obs.get("company_name") or comp_key),
                            "isin": str(obs.get("isin") or ""),
                            "rating": canon_rating,
                            "rating_score": score,
                            "trigger": trigger,
                            "start_date": dt,
                            "end_date": dt,
                            "last_comment_date": dt,
                            "observations_count": 1,
                            "is_active": True,
                        }
                    )
                else:
                    comp_phases[-1]["end_date"] = dt
                    comp_phases[-1]["last_comment_date"] = max(comp_phases[-1]["last_comment_date"], dt)
                    comp_phases[-1]["observations_count"] += 1
                    if obs.get("isin") and not comp_phases[-1]["isin"]:
                        comp_phases[-1]["isin"] = str(obs["isin"])

                last_author = author

            last_rated_canon = canon_rating
            last_rated_score = score

        if comp_phases:
            comp_phases[-1]["end_date"] = max(comp_phases[-1]["end_date"], as_of_dt)
            comp_phases[-1]["is_active"] = True
            phases.extend(comp_phases)

    # Nächstes Wechsel-/Ende-Datum für Events ermitteln (bis nächstes Event auf gleichem Titel oder as_of_dt)
    events_by_comp: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for ev in events:
        events_by_comp[ev["company_key"]].append(ev)
    for comp_events in events_by_comp.values():
        comp_events.sort(key=lambda e: e["event_date"])
        for idx, ev in enumerate(comp_events):
            ev["next_event_date"] = comp_events[idx + 1]["event_date"] if idx + 1 < len(comp_events) else as_of_dt
            ev["is_flip_flop"] = (
                idx + 1 < len(comp_events) and (comp_events[idx + 1]["event_date"] - ev["event_date"]).days <= 90
            )

    quality = {
        "total_observations": total_obs,
        "missing_author_count": missing_author_count,
    }
    return phases, events, quality


def build_analyst_evaluation_data(
    *,
    as_of_date: str | None = None,
    lookback_months: int = 0,
    rolling_perf_months: int = 6,
    base_dir: Path | None = None,
    timeseries_override: dict[str, Sequence[tuple[date, float]]] | None = None,
) -> dict[str, Any]:
    """
    Hauptfunktion für das Teamleiter-Dashboard.
    Berechnet Team-Scorecard, Detail-Metriken je Analyst, rollierende 12M-Serien
    und Phasen-/Event-Tabellen.
    """
    as_of_dt = parse_flexible_date(as_of_date) or date.today()
    observations = query_company_rating_observations(as_of_date=as_of_dt.isoformat(), base_dir=base_dir)
    all_phases, all_events, quality = build_analyst_phases_and_events(observations, as_of_dt=as_of_dt)

    period_start = subtract_months(as_of_dt, lookback_months) if lookback_months > 0 else None

    # Phasen auf Analysezeitraum zuschneiden (auch wenn keine Änderung im Zeitraum stattfand!)
    scoped_phases: list[dict[str, Any]] = []
    for ph in all_phases:
        if period_start is not None and ph["end_date"] < period_start:
            continue
        eff_start = max(ph["start_date"], period_start) if period_start is not None else ph["start_date"]
        scoped_phases.append({**ph, "eval_start_date": eff_start, "eval_end_date": ph["end_date"]})

    scoped_events = [
        ev for ev in all_events if period_start is None or ev["event_date"] >= period_start
    ]

    # Kursdaten batchweise laden
    company_tuples = list(
        {
            (ph["company_key"], ph["isin"], ph["company_name"])
            for ph in scoped_phases
        }
        | {
            (ev["company_key"], ev["isin"], ev["company_name"])
            for ev in scoped_events
        }
    )
    earliest_dt = min(
        [ph["eval_start_date"] for ph in scoped_phases] + [ev["event_date"] for ev in scoped_events],
        default=subtract_months(as_of_dt, 12),
    )
    ts_by_company = _load_merged_timeseries_by_company(
        company_tuples,
        start_date=earliest_dt - timedelta(days=7),
        end_date=as_of_dt + timedelta(days=3),
        timeseries_override=timeseries_override,
    )

    # Phasen-Performance & rollierende Phasen-Renditen berechnen
    enriched_phases: list[dict[str, Any]] = []
    rolling_returns_by_analyst: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))

    for ph in scoped_phases:
        ts = ts_by_company.get(ph["company_key"])
        p_ret = None
        p_dd = None
        roll_vals: list[float] = []

        if ts is not None:
            dts, vals = ts
            p_ret = _compute_return_pct(dts, vals, ph["eval_start_date"], ph["eval_end_date"])
            p_dd = _compute_max_drawdown_pct(dts, vals, ph["eval_start_date"], ph["eval_end_date"])

            cur = ph["eval_start_date"]
            while True:
                w_end = add_months(cur, rolling_perf_months)
                if w_end > ph["eval_end_date"]:
                    break
                r_w = _compute_return_pct(dts, vals, cur, w_end)
                if r_w is not None:
                    roll_vals.append(r_w)
                    rolling_returns_by_analyst[ph["author"]][ph["rating"]].append(r_w)
                cur = add_months(cur, 1)

        enriched_phases.append(
            {
                **ph,
                "duration_days": max(0, (ph["eval_end_date"] - ph["eval_start_date"]).days),
                "phase_return_pct": p_ret,
                "rolling_return_avg_pct": _mean(roll_vals),
                "rolling_windows_count": len(roll_vals),
                "max_drawdown_pct": p_dd,
                "days_since_comment": max(0, (as_of_dt - ph["last_comment_date"]).days),
            }
        )

    # Event-Performance (seit Ratingänderung)
    enriched_events: list[dict[str, Any]] = []
    for ev in scoped_events:
        ts = ts_by_company.get(ev["company_key"])
        ret_until_next = None
        ret_1m = None
        ret_3m = None
        ret_6m = None
        ret_12m = None
        if ts is not None:
            dts, vals = ts
            ret_until_next = _compute_return_pct(dts, vals, ev["event_date"], min(ev["next_event_date"], as_of_dt))
            if add_months(ev["event_date"], 1) <= as_of_dt:
                ret_1m = _compute_return_pct(dts, vals, ev["event_date"], add_months(ev["event_date"], 1))
            if add_months(ev["event_date"], 3) <= as_of_dt:
                ret_3m = _compute_return_pct(dts, vals, ev["event_date"], add_months(ev["event_date"], 3))
            if add_months(ev["event_date"], 6) <= as_of_dt:
                ret_6m = _compute_return_pct(dts, vals, ev["event_date"], add_months(ev["event_date"], 6))
            if add_months(ev["event_date"], 12) <= as_of_dt:
                ret_12m = _compute_return_pct(dts, vals, ev["event_date"], add_months(ev["event_date"], 12))

        enriched_events.append(
            {
                **ev,
                "return_since_change_pct": ret_until_next,
                "return_1m_pct": ret_1m,
                "return_3m_pct": ret_3m,
                "return_6m_pct": ret_6m,
                "return_12m_pct": ret_12m,
            }
        )

    # Beobachtungen je Analyst zählen (für Aktivitäts-KPIs)
    obs_by_analyst: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for obs in observations:
        dt = parse_flexible_date(obs.get("publication_date"))
        author = " ".join(str(obs.get("author") or "").split()).strip()
        if not dt or not author or dt > as_of_dt:
            continue
        if period_start is not None and dt < period_start:
            continue
        obs_by_analyst[author].append({**obs, "_dt": dt})

    authors = sorted(
        {ph["author"] for ph in enriched_phases}
        | {ev["author"] for ev in enriched_events}
        | set(obs_by_analyst.keys()),
        key=str.lower,
    )

    phases_by_analyst: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for ph in enriched_phases:
        phases_by_analyst[ph["author"]].append(ph)

    events_by_analyst: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for ev in enriched_events:
        events_by_analyst[ev["author"]].append(ev)

    # Monatsstichtage für rollierende 12M-Änderungshäufigkeit
    series_start = period_start or earliest_dt
    series_months = _month_ends_between(series_start, as_of_dt)

    scorecard: list[dict[str, Any]] = []
    analyst_details: dict[str, dict[str, Any]] = {}

    for author in authors:
        a_phases = phases_by_analyst[author]
        a_events = events_by_analyst[author]
        a_obs = obs_by_analyst[author]

        covered_companies = {ph["company_key"] for ph in a_phases} | {o["company_key"] for o in a_obs}
        active_phases = [ph for ph in a_phases if ph["is_active"]]
        active_companies = {ph["company_key"] for ph in active_phases}

        # Ratingänderungen pro Jahr & rollierend 12M
        all_author_events = [ev for ev in all_events if ev["author"] == author]
        r12_cutoff = as_of_dt - timedelta(days=365)
        changes_r12 = sum(1 for ev in all_author_events if r12_cutoff < ev["event_date"] <= as_of_dt)
        changed_companies_r12 = {
            ev["company_key"] for ev in all_author_events if r12_cutoff < ev["event_date"] <= as_of_dt
        }

        changes_by_year = dict(sorted(Counter(ev["event_date"].year for ev in a_events).items()))
        span_days = max(
            1,
            (as_of_dt - min([ph["eval_start_date"] for ph in a_phases] + [as_of_dt])).days,
        )
        changes_per_year = (len(a_events) / span_days) * 365.25 if a_events else 0.0

        upgrades = sum(1 for ev in a_events if ev["direction"] == "Upgrade")
        downgrades = sum(1 for ev in a_events if ev["direction"] == "Downgrade")
        flip_flops = sum(1 for ev in a_events if ev["is_flip_flop"])
        flip_flop_rate = (flip_flops / len(a_events) * 100.0) if a_events else None

        churn_rate_12m = (
            (len(changed_companies_r12) / len(covered_companies) * 100.0) if covered_companies else None
        )

        # Stale-Ratings (aktive Titel des Analysten ohne Kommentar > 90 / > 180 Tage)
        stale_90 = sum(1 for ph in active_phases if ph["days_since_comment"] > 90)
        stale_180 = sum(1 for ph in active_phases if ph["days_since_comment"] > 180)
        stale_90_pct = (stale_90 / len(active_phases) * 100.0) if active_phases else None

        # Performance je Rating (Phasen-Rendite & rollierende Rendite)
        perf_by_rating: dict[str, dict[str, Any]] = {}
        for r_key in RATING_ORDER:
            r_phases = [ph for ph in a_phases if ph["rating"] == r_key]
            r_rets = [ph["phase_return_pct"] for ph in r_phases if ph["phase_return_pct"] is not None]
            r_rolls = rolling_returns_by_analyst[author].get(r_key, [])
            perf_by_rating[r_key] = {
                "phases_count": len(r_phases),
                "avg_phase_return_pct": _mean(r_rets),
                "avg_rolling_return_pct": _mean(r_rolls),
                "rolling_count": len(r_rolls),
            }

        # Trefferquote & Payoff-Ratio über direktionale Phasen (favorisiert/gut vs schwach)
        dir_outcomes: list[float] = []
        wins: list[float] = []
        losses: list[float] = []
        for ph in a_phases:
            ret = ph["phase_return_pct"]
            sc = ph["rating_score"]
            if ret is None or sc is None or sc == 0:
                continue
            signed = ret if sc > 0 else -ret
            dir_outcomes.append(signed)
            if signed > 0:
                wins.append(signed)
            elif signed < 0:
                losses.append(abs(signed))

        hit_rate = (len(wins) / len(dir_outcomes) * 100.0) if dir_outcomes else None
        payoff_ratio = (
            (_mean(wins) / _mean(losses)) if wins and losses and (_mean(losses) or 0.0) > 1e-9 else None
        )

        # Rating-Spread (favorisiert minus neutral/schwach) auf Basis rollierender bzw. Phasen-Renditen
        fav_avg = perf_by_rating["favorisiert"]["avg_rolling_return_pct"]
        if fav_avg is None:
            fav_avg = perf_by_rating["favorisiert"]["avg_phase_return_pct"]

        weak_pool = (
            rolling_returns_by_analyst[author].get("neutral", [])
            + rolling_returns_by_analyst[author].get("schwach", [])
        )
        weak_avg = _mean(weak_pool)
        if weak_avg is None:
            weak_phase_rets = [
                ph["phase_return_pct"]
                for ph in a_phases
                if ph["rating"] in ("neutral", "schwach") and ph["phase_return_pct"] is not None
            ]
            weak_avg = _mean(weak_phase_rets)

        rating_spread = (fav_avg - weak_avg) if (fav_avg is not None and weak_avg is not None) else None

        # Rank-IC über Phasen mit Score & Rendite
        ic_scores = [float(ph["rating_score"]) for ph in a_phases if ph["rating_score"] is not None and ph["phase_return_pct"] is not None]
        ic_rets = [float(ph["phase_return_pct"]) for ph in a_phases if ph["rating_score"] is not None and ph["phase_return_pct"] is not None]
        rank_ic = _spearman_rank_ic(ic_scores, ic_rets)

        # Max Drawdown unter favorisiert
        fav_dds = [ph["max_drawdown_pct"] for ph in a_phases if ph["rating"] == "favorisiert" and ph["max_drawdown_pct"] is not None]
        avg_fav_dd = _mean(fav_dds)

        # Durchschnittliche Event-Rendite (Upgrades vs. Downgrades)
        up_rets = [ev["return_since_change_pct"] for ev in a_events if ev["direction"] == "Upgrade" and ev["return_since_change_pct"] is not None]
        dn_rets = [ev["return_since_change_pct"] for ev in a_events if ev["direction"] == "Downgrade" and ev["return_since_change_pct"] is not None]

        # Rollierende 12M-Ratingänderungen als Zeitreihe
        rolling_changes_series = [
            {
                "date": m_dt.isoformat(),
                "label": m_dt.strftime("%m/%y"),
                "count": sum(
                    1
                    for ev in all_author_events
                    if (m_dt - timedelta(days=365)) < ev["event_date"] <= m_dt
                ),
            }
            for m_dt in series_months
        ]

        row = {
            "author": author,
            "coverage_count": len(covered_companies),
            "active_coverage_count": len(active_companies),
            "observations_count": len(a_obs),
            "phases_count": len(a_phases),
            "changes_count": len(a_events),
            "changes_rolling_12m": changes_r12,
            "changes_per_year": round(changes_per_year, 2),
            "upgrades_count": upgrades,
            "downgrades_count": downgrades,
            "churn_rate_12m_pct": churn_rate_12m,
            "flip_flop_rate_pct": flip_flop_rate,
            "stale_90_count": stale_90,
            "stale_180_count": stale_180,
            "stale_90_pct": stale_90_pct,
            "hit_rate_pct": hit_rate,
            "directional_sample_n": len(dir_outcomes),
            "payoff_ratio": payoff_ratio,
            "rating_spread_pct": rating_spread,
            "rank_ic": rank_ic,
            "avg_fav_drawdown_pct": avg_fav_dd,
            "avg_upgrade_return_pct": _mean(up_rets),
            "avg_downgrade_return_pct": _mean(dn_rets),
            "perf_by_rating": perf_by_rating,
            "changes_by_year": changes_by_year,
        }
        scorecard.append(row)
        analyst_details[author] = {
            "summary": row,
            "phases": sorted(a_phases, key=lambda p: (p["eval_start_date"], p["company_name"].lower()), reverse=True),
            "events": sorted(a_events, key=lambda e: (e["event_date"], e["company_name"].lower()), reverse=True),
            "rolling_changes_series": rolling_changes_series,
        }

    scorecard.sort(key=lambda r: (-r["coverage_count"], -r["changes_count"], r["author"].lower()))

    team_medians = {
        "changes_rolling_12m": _median([float(r["changes_rolling_12m"]) for r in scorecard]),
        "changes_per_year": _median([float(r["changes_per_year"]) for r in scorecard]),
        "hit_rate_pct": _median([r["hit_rate_pct"] for r in scorecard if r["hit_rate_pct"] is not None]),
        "rating_spread_pct": _median([r["rating_spread_pct"] for r in scorecard if r["rating_spread_pct"] is not None]),
        "stale_90_pct": _median([r["stale_90_pct"] for r in scorecard if r["stale_90_pct"] is not None]),
        "perf_by_rating": {
            r_key: _median(
                [
                    r["perf_by_rating"][r_key]["avg_rolling_return_pct"]
                    for r in scorecard
                    if r["perf_by_rating"][r_key]["avg_rolling_return_pct"] is not None
                ]
            )
            for r_key in RATING_ORDER
        },
    }

    return {
        "as_of_date": as_of_dt.isoformat(),
        "lookback_months": lookback_months,
        "rolling_perf_months": rolling_perf_months,
        "scorecard": scorecard,
        "team_medians": team_medians,
        "analyst_details": analyst_details,
        "quality": quality,
    }


def _month_ends_between(start_dt: date, end_dt: date) -> list[date]:
    if end_dt < start_dt:
        return [end_dt]
    out: list[date] = []
    cur = date(start_dt.year, start_dt.month, 1)
    while cur <= end_dt:
        last_day = calendar.monthrange(cur.year, cur.month)[1]
        m_end = min(end_dt, date(cur.year, cur.month, last_day))
        out.append(m_end)
        if cur.month == 12:
            cur = date(cur.year + 1, 1, 1)
        else:
            cur = date(cur.year, cur.month + 1, 1)
    return out[-36:]


def render_rolling_changes_svg(series: Sequence[dict[str, Any]], author: str) -> str:
    """Rendert ein SVG-Balkendiagramm der rollierenden 12M-Ratingänderungen pro Monat."""
    w, h = 640.0, 200.0
    pl, pr, pt, pb = 42.0, 16.0, 32.0, 28.0
    pw, ph = w - pl - pr, h - pt - pb

    if not series:
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {int(w)} {int(h)}" style="width:100%;height:auto;">'
            f'<rect width="{int(w)}" height="{int(h)}" rx="6" fill="#FFFFFF"/>'
            f'<text x="{w/2:.1f}" y="{h/2:.1f}" text-anchor="middle" font-size="12" fill="#64748B">'
            f'Keine Daten für rollierende 12M-Änderungen</text></svg>'
        )

    max_cnt = max(max(int(p["count"]) for p in series), 1)
    n = len(series)
    slot_w = pw / max(n, 1)
    bar_w = max(4.0, min(24.0, slot_w * 0.68))

    bars: list[str] = []
    labels: list[str] = []
    step_lbl = max(1, n // 8)
    for idx, pt_item in enumerate(series):
        cnt = int(pt_item["count"])
        bh = (cnt / max_cnt) * ph
        cx = pl + (idx + 0.5) * slot_w
        bx = cx - bar_w / 2.0
        by = pt + ph - bh
        bars.append(
            f'<rect x="{bx:.1f}" y="{by:.1f}" width="{bar_w:.1f}" height="{bh:.1f}" '
            f'rx="2" fill="#002855" fill-opacity="0.85">'
            f'<title>{html.escape(str(pt_item["date"]))}: {cnt} Änderungen (roll. 12M)</title></rect>'
        )
        if cnt > 0 and slot_w >= 18.0:
            bars.append(
                f'<text x="{cx:.1f}" y="{max(pt + 10, by - 4):.1f}" text-anchor="middle" '
                f'font-size="9.5" fill="#334155">{cnt}</text>'
            )
        if idx % step_lbl == 0 or idx == n - 1:
            labels.append(
                f'<text x="{cx:.1f}" y="{h - 9:.1f}" text-anchor="middle" font-size="9.5" fill="#64748B">'
                f'{html.escape(str(pt_item["label"]))}</text>'
            )

    grid = (
        f'<line x1="{pl}" y1="{pt + ph}" x2="{w - pr}" y2="{pt + ph}" stroke="#94A3B8" stroke-width="1"/>'
        f'<line x1="{pl}" y1="{pt}" x2="{w - pr}" y2="{pt}" stroke="#E2E8F0" stroke-width="0.8" stroke-dasharray="3 3"/>'
        f'<text x="{pl - 6}" y="{pt + 4}" text-anchor="end" font-size="9.5" fill="#64748B">{max_cnt}</text>'
        f'<text x="{pl - 6}" y="{pt + ph + 3}" text-anchor="end" font-size="9.5" fill="#64748B">0</text>'
    )
    title = (
        f'<text x="{pl}" y="19" font-size="12" font-weight="700" fill="#002855">'
        f'Rollierende 12M-Ratingänderungen — {html.escape(author)}</text>'
    )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {int(w)} {int(h)}" '
        f'style="width:100%;height:auto;display:block;font-family:system-ui,-apple-system,sans-serif;">'
        f'<rect width="{int(w)}" height="{int(h)}" rx="6" fill="#FFFFFF"/>'
        f'{title}{grid}{"".join(bars)}{"".join(labels)}</svg>'
    )


def render_rating_performance_svg(
    perf_by_rating: dict[str, dict[str, Any]],
    team_medians_by_rating: dict[str, float | None],
    *,
    rolling_months: int,
) -> str:
    """Rendert ein Balkendiagramm: Ø rollierende Performance nach Rating vs. Team-Median."""
    w, h = 640.0, 200.0
    pl, pr, pt, pb = 48.0, 16.0, 32.0, 30.0
    pw, ph = w - pl - pr, h - pt - pb

    vals: list[float] = [0.0]
    for r_key in RATING_ORDER:
        v = perf_by_rating.get(r_key, {}).get("avg_rolling_return_pct")
        if v is None:
            v = perf_by_rating.get(r_key, {}).get("avg_phase_return_pct")
        if v is not None:
            vals.append(v)
        tm = team_medians_by_rating.get(r_key)
        if tm is not None:
            vals.append(tm)

    lo = min(min(vals), -2.0)
    hi = max(max(vals), 2.0)
    pad = max((hi - lo) * 0.15, 1.0)
    lo -= pad
    hi += pad
    span = max(hi - lo, 1e-6)

    def _y(val: float) -> float:
        return pt + ph - ((val - lo) / span) * ph

    y0 = _y(0.0)
    slot_w = pw / len(RATING_ORDER)
    bar_w = min(56.0, slot_w * 0.44)

    parts: list[str] = [
        f'<line x1="{pl}" y1="{y0:.1f}" x2="{w - pr}" y2="{y0:.1f}" stroke="#64748B" stroke-width="1"/>',
        f'<text x="{pl - 6}" y="{y0 + 3:.1f}" text-anchor="end" font-size="9.5" fill="#64748B">0%</text>',
        f'<text x="{pl - 6}" y="{pt + 6:.1f}" text-anchor="end" font-size="9.5" fill="#64748B">{hi:+.1f}%</text>',
        f'<text x="{pl - 6}" y="{pt + ph:.1f}" text-anchor="end" font-size="9.5" fill="#64748B">{lo:+.1f}%</text>',
    ]

    for idx, r_key in enumerate(RATING_ORDER):
        cx = pl + (idx + 0.5) * slot_w
        fill_c, stroke_c, _ = _rating_phase_palette(r_key)
        info = perf_by_rating.get(r_key, {})
        val = info.get("avg_rolling_return_pct")
        is_fallback = False
        if val is None:
            val = info.get("avg_phase_return_pct")
            is_fallback = val is not None

        if val is not None:
            yv = _y(val)
            by = min(y0, yv)
            bh = max(2.0, abs(y0 - yv))
            parts.append(
                f'<rect x="{cx - bar_w / 2:.1f}" y="{by:.1f}" width="{bar_w:.1f}" height="{bh:.1f}" '
                f'rx="3" fill="{fill_c}" stroke="{stroke_c}" stroke-width="1.4"/>'
            )
            lbl_y = by - 5 if val >= 0 else by + bh + 11
            suffix = "*" if is_fallback else ""
            parts.append(
                f'<text x="{cx:.1f}" y="{lbl_y:.1f}" text-anchor="middle" font-size="10" font-weight="700" fill="#0F172A">'
                f'{val:+.1f}%{suffix}</text>'
            )
        else:
            parts.append(
                f'<text x="{cx:.1f}" y="{y0 - 6:.1f}" text-anchor="middle" font-size="10" fill="#94A3B8">k. A.</text>'
            )

        tm = team_medians_by_rating.get(r_key)
        if tm is not None:
            ytm = _y(tm)
            parts.append(
                f'<line x1="{cx - bar_w * 0.65:.1f}" y1="{ytm:.1f}" x2="{cx + bar_w * 0.65:.1f}" y2="{ytm:.1f}" '
                f'stroke="#002855" stroke-width="2" stroke-dasharray="4 2"/>'
            )

        parts.append(
            f'<text x="{cx:.1f}" y="{h - 9:.1f}" text-anchor="middle" font-size="10.5" font-weight="600" fill="#334155">'
            f'{html.escape(r_key.capitalize())}</text>'
        )

    title = (
        f'<text x="{pl}" y="19" font-size="12" font-weight="700" fill="#002855">'
        f'Ø Rollierende {rolling_months}M-Performance nach Rating (gestrichelt: Team-Median)</text>'
    )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {int(w)} {int(h)}" '
        f'style="width:100%;height:auto;display:block;font-family:system-ui,-apple-system,sans-serif;">'
        f'<rect width="{int(w)}" height="{int(h)}" rx="6" fill="#FFFFFF"/>'
        f'{title}{"".join(parts)}</svg>'
    )


def export_analyst_scorecard_csv(data: dict[str, Any]) -> bytes:
    """Exportiert die Analysten-Scorecard als UTF-8-SIG CSV (Semikolon-getrennt)."""
    buf = io.StringIO()
    writer = csv.writer(buf, delimiter=";", lineterminator="\n")
    writer.writerow(
        [
            "Analyst",
            "Titel_Coverage",
            "Aktive_Titel",
            "Kommentare",
            "Phasen",
            "Rating_Aenderungen",
            "Aenderungen_Roll_12M",
            "Aenderungen_pro_Jahr",
            "Upgrades",
            "Downgrades",
            "Turnover_12M_Pct",
            "FlipFlop_Quote_Pct",
            "Stale_90T_Pct",
            "Trefferquote_Pct",
            "Payoff_Ratio",
            "Rating_Spread_Pct",
            "Rank_IC",
            "Avg_Drawdown_Fav_Pct",
        ]
    )
    for r in data.get("scorecard", []):
        writer.writerow(
            [
                r["author"],
                r["coverage_count"],
                r["active_coverage_count"],
                r["observations_count"],
                r["phases_count"],
                r["changes_count"],
                r["changes_rolling_12m"],
                f"{r['changes_per_year']:.2f}",
                r["upgrades_count"],
                r["downgrades_count"],
                _fmt_csv_float(r["churn_rate_12m_pct"]),
                _fmt_csv_float(r["flip_flop_rate_pct"]),
                _fmt_csv_float(r["stale_90_pct"]),
                _fmt_csv_float(r["hit_rate_pct"]),
                _fmt_csv_float(r["payoff_ratio"]),
                _fmt_csv_float(r["rating_spread_pct"]),
                _fmt_csv_float(r["rank_ic"], 3),
                _fmt_csv_float(r["avg_fav_drawdown_pct"]),
            ]
        )
    return buf.getvalue().encode("utf-8-sig")


def export_analyst_phases_csv(data: dict[str, Any], author: str | None = None) -> bytes:
    """Exportiert alle Rating-Phasen (optional gefiltert auf einen Analysten) als UTF-8-SIG CSV."""
    buf = io.StringIO()
    writer = csv.writer(buf, delimiter=";", lineterminator="\n")
    writer.writerow(
        [
            "Analyst",
            "Unternehmen",
            "ISIN",
            "Rating",
            "Ausloeser",
            "Start_Datum",
            "Ende_Datum",
            "Aktiv",
            "Dauer_Tage",
            "Kommentare",
            "Phasen_Rendite_Pct",
            "Roll_Rendite_Avg_Pct",
            "Max_Drawdown_Pct",
        ]
    )
    details = data.get("analyst_details", {})
    target_authors = [author] if (author and author in details) else list(details.keys())
    for a in target_authors:
        for ph in details[a].get("phases", []):
            writer.writerow(
                [
                    ph["author"],
                    ph["company_name"],
                    ph["isin"],
                    ph["rating"],
                    ph["trigger"],
                    ph["eval_start_date"].isoformat(),
                    ph["eval_end_date"].isoformat(),
                    "Ja" if ph["is_active"] else "Nein",
                    ph["duration_days"],
                    ph["observations_count"],
                    _fmt_csv_float(ph["phase_return_pct"]),
                    _fmt_csv_float(ph["rolling_return_avg_pct"]),
                    _fmt_csv_float(ph["max_drawdown_pct"]),
                ]
            )
    return buf.getvalue().encode("utf-8-sig")


def _fmt_csv_float(val: float | None, decimals: int = 2) -> str:
    if val is None or not math.isfinite(val):
        return ""
    return f"{val:.{decimals}f}"
