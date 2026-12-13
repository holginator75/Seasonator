"""Karte „Crash-Indikatoren im Verlauf“ der Saisonalität (per HTMX nachgeladen): Kursverlauf eines
Jahres rund um den Zeitraum mit den Warnphasen aller Indikatoren und eine Übersicht je Jahr.
Rechnung in `seasonal_indicators`, Daten aus `seasonal_data.load_indicator_inputs`.
"""

from __future__ import annotations

from collections.abc import Callable
from urllib.parse import urlencode

import pandas as pd
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session, sessionmaker

from seasonator import seasonal, seasonal_cycle, seasonal_indicators
from seasonator.config import Config
from seasonator.seasonal_data import load_indicator_inputs, load_series
from seasonator.seasonal_watchlist import all_watches
from seasonator.storage.history_store import HistoryStore
from seasonator.web.seasonal import (
    CYCLE_PARAM,
    EXIT_OPTIONS,
    cycle_query,
    cycle_values,
    parse_rule,
)

YEAR_PARAM = "ind_jahr"
# Parameter der Seite Saisonalität, die die Auswertung bestimmen (werden durchgereicht)
PAGE_PARAMS = ("symbol", "ticker", "von", "bis", "jahr_von", "jahr_bis", "richtung", "historie",
               *(o.key for o in EXIT_OPTIONS))  # fmt: skip


def _round(s: pd.Series, digits: int = 2) -> list[float | None]:
    return [None if pd.isna(v) else round(float(v), digits) for v in s]


def chart_data(view: seasonal_indicators.YearView) -> dict:
    """Kurs, 200-Tage-Schnitt, Zeitraum und Warnphasen (Zeilen von oben nach unten)."""
    x = [d.strftime("%Y-%m-%d") for d in view.close.index]
    rows = list(reversed(view.rows))  # Plotly zeichnet die erste Zeile unten
    return {
        "x": x,
        "close": _round(view.close),
        "sma": _round(view.sma),
        "window": [view.entry.isoformat(), view.exit.isoformat()],
        "labels": [r.indicator.short for r in rows],
        "z": [[int(v) for v in r.warning.reindex(view.close.index, fill_value=False)]
              for r in rows],  # fmt: skip
    }


def register_indicators(
    app: FastAPI,
    config: Config,
    render: Callable[..., HTMLResponse],
    sessions: sessionmaker[Session],
) -> None:
    store = HistoryStore(config.data_dir / "history")

    @app.get("/saison/indikatoren", response_class=HTMLResponse)
    def indicators_card(request: Request):
        p = request.query_params
        page = {k: p[k] for k in PAGE_PARAMS if p.get(k)}
        with sessions() as s:
            listed = all_watches(s)
        watch = seasonal.watch_for(page.get("ticker") or page.get("symbol", ""), listed)
        context: dict = {"error": None, "watch": watch}
        try:
            start = seasonal.parse_day(page.get("von", ""))
            end = seasonal.parse_day(page.get("bis", ""))
            rule = parse_rule(dict(p))
        except ValueError as exc:
            context["error"] = f"Zeitraum oder Ausstiegsregeln ungültig: {exc}"
            return render(request, "_seasonal_indicators.html", **context)
        loaded = load_series(store, watch, proxy=page.get("historie") != "echt")
        if loaded is None:
            context["error"] = f"Keine Kursdaten für {watch.data_symbol}."
            return render(request, "_seasonal_indicators.html", **context)
        first = int(page["jahr_von"]) if page.get("jahr_von", "").isdigit() else None
        last = int(page["jahr_bis"]) if page.get("jahr_bis", "").isdigit() else None
        direction = -1 if page.get("richtung") == "short" else 1
        cycle = cycle_values(p.getlist(CYCLE_PARAM))
        phases = seasonal_cycle.parse_phases(cycle)
        analysis = seasonal.analyze(
            loaded.bars, start, end, first, last, direction, rule=rule, phases=phases
        )
        years = sorted(r.year for r in analysis.results)
        if not years:
            context["error"] = "Keine Jahre mit Kursen im gewählten Zeitraum."
            return render(request, "_seasonal_indicators.html", **context)
        selected = p.get(YEAR_PARAM, "")
        year = int(selected) if selected.isdigit() and int(selected) in years else years[-1]
        inputs = load_indicator_inputs(store, loaded.series)
        indicators = seasonal_indicators.build(inputs)
        view = seasonal_indicators.year_view(
            indicators, loaded.series, start, end, year, analysis.results
        )

        def query(y: int) -> str:
            return urlencode([*(page | {YEAR_PARAM: y}).items(), *cycle_query(cycle)])

        def page_link(y: int) -> str:
            return "saison?" + query(y) + "#indikatoren"

        def card_link(y: int) -> str:
            return "saison/indikatoren?" + query(y)

        index = years.index(year)
        context |= {
            "view": view,
            "indicators": indicators,
            "missing": inputs.missing,
            "years": [(y, card_link(y), page_link(y)) for y in reversed(years)],
            "prev": (card_link(years[index - 1]), page_link(years[index - 1])) if index else None,
            "next": (card_link(years[index + 1]), page_link(years[index + 1]))
            if index + 1 < len(years)
            else None,
            "overview": [
                (row, card_link(row.result.year), page_link(row.result.year))
                for row in reversed(seasonal_indicators.overview(indicators, analysis.completed))
            ],
            "chart": chart_data(view),
            "wraps": end < start,
        }
        return render(request, "_seasonal_indicators.html", **context)
