"""Seite „Saisonale Strategie“: Jahresplan als Baum aus Strängen und Positionen, simulieren,
speichern. Format des Query-Strings und das Zerlegen in Stränge/Positionen: `web/strategy_plan.py`.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from urllib.parse import parse_qs, urlencode

import pandas as pd
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from seasonator import seasonal, seasonal_cycle, seasonal_guard
from seasonator import seasonal_strategy as strat
from seasonator.config import Config
from seasonator.db.models import SeasonalStrategy
from seasonator.seasonal_data import load_market_warning, load_series
from seasonator.seasonal_watchlist import all_watches
from seasonator.storage.history_store import HistoryStore
from seasonator.web.seasonal import EXIT_LABELS, HISTORY
from seasonator.web.strategy_plan import (
    NOT_PLAN,
    apply_position,
    cycle_params,
    exit_fields,
    exit_params,
    exit_text,
    num,
    number,
    parse_exits,
    parse_plan,
    plan_layout,
    tree,
)

CURRENCY = "EUR"
EXAMPLE = {
    "w": ["SXR8", "PPFB"],
    "v": ["01.11.", "01.05."],
    "b": ["30.04.", "31.10."],
    "a": ["100", "100"],
    "vergleich": "SXR8",
}
FIRST_YEAR = 2000  # frühestes Auswertungsjahr
COMPARE_PARAMS = ("vergleich", "vergleich2", "vergleich3")
MISSING = {"auffuellen": "mit Ø-Rendite auffüllen", "geld": "als Geld liegen lassen"}


def seasonal_link(
    leg: strat.Leg,
    first_year: int,
    last_year: int,
    historie: str,
    back: str | None = None,
    position: int | None = None,
    template: str | None = None,
) -> str:
    """Link zur Seite Saisonalität mit Wert, Zeitraum, Jahren und Stop der Position.

    Mit `back` (Query-String der Strategie) und `position` (Nummer der Position) kann die
    Saisonalität die Einstellungen in die Strategie zurückschreiben (`/saison/uebernehmen`).
    """
    params = {
        "symbol": leg.symbol,
        "von": seasonal.format_day(leg.start),
        "bis": seasonal.format_day(leg.end),
        "jahr_von": first_year,
        "jahr_bis": last_year,
        "richtung": "long",
        "historie": historie,
        **exit_params(leg),
    }
    if back is not None and position is not None:
        params |= {"zurueck": back, "pos": position}
        if template:
            params["vorlage"] = template
    return "saison?" + urlencode([*params.items(), *cycle_params(leg)])


def _series(s, digits: int = 2) -> dict:
    return {"x": [d.strftime("%Y-%m-%d") for d in s.index], "y": [num(v, digits) for v in s]}


def register(
    app: FastAPI,
    config: Config,
    render: Callable[..., HTMLResponse],
    sessions: sessionmaker[Session],
) -> None:
    store = HistoryStore(config.data_dir / "history")

    def saved() -> list[SeasonalStrategy]:
        with sessions() as s:
            return list(s.scalars(select(SeasonalStrategy).order_by(SeasonalStrategy.name)))

    def prefix(request: Request) -> str:
        return getattr(request.state, "ingress", "")

    @app.get("/saison/strategie", response_class=HTMLResponse)
    def strategy_page(request: Request):
        p = request.query_params
        query = urlencode([(k, v) for k, v in p.multi_items() if k not in NOT_PLAN])
        with sessions() as s:
            watches = all_watches(s)
        rows, groups, legs, errors = parse_plan(p, watches)
        historie = p.get("historie", "nachbildung")
        fehlend = p.get("fehlend", "auffuellen")
        benchmark_symbol = p.get("vergleich", "SXR8")
        # Bis zu drei Vergleichswerte „kaufen und halten“ (vergleich, vergleich2, vergleich3)
        compare_symbols = list(
            dict.fromkeys(
                s for key in COMPARE_PARAMS if (s := (p.get(key, "SXR8" if key == "vergleich"
                                                       else "") or "").strip())
            )
        )  # fmt: skip
        context = {
            "active": "strategie",
            "watchlist": watches,
            "nodes": tree(rows),
            "kapital": p.get("kapital", "10000"),
            "zins": p.get("zins", "0"),
            "kosten": p.get("kosten", "0,1"),
            "jahr_von": p.get("jahr_von", ""),
            "jahr_bis": p.get("jahr_bis", ""),
            "vergleich": benchmark_symbol,
            "compare_values": [
                p.get(k, "SXR8" if k == "vergleich" else "") for k in COMPARE_PARAMS
            ],
            "compare_params": COMPARE_PARAMS,
            "historie": historie,
            "fehlend": fehlend,
            "missing_options": MISSING,
            "guard_modes": seasonal_guard.MODES,
            "phases_all": seasonal_cycle.PHASES,
            "history_options": HISTORY,
            "errors": errors,
            "result": None,
            "query": query,
            "saved": saved(),
            "saved_name": p.get("gespeichert"),
            "template_name": p.get("vorlage") or p.get("gespeichert"),
            "taken_over": p.get("uebernommen"),
            "from_link": bool(p.get("aus_link")),
            "example": urlencode(EXAMPLE, doseq=True),
        }
        if not legs or errors:
            return render(request, "strategy.html", **context)
        try:
            capital = number(p.get("kapital"), 10_000.0)
            cash_rate = number(p.get("zins"), 0.0)
            cost = number(p.get("kosten"), 0.1)
            year_from = int(p["jahr_von"]) if p.get("jahr_von") else None
            year_to = int(p["jahr_bis"]) if p.get("jahr_bis") else None
        except ValueError as exc:
            context["errors"] = [f"Ungültige Einstellung: {exc}"]
            return render(request, "strategy.html", **context)

        prices, bars, notes = {}, {}, []
        for sym in dict.fromkeys([leg.symbol for leg in legs] + compare_symbols):
            if not sym:
                continue
            watch = seasonal.watch_for(sym, watches)
            loaded = load_series(store, watch, historie != "echt", CURRENCY)
            if loaded is None:
                context["errors"].append(f"Keine Kurse in {CURRENCY} für {sym}")
                continue
            prices[sym] = loaded.series
            bars[sym] = loaded.bars
            if loaded.real_from:
                notes.append(
                    f"{sym}: vor dem {loaded.real_from:%d.%m.%Y} nachgebildet "
                    f"aus {watch.proxy_name}"
                )
            if watch.currency != CURRENCY:
                notes.append(f"{sym}: von {watch.currency} in EUR umgerechnet")
        if any(leg.symbol not in prices for leg in legs):
            return render(request, "strategy.html", **context)
        market = None
        if any(leg.guard == seasonal_guard.MARKET for leg in legs):
            market = load_market_warning(store)
            if market is None:
                context["errors"].append(
                    "Für den Schutz „Trend + Konjunktur“ fehlen S&P 500 oder Arbeitslosenquote "
                    "(Yahoo/FRED nicht erreichbar). Später erneut versuchen oder den Schutz der "
                    "Position auf „Trend des Werts“ stellen."
                )
                return render(request, "strategy.html", **context)

        warnings = strat.overlaps(groups, legs)
        this_year = datetime.now().year
        first_year = min(max(year_from or FIRST_YEAR, FIRST_YEAR), this_year)
        last_year = max(min(year_to or this_year, this_year), first_year)
        # Bausteine mit späterem Datenbeginn: in den Jahren davor bleibt ihr Anteil Geld
        for sym in dict.fromkeys(leg.symbol for leg in legs):
            start = prices[sym].index[0]
            if start > pd.Timestamp(first_year, 1, 10):
                notes.append(f"{sym}: Kurse erst ab {start:%d.%m.%Y}.")
        for sym in compare_symbols:
            if sym in prices and prices[sym].index[0] > pd.Timestamp(first_year, 1, 10):
                notes.append(
                    f"Vergleich {sym} erst ab {prices[sym].index[0]:%d.%m.%Y}, beginnt beim "
                    "damaligen Kontostand."
                )
        try:
            result = strat.simulate(
                prices,
                legs,
                first_year,
                last_year,
                capital=capital,
                cash_rate_pct=cash_rate,
                cost_pct=cost,
                benchmarks={s: prices[s] for s in compare_symbols if s in prices},
                groups=groups,
                fill_missing=fehlend != "geld",
                bars=bars,
                market_warning=market,
            )
        except ValueError as exc:
            context["errors"] = [str(exc)]
            return render(request, "strategy.html", **context)
        years = sorted(set(result.yearly.index))
        bench_yearly = result.benchmark_yearly
        eff = {g.name: g for g in strat.effective(groups)}
        top_groups = [g for g in groups if g.parent == strat.REST and not eff[g.name].windowed]
        context |= {
            "result": result,
            "m": result.metrics,
            "bm": result.benchmark_metrics,
            "legs": legs,
            "leg_labels": [strat.label(eff, leg) for leg in legs],
            "leg_exits": [exit_text(leg) for leg in legs],
            "exit_labels": EXIT_LABELS,
            "leg_links": [
                seasonal_link(
                    leg, first_year, last_year, historie, query, k, context["template_name"]
                )
                for k, leg in enumerate(legs)
            ],
            "group_rows": [
                {
                    "group": eff[g.name],
                    "path": " › ".join(strat.path(eff, g.name)),
                    "depth": strat.depth(eff, g.name),
                    "summary": result.groups[g.name],
                }
                for g in groups
            ],
            "plan": plan_layout(groups, legs, result),
            "warnings": warnings + result.warnings,
            "shortfall": any("etwas weniger investiert" in w for w in result.warnings),
            "notes": notes,
            "comparisons": result.comparisons,
            "year_rows": [
                {
                    "year": y,
                    "strategy": float(result.yearly[y]),
                    "benchmark": float(bench_yearly[y])
                    if bench_yearly is not None and y in bench_yearly
                    else None,
                    "compare": [
                        float(c.yearly[y]) if y in c.yearly else None for c in result.comparisons
                    ],
                }
                for y in reversed(years)
            ],
            "chart": {
                "nav": _series(result.nav),
                "strands": [
                    {"name": g.name, **_series(result.groups[g.name].nav)} for g in top_groups
                ],
                "benchmark": _series(result.benchmark) if result.benchmark is not None else None,
                "drawdown": _series((result.nav / result.nav.cummax() - 1) * 100),
                "benchmark_drawdown": _series(
                    (result.benchmark / result.benchmark.cummax() - 1) * 100
                )
                if result.benchmark is not None
                else None,
                "years": years,
                "yearly": [num(result.yearly[y]) for y in years],
                "benchmark_yearly": [
                    num(bench_yearly[y])
                    if bench_yearly is not None and y in bench_yearly
                    else None
                    for y in years
                ],
                "comparisons": [
                    {
                        "name": c.symbol,
                        "nav": _series(c.nav),
                        "drawdown": _series((c.nav / c.nav.cummax() - 1) * 100),
                        "yearly": [num(c.yearly[y]) if y in c.yearly else None for y in years],
                    }
                    for c in result.comparisons
                ],
            },
        }
        return render(request, "strategy.html", **context)

    @app.get("/saison/uebernehmen")
    def take_over(
        request: Request,
        zurueck: str,
        pos: int,
        symbol: str,
        von: str,
        bis: str,
        stop: str | None = None,
        tp: str | None = None,
        trailing: str | None = None,
        breakeven: str | None = None,
        zeit: str | None = None,
        vorlage: str | None = None,
    ):
        """Einstellungen der Saisonalität in die Strategie schreiben und dorthin zurück."""
        try:
            start, end = seasonal.parse_day(von), seasonal.parse_day(bis)
            cycle = seasonal_cycle.parse_phases(request.query_params.getlist("zyklus"))
            given = {"stop": stop, "tp": tp, "trailing": trailing, "breakeven": breakeven}
            rules = parse_exits(given | {"zeit": zeit}, key="param")
            query = apply_position(
                zurueck,
                pos,
                {"w": symbol, "v": seasonal.format_day(start), "b": seasonal.format_day(end)}
                | exit_fields(rules)
                | {"c": seasonal_cycle.to_field(cycle)},
            )
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        text = f"{symbol} {seasonal.format_day(start)}–{seasonal.format_day(end)}"
        text += f", {exit_text(rules | {'cycle': cycle}) or 'ohne Stop'}"
        extra = {"uebernommen": text} | ({"vorlage": vorlage} if vorlage else {})
        return RedirectResponse(
            f"{prefix(request)}/saison/strategie?{query}&{urlencode(extra)}", 303
        )

    @app.post("/saison/strategie/speichern")
    async def strategy_save(request: Request):
        form = {k: v[-1] for k, v in parse_qs((await request.body()).decode("utf-8")).items()}
        name = (form.get("name") or "").strip()[:120]
        query = form.get("query", "")
        if name and query:
            with sessions.begin() as s:
                item = s.scalar(select(SeasonalStrategy).where(SeasonalStrategy.name == name))
                if item is None:
                    item = SeasonalStrategy(name=name)
                    s.add(item)
                item.query = query
                item.updated = datetime.now(UTC)
        suffix = "&" + urlencode({"gespeichert": name}) if name else ""
        return RedirectResponse(f"{prefix(request)}/saison/strategie?{query}{suffix}", 303)

    @app.post("/saison/strategie/{item_id}/loeschen")
    def strategy_delete(request: Request, item_id: int):
        with sessions.begin() as s:
            item = s.get(SeasonalStrategy, item_id)
            if item is not None:
                s.delete(item)
        return RedirectResponse(f"{prefix(request)}/saison/gespeichert", 303)
