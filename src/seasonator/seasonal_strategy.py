"""Saisonale Strategie: Jahresplan als Baum aus Strängen und Positionen, simuliert über viele Jahre.

Aufbau (Baum, beliebig tief):
- Wurzel ist das Konto (Name `REST` = ""). Darunter Stränge (`Group`) und Positionen (`Leg`).
- Ein Strang bekommt einen Anteil am Wert seines übergeordneten Strangs und führt danach sein
  eigenes Geld. Erlöse seiner Positionen bleiben im Strang.
- Ohne Zeitraum besteht ein Strang dauerhaft (Startanteil zu Beginn, danach kein Umschichten).
  Mit Zeitraum (z. B. 01.01.–31.07.) wird er jedes Jahr am Beginn mit seinem Anteil gefüllt und
  am Ende aufgelöst: Sein Geld fließt zurück in den übergeordneten Strang. So teilt sich ein Strang
  zeitweise in Unterstränge auf.
- Eine Position legt fest, welcher Anteil ihres Strangs von wann bis wann (jedes Jahr) in welchem
  Wert liegt. Positionen in einem Strang mit Zeitraum müssen in diesem Zeitraum liegen.

Regeln der Simulation:
- Alle Kurse in EUR (Kontowährung), Kalender = Werktage, Kurse an börsenfreien Tagen mit dem
  letzten Schluss fortgeschrieben.
- Ein- und Ausstieg wie bei der Einzelauswertung (`seasonal.py`): Einstieg zum Schluss des ersten
  Werktags ab dem Einstiegsdatum, Ausstieg zum Schluss des letzten Werktags bis zum Ausstieg.
- Reihenfolge an einem Tag: Positionen verkaufen, Stränge auflösen (tiefste zuerst), Stränge füllen
  (oberste zuerst), Positionen kaufen.
- Der Anteil bezieht sich auf den Wert des übergeordneten Strangs an diesem Tag. Reicht dessen
  freies Geld nicht, wird nur dieses verwendet und ein Hinweis ausgegeben – kein Hebel.
- Fehlende Kurse (Wert noch nicht aufgelegt): Standardmäßig wird für den Baustein in diesem Jahr
  seine Ø-Rendite aus den Jahren mit Kursen angenommen (gleichmäßig über den Zeitraum verteilt,
  Kosten wie bei echten Positionen) und deutlich markiert. Alternativ bleibt der Anteil Geld.
- Stop Loss je Position (optional, % unter dem Einstiegskurs): ab dem Tag nach dem Einstieg;
  Tagestief am Stop → Verkauf zum Stop-Kurs, Eröffnung darunter → zum Eröffnungskurs. Das Geld
  bleibt danach bis zum geplanten Ausstieg im Strang. Angenommene Ø-Renditen (fehlende Kurse)
  werden mit demselben Stop berechnet.
- Take-Profit, Trailing Stop, Break-even-Stop und Zeit-Stop je Position (optional): gleiche
  Regeln wie in der Einzelauswertung (`seasonal_exits`). Der Ausstieg steht beim Kauf aus den
  Kerzen des Zeitraums fest; auch hier bleibt das Geld bis zum geplanten Ausstieg im Strang.
- Crash-Schutz je Position (optional, `seasonal_guard`): Bei Warnung wird nicht gekauft bzw. am
  nächsten Handelstag zum Schluss verkauft; endet die Warnung im Zeitraum, wird wieder gekauft
  (Anteil vom dann aktuellen Wert des Strangs). Hat eine Ausstiegsregel ausgelöst, ist das Jahr
  für die Position beendet. Angenommene Ø-Renditen (fehlende Kurse) laufen ohne Schutz.
- Nicht investiertes Geld verzinst sich mit dem angegebenen Zinssatz p. a.; Kosten je Kauf und
  Verkauf als Prozentsatz des Umsatzes.
"""

from __future__ import annotations

import math
from datetime import date

import numpy as np
import pandas as pd

from seasonator.seasonal_exits import PLAN, find_exit
from seasonator.seasonal_guard import guard_arrays, plan_segments
from seasonator.seasonal_notes import (
    coverage_note,
    filled_note,
    missing_notes,
    shortfall_notes,
    years_text,
)
from seasonator.seasonal_plan import (
    REST,
    Group,
    Leg,
    aligned,
    depth,
    effective,
    first_full_year,
    label,
    overlaps,
    path,
    schedule,
    trading_calendar,
    validate,
)
from seasonator.seasonal_results import (
    GroupRun,
    GroupSummary,
    LegSummary,
    Metrics,
    Result,
    Trade,
    compare_to,
    group_summaries,
    leg_summary,
    make_trade,
    metrics,
    yearly_returns,
)

