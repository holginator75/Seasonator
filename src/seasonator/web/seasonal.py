"""Seite „Saisonalität“: feste Ein-/Ausstiegstage je Jahr für die Werte der Merkliste."""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from urllib.parse import urlencode

import pandas as pd
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session, sessionmaker

from seasonator import seasonal, seasonal_compare, seasonal_cycle
from seasonator.config import Config
from seasonator.seasonal_compare import ExitRow, ShiftRow
from seasonator.seasonal_data import Prices, load_series  # noqa: F401 (Re-Export)
from seasonator.seasonal_watchlist import all_watches
from seasonator.storage.history_store import HistoryStore
from seasonator.web.seasonal_params import (  # noqa: F401 (Re-Export für andere Seiten)
    CURVE_PARAMS,
    CYCLE_PARAM,
    EXIT_LABELS,
    EXIT_OPTIONS,
    HISTORY,
    ExitOption,
    curve_symbols,
    cycle_query,
    cycle_values,
    parse_days,
    parse_pct,
    parse_rule,
    parse_stop,
)

MONTHS = ("Jan", "Feb", "Mär", "Apr", "Mai", "Jun", "Jul", "Aug", "Sep", "Okt", "Nov", "Dez")


def _shift_label(offset: int) -> str:
    return "gewählt" if offset == 0 else f"{'+' if offset > 0 else '−'}{abs(offset)} Tage"


def _shift_chart(rows: list[ShiftRow]) -> dict:
    return {
        "levels": [seasonal.format_day(r.end) for r in rows],
        "hints": [_shift_label(r.offset) for r in rows],
        "mean": [_num(r.stats.mean) for r in rows],
        "hit": [_num(r.stats.hit_rate) for r in rows],
        "worst": [_num(r.stats.worst) for r in rows],
    }


def _exit_chart(rows: list[ExitRow], unit: str = "%") -> dict:
    return {
        "levels": [("ohne" if r.level is None else f"{r.level:g} {unit}") for r in rows],
        "hints": ["" for _ in rows],
        "mean": [_num(r.stats.mean) for r in rows],
        "hit": [_num(r.stats.hit_rate) for r in rows],
        "worst": [_num(r.stats.worst) for r in rows],
    }


def _num(value: float) -> float | None:
    return None if value is None or not math.isfinite(value) else round(float(value), 3)


def _xy(s: pd.Series) -> dict:
    return {"x": [d.strftime("%Y-%m-%d") for d in s.index], "y": [_num(v) for v in s]}


@dataclass
class Curve:
    """Ø-Verlauf eines Vergleichswerts für das Diagramm „Saisonaler Verlauf“."""

    symbol: str
    name: str
    path: pd.Series
    years: list[int]


def _curves(
    store: HistoryStore,
    listed: tuple[seasonal.Watch, ...],
    symbols: list[str],
    years: list[int],
    proxy: bool,
) -> tuple[list[Curve], list[str]]:
    """Vergleichswerte über dieselben Jahre wie der analysierte Wert, dazu Hinweise."""
    curves: list[Curve] = []
    notes: list[str] = []
    for symbol in symbols:
        watch = seasonal.watch_for(symbol, listed)
        loaded = load_series(store, watch, proxy=proxy)
        path, used = seasonal.seasonal_path(loaded.bars, years) if loaded else (None, [])
        if not used:
            notes.append(f"Vergleich {symbol}: keine Kurse in den Jahren dieses Verlaufs.")
            continue
        curves.append(Curve(watch.symbol, watch.name, path, used))
        if len(used) < len(years):
            notes.append(
                f"Vergleich {symbol}: Ø nur aus {len(used)} von {len(years)} Jahren "
                f"({used[0]}–{used[-1]}), für die übrigen fehlen Kurse."
            )
    return curves, notes


def _chart(analysis: seasonal.Analysis) -> dict:
    """Daten für Plotly: saisonaler Verlauf, laufendes Jahr, Rendite je Jahr, Monate."""

    series = _xy
    ref = seasonal.REFERENCE_YEAR
    start = seasonal.on_year(analysis.start, ref)
    end = seasonal.on_year(analysis.end, ref)
    windows = (
        [[f"{ref}-01-01", end.isoformat()], [start.isoformat(), f"{ref}-12-31"]]
        if analysis.wraps
        else [[start.isoformat(), end.isoformat()]]
    )
    done = analysis.completed
    equity, level = [], 100.0
    for r in done:
        level *= 1 + r.return_pct / 100
        equity.append(round(level, 2))
    return {
        "seasonal": series(analysis.seasonal),
        "current": series(analysis.current),
        "current_year": analysis.current_year,
        "previous": series(analysis.previous),
        "previous_year": analysis.previous_year,
        "windows": windows,
        "years": [r.year for r in analysis.results],
        "returns": [round(r.return_pct, 2) for r in analysis.results],
        "running": [r.running for r in analysis.results],
        "equity": {"x": [r.year for r in done], "y": equity},
    }