# Dieses Modul ist der Einstieg für die Saison-Strategie: Aufbau (`seasonal_plan`) und Ergebnis
# (`seasonal_results`) sind hier unter `seasonal_strategy.…` erreichbar.
__all__ = [
    "REST",
    "Group",
    "GroupRun",
    "GroupSummary",
    "Leg",
    "LegSummary",
    "Metrics",
    "Result",
    "Trade",
    "coverage_note",
    "depth",
    "effective",
    "filled_note",
    "first_full_year",
    "label",
    "metrics",
    "overlaps",
    "path",
    "simulate",
    "validate",
    "yearly_returns",
    "years_text",
]


def simulate(
    prices: dict[str, pd.Series],
    legs: list[Leg],
    first_year: int,
    last_year: int,
    capital: float = 10_000.0,
    cash_rate_pct: float = 0.0,
    cost_pct: float = 0.0,
    benchmark: pd.Series | None = None,
    groups: list[Group] | None = None,
    benchmarks: dict[str, pd.Series] | None = None,
    fill_missing: bool = True,
    bars: dict[str, pd.DataFrame] | None = None,
    market_warning: pd.Series | None = None,
) -> Result:
    """`bars`: bereinigte Kerzen je Wert (open, high, low, close) für Stop und Take-Profit im
    Tagesverlauf; ohne Kerzen wird auf Schlusskursbasis geprüft. `market_warning`: Signal
    „Trend + Konjunktur“ je Tag (`seasonal_guard.market_warning`), nötig für Positionen mit
    diesem Schutz."""
    if not legs:
        raise ValueError("Mindestens eine Position angeben")
    groups = groups or []
    errors = validate(groups, legs)
    if errors:
        raise ValueError("; ".join(errors))
    groups = effective(groups)
    gmap = {g.name: g for g in groups}
    names = [REST, *gmap]
    depth_of = {n: depth(gmap, n) for n in names}
    bottom_up = sorted(gmap, key=lambda n: -depth_of[n])

    used = {leg.symbol for leg in legs}
    cal = trading_calendar({s: prices[s] for s in used}, first_year, last_year)
    if len(cal) < 2:
        raise ValueError("Zu wenig Kursdaten im gewählten Zeitraum")
    px = {s: aligned(prices[s], cal) for s in used}
    # Eröffnung und Tief je Tag; an börsenfreien Tagen gleich dem fortgeschriebenen Schluss
    ohlc: dict[str, np.ndarray] = {}
    for s in used:
        frame = (bars or {}).get(s)
        arr = np.repeat(px[s][:, None], 4, axis=1)
        if frame is not None and not frame.empty:
            raw = frame.reindex(cal)
            for col, n in (("open", 0), ("high", 1), ("low", 2)):
                vals = raw[col].to_numpy(dtype=float)
                arr[:, n] = np.where(np.isfinite(vals), vals, px[s])
        ohlc[s] = arr

    warn = guard_arrays(legs, prices, cal, market_warning)
    entries: dict[int, list[tuple[int, int, int, str]]] = {}
    leg_years: dict[int, set[int]] = {k: set() for k in range(len(legs))}
    guard_skipped: dict[int, list[int]] = {k: [] for k in range(len(legs))}
    for k, leg in enumerate(legs):
        for year, i, j in schedule(leg.start, leg.end, cal, first_year, last_year):
            if not leg.trades_in(year):
                continue  # Jahr nicht im gewählten Wahlzyklus: Anteil bleibt Geld
            leg_years[k].add(year)
            priced = math.isfinite(px[leg.symbol][i]) and px[leg.symbol][i] > 0
            segments = plan_segments(warn.get(k) if priced else None, i, j, len(cal) - 1)
            for s, e, reason in segments:
                entries.setdefault(s, []).append((k, year, e, reason))
            if not segments and j >= 0:
                guard_skipped[k].append(year)  # ganzer Zeitraum unter Warnung
    finished: set[tuple[int, int]] = set()  # (Position, Jahr) nach ausgelöster Ausstiegsregel
    missing: list[tuple[int, int, date]] = []  # (Position, Jahr, Einstiegstag) ohne Kurs
    # Ø-Rendite je Baustein aus den Jahren mit Kursen (gleiche Rechnung wie echte Positionen)
    assumed: dict[int, float | None] = {}
    for k, leg in enumerate(legs):
        series, arr = px[leg.symbol], ohlc[leg.symbol]
        r = []
        for y, i, j in schedule(leg.start, leg.end, cal, first_year, last_year):
            if (
                not leg.trades_in(y)
                or j < 0
                or not (math.isfinite(series[i]) and math.isfinite(series[j]))
                or series[i] <= 0
            ):
                continue
            r.append(find_exit(arr[i : j + 1], 1, leg.rule).price / series[i] - 1)
        assumed[k] = float(np.mean(r)) if r else None
    opens: dict[int, list[tuple[str, int, int]]] = {0: []}
    closes: dict[int, list[tuple[str, int]]] = {}
    for g in groups:
        if not g.windowed:
            opens[0].append((g.name, first_year, -1))
            continue
        for year, i, j in schedule(g.start, g.end, cal, first_year, last_year):
            opens.setdefault(i, []).append((g.name, year, j))
    for day_list in opens.values():
        day_list.sort(key=lambda x: depth_of[x[0]])

    cost = cost_pct / 100
    cash = dict.fromkeys(names, 0.0)
    cash[REST] = capital
    open_pos: dict[int, dict] = {}
    exits: dict[int, list[tuple[int, str]]] = {}  # Tag → (Position, Grund)
    early: dict[int, list[tuple[int, float, str]]] = {}  # Tag → (Position, Kurs, Grund)
    active_runs: dict[str, dict] = {}
    trades: list[Trade] = []
    runs: list[GroupRun] = []
    warnings: list[str] = []
    shortfalls: dict[str, list[float]] = {}  # Bezeichnung → tatsächlicher Anteil in %
    values = {n: np.zeros(len(cal)) for n in names}
    exposure = np.empty(len(cal))
    daily_rate = (1 + cash_rate_pct / 100) ** (1 / 365.25) - 1
    next_id = 0

    def pos_value(p: dict, t: int) -> float:
        if p.get("synthetic"):
            # angenommene Ø-Rendite gleichmäßig (geometrisch) über den Zeitraum verteilt
            span = max(p["exit"] - p["entry"], 1)
            share = min(max((t - p["entry"]) / span, 0.0), 1.0)
            return p["units"] * p["growth"] ** share
        return p["units"] * px[legs[p["leg"]].symbol][t]

    def pos_price(p: dict, t: int) -> float:
        if p.get("synthetic"):
            return pos_value(p, t) / p["units"]
        return px[legs[p["leg"]].symbol][t]

    def subtree_values(t: int) -> dict[str, float]:
        val = dict(cash)
        for p in open_pos.values():
            val[legs[p["leg"]].parent] += pos_value(p, t)
        for n in bottom_up:
            val[gmap[n].parent] += val[n]
        return val

    def close_position(pid: int, t: int, price: float | None = None, reason: str = PLAN) -> None:
        pos = open_pos.pop(pid)
        leg = legs[pos["leg"]]
        if price is None:
            value, price = pos_value(pos, t), pos_price(pos, t)
        else:
            value = pos["units"] * price
        proceeds = value * (1 - cost)
        cash[leg.parent] += proceeds
        trades.append(make_trade(pos, cal, t, price, proceeds, running=False, reason=reason))

    def allocate(parent: str, weight: float, val: dict[str, float], who: str) -> float:
        total = val[parent]
        want = weight * total
        amount = min(want, cash[parent])
        if amount < want - 0.01 and total > 0:
            shortfalls.setdefault(who, []).append(amount / total * 100)
        return max(amount, 0.0)

    for t, day in enumerate(cal):
        if t:
            growth = (1 + daily_rate) ** (day - cal[t - 1]).days
            for n in names:
                cash[n] *= growth
        # 0. Ausstiegsregeln (beim Kauf aus den Kerzen bestimmt, vor dem geplanten Verkauf)
        for pid, price, reason in early.pop(t, []):
            if pid in open_pos:
                close_position(pid, t, price, reason)
        # 1. Positionen verkaufen
        for pid, reason in exits.pop(t, []):
            if pid in open_pos:
                close_position(pid, t, reason=reason)
        # 2. Stränge auflösen, tiefste zuerst
        for name, _year in sorted(closes.pop(t, []), key=lambda x: -depth_of[x[0]]):
            for pid in [p for p, d in open_pos.items() if legs[d["leg"]].parent == name]:
                close_position(pid, t)  # Sicherheitsnetz, Positionen liegen im Zeitraum
            run = active_runs.pop(name)
            runs.append(GroupRun(name, run["year"], cal[run["start"]].date(), day.date(),
                                 run["value"], cash[name]))  # fmt: skip
            cash[gmap[name].parent] += cash[name]
            cash[name] = 0.0
        # 3. Stränge füllen, oberste zuerst
        for name, year, j in opens.get(t, []):
            g = gmap[name]
            amount = allocate(g.parent, g.weight, subtree_values(t), f"Strang {name}")
            cash[g.parent] -= amount
            cash[name] += amount
            active_runs[name] = {"year": year, "start": t, "value": amount}
            if g.windowed and j >= 0:
                closes.setdefault(j, []).append((name, year))
        # 4. Positionen kaufen
        if entries.get(t):
            val = subtree_values(t)
            for k, year, j, sell_reason in entries[t]:
                if (k, year) in finished:
                    continue
                leg = legs[k]
                price = px[leg.symbol][t]
                synthetic = not math.isfinite(price) or price <= 0
                if synthetic:
                    # Noch keine Kurse: Ø-Rendite annehmen oder Anteil als Geld liegen lassen
                    missing.append((k, year, day.date()))
                    if not fill_missing or assumed[k] is None:
                        continue
                amount = allocate(leg.parent, leg.weight, val, label(gmap, leg))
                if amount <= 0:
                    continue
                cash[leg.parent] -= amount
                if synthetic:
                    open_pos[next_id] = {
                        "leg": k, "year": year, "entry": t, "price": 1.0,
                        "units": amount * (1 - cost), "amount": amount,
                        "weight": amount / val[leg.parent], "synthetic": True,
                        "growth": 1 + assumed[k], "exit": j if j >= 0 else len(cal) - 1,
                    }  # fmt: skip
                else:
                    open_pos[next_id] = {
                        "leg": k, "year": year, "entry": t, "price": price,
                        "units": amount * (1 - cost) / price, "amount": amount,
                        "weight": amount / val[leg.parent],
                    }  # fmt: skip
                    window = ohlc[leg.symbol][t : (j if j >= 0 else len(cal) - 1) + 1]
                    found = find_exit(window, 1, leg.rule)
                    if found.reason != PLAN:
                        early.setdefault(t + found.index, []).append(
                            (next_id, found.price, found.reason)
                        )
                        finished.add((k, year))
                if j >= 0:
                    exits.setdefault(j, []).append((next_id, sell_reason))
                next_id += 1
        val = subtree_values(t)
        for n in names:
            values[n][t] = val[n]
        total_cash = sum(cash.values())
        exposure[t] = (val[REST] - total_cash) / val[REST] if val[REST] > 0 else 0.0

    last = len(cal) - 1
    for pos in open_pos.values():
        trades.append(make_trade(pos, cal, last, pos_price(pos, last), pos_value(pos, last),
                             running=True))  # fmt: skip
    for name, run in active_runs.items():
        if gmap[name].windowed:
            runs.append(GroupRun(name, run["year"], cal[run["start"]].date(), cal[last].date(),
                                 run["value"], values[name][last], running=True))  # fmt: skip
    trades.sort(key=lambda x: (x.entry_date, x.leg))
    runs.sort(key=lambda r: (r.start_date, depth_of[r.group]))

    nav_s = pd.Series(values[REST], index=cal)
    summaries = group_summaries(
        names, gmap, legs, values, cal, runs, missing, assumed, fill_missing
    )
    leg_missing, leg_filled, fill_notes = missing_notes(
        legs, gmap, trades, missing, leg_years, assumed
    )
    filled_calendar = sorted(
        {y for t in trades if t.synthetic for y in range(t.entry_date.year, t.exit_date.year + 1)}
    )
    result = Result(
        nav=nav_s,
        exposure=pd.Series(exposure, index=cal),
        trades=trades,
        metrics=metrics(nav_s, cash_rate_pct),
        yearly=yearly_returns(nav_s),
        legs=[
            leg_summary(
                leg,
                k,
                trades,
                len(leg_years[k]),
                sorted(leg_missing.get(k, ())),
                leg_filled[k],
                assumed[k] * 100 if assumed[k] is not None else None,
                guard_skipped[k],
            )  # fmt: skip
            for k, leg in enumerate(legs)
        ],
        fill_notes=fill_notes,
        filled_years=filled_calendar,
        warnings=warnings + shortfall_notes(shortfalls, trades, runs, legs, gmap),
        groups=summaries,
        group_runs=runs,
    )
    # Vergleichswerte „kaufen und halten“; der erste füllt auch die älteren benchmark-Felder
    wanted = dict(benchmarks or {})
    if benchmark is not None:
        wanted = {"": benchmark, **wanted}
    for symbol, series in wanted.items():
        if series is not None and not series.empty:
            if (c := compare_to(symbol, series, nav_s, cash_rate_pct)) is not None:
                result.comparisons.append(c)
    if result.comparisons:
        first = result.comparisons[0]
        result.benchmark, result.benchmark_metrics = first.nav, first.metrics
        result.benchmark_yearly = first.yearly
    return result