def _years(jahr_von: str | None, jahr_bis: str | None) -> tuple[int | None, int | None]:
    return (int(jahr_von) if jahr_von else None, int(jahr_bis) if jahr_bis else None)


def register(
    app: FastAPI,
    config: Config,
    render: Callable[..., HTMLResponse],
    sessions: sessionmaker[Session],
) -> None:
    store = HistoryStore(config.data_dir / "history")

    def watches() -> tuple[seasonal.Watch, ...]:
        with sessions() as s:
            return all_watches(s)

    def defaults(von: str | None, bis: str | None) -> tuple[str, str]:
        today = date.today()
        return (
            von or seasonal.format_day((today.month, today.day)),
            bis or seasonal.format_day(((d := today + timedelta(days=30)).month, d.day)),
        )

    @app.get("/saison", response_class=HTMLResponse)
    def seasonal_page(
        request: Request,
        symbol: str = seasonal.WATCHLIST[0].symbol,
        von: str | None = None,
        bis: str | None = None,
        jahr_von: str | None = None,
        jahr_bis: str | None = None,
        richtung: str = "long",
        ticker: str | None = None,
        historie: str = "nachbildung",
        stop: str | None = None,
        tp: str | None = None,
        trailing: str | None = None,
        breakeven: str | None = None,
        zeit: str | None = None,
        vergleich: str = "stop",
        zurueck: str | None = None,
        pos: int | None = None,
        vorlage: str | None = None,
        vorjahr: str | None = None,
    ):
        von, bis = defaults(von, bis)
        listed = watches()
        # Freier Yahoo-Ticker hat Vorrang vor der Auswahlliste
        watch = seasonal.watch_for(ticker or symbol or listed[0].symbol, listed)
        params = request.query_params
        exit_values = {o.key: (params.get(o.key) or "").strip() for o in EXIT_OPTIONS}
        cycle_raw = params.getlist(CYCLE_PARAM)
        compare = next((o for o in EXIT_OPTIONS if o.key == vergleich), EXIT_OPTIONS[0])
        context = {
            "active": "saison",
            "watchlist": listed,
            "listed": watch in listed,
            "watch": watch,
            "von": von,
            "bis": bis,
            "jahr_von": jahr_von or "",
            "jahr_bis": jahr_bis or "",
            "richtung": richtung,
            "historie": historie,
            "history_options": HISTORY,
            "stop": stop or "",
            "exit_options": EXIT_OPTIONS,
            "exit_values": exit_values,
            "compare": compare,
            "exit_labels": EXIT_LABELS,
            "min_prior_years": seasonal.MIN_PRIOR_YEARS,
            "phases_all": seasonal_cycle.PHASES,
            "cycle": [],
            "cycle_qs": "",
            # Aufruf aus der Saison-Strategie: Rückweg mit Übernahme der Einstellungen
            "back": {"zurueck": zurueck, "pos": pos, "vorlage": vorlage or ""}
            if zurueck and pos is not None
            else None,
            "real_from": None,
            "error": None,
            "analysis": None,
            "months": MONTHS,
            "ind_jahr": request.query_params.get("ind_jahr", ""),
            "show_previous": vorjahr == "1",
            "curve_params": CURVE_PARAMS,
            "curve_values": [(params.get(k) or "").strip() for k in CURVE_PARAMS],
            "curves": [],
            "curve_notes": [],
        }
        try:
            start, end = seasonal.parse_day(von), seasonal.parse_day(bis)
            first, last = _years(jahr_von, jahr_bis)
            rule = parse_rule(exit_values)
            cycle = cycle_values(cycle_raw)
            phases = seasonal_cycle.parse_phases(cycle)
        except ValueError as exc:
            known = "TT.MM" in str(exc) or "zwischen" in str(exc) or "Wahlzyklus" in str(exc)
            context["error"] = str(exc) if known else f"Ungültige Eingabe: {exc}"
            return render(request, "seasonal.html", **context)
        context["cycle"] = cycle
        context["cycle_qs"] = "".join(f"&{k}={v}" for k, v in cycle_query(cycle))
        loaded = load_series(store, watch, proxy=historie != "echt")
        if loaded is None:
            context["error"] = f"Keine Kursdaten für {watch.data_symbol} bei Yahoo."
            return render(request, "seasonal.html", **context)
        context["real_from"] = loaded.real_from
        try:
            direction = -1 if richtung == "short" else 1
            analysis = seasonal.analyze(
                loaded.bars, start, end, first, last, direction, rule=rule, phases=phases
            )
            exit_rows = seasonal_compare.exit_comparison(
                loaded.bars, start, end, first, last, direction, field=compare.field, base=rule,
                phases=phases,
            )  # fmt: skip
            shift_rows = seasonal_compare.exit_date_comparison(
                loaded.bars, start, end, first, last, direction, rule=rule, phases=phases
            )
            phase_rows = seasonal_cycle.phase_comparison(
                loaded.bars, start, end, first, last, direction, rule
            )
        except ValueError as exc:
            context["error"] = str(exc)
            return render(request, "seasonal.html", **context)
        curves, curve_notes = _curves(
            store, listed, curve_symbols(context["curve_values"], watch.symbol),
            analysis.seasonal_years, proxy=historie != "echt",
        )  # fmt: skip
        chart = _chart(analysis)
        chart["curves"] = [{"name": c.symbol, **_xy(c.path)} for c in curves]
        context |= {
            "curves": curves,
            "curve_notes": curve_notes,
            "analysis": analysis,
            "stats": analysis.stats,
            "von": seasonal.format_day(start),
            "bis": seasonal.format_day(end),
            "rows": sorted(analysis.results, key=lambda r: r.year, reverse=True),
            "monthly": [
                {k: _num(v) if isinstance(v, float) else v for k, v in m.items()}
                for m in seasonal.monthly_summary(analysis.monthly)
            ],
            "chart": chart,
            "rule": rule,
            "active_exits": [
                (o, v) for o in EXIT_OPTIONS if (v := getattr(rule, o.field)) is not None
            ],
            "exit_rows": exit_rows,
            "exit_selected": getattr(rule, compare.field),
            "exit_chart": _exit_chart(exit_rows, compare.unit),
            "shift_rows": [
                (r, _shift_label(r.offset), seasonal.format_day(r.end)) for r in shift_rows
            ],
            "shift_chart": _shift_chart(shift_rows),
            "phase_rows": phase_rows,
            "phase_of": seasonal_cycle.phase_of,
            "cycle_text": seasonal_cycle.describe(phases),
        }
        # Umschalter des Vergleichs: gleiche Auswertung, andere Regel in der Tabelle
        query = {
            "symbol": watch.symbol,
            "von": context["von"],
            "bis": context["bis"],
            "jahr_von": jahr_von or "",
            "jahr_bis": jahr_bis or "",
            "richtung": richtung,
            "historie": historie,
            **exit_values,
            **({"vorjahr": "1"} if vorjahr == "1" else {}),
            **{k: v for k, v in zip(CURVE_PARAMS, context["curve_values"], strict=True) if v},
        }
        if context["back"]:
            query |= context["back"]
        context["compare_tabs"] = [
            (o, "saison?" + urlencode(query | {"vergleich": o.key}) + context["cycle_qs"]
             + "#ausstiege")
            for o in EXIT_OPTIONS
        ]  # fmt: skip
        # Zeilen der Wahlzyklus-Tabelle: nur diese Phase auswerten (bzw. alle Jahre)
        context["phase_links"] = {
            (row.phase.key if row.phase else ""): "saison?"
            + urlencode(query | {"vergleich": compare.key})
            + (f"&{CYCLE_PARAM}={row.phase.key}" if row.phase else "")
            + "#wahlzyklus"
            for row in phase_rows
        }
        return render(request, "seasonal.html", **context)

    @app.get("/saison/alle", response_class=HTMLResponse)
    def seasonal_all(
        request: Request,
        von: str,
        bis: str,
        jahr_von: str | None = None,
        jahr_bis: str | None = None,
        richtung: str = "long",
        historie: str = "nachbildung",
        stop: str | None = None,
        tp: str | None = None,
        trailing: str | None = None,
        breakeven: str | None = None,
        zeit: str | None = None,
    ):
        """Gleiches Zeitfenster für alle Werte der Merkliste (per HTMX nachgeladen)."""
        start, end = seasonal.parse_day(von), seasonal.parse_day(bis)
        first, last = _years(jahr_von, jahr_bis)
        rule = parse_rule(dict(request.query_params))
        phases = seasonal_cycle.parse_phases(request.query_params.getlist(CYCLE_PARAM))
        rows = []
        for watch in watches():
            loaded = load_series(store, watch, proxy=historie != "echt")
            if loaded is None:
                rows.append({"watch": watch, "stats": None})
                continue
            a = seasonal.analyze(
                loaded.bars,
                start,
                end,
                first,
                last,
                -1 if richtung == "short" else 1,
                rule=rule,
                phases=phases,
            )
            rows.append(
                {
                    "watch": watch,
                    "stats": a.stats,
                    "first": min((r.year for r in a.completed), default=None),
                    "real_from": loaded.real_from,
                }
            )
        return render(
            request,
            "_seasonal_all.html",
            rows=rows,
            von=von,
            bis=bis,
            jahr_von=jahr_von or "",
            jahr_bis=jahr_bis or "",
            richtung=richtung,
            historie=historie,
            stop=stop or "",
            tp=tp or "",
            trailing=trailing or "",
            breakeven=breakeven or "",
            cycle_qs="".join(
                f"&{k}={v}"
                for k, v in cycle_query(cycle_values(request.query_params.getlist(CYCLE_PARAM)))
            ),
        )
