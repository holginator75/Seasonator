"""Ausstiege im Vergleich.

- `exit_comparison`: eine Ausstiegsregel über mehrere Stufen, die übrigen Regeln bleiben fest.
- `exit_date_comparison`: derselbe Zeitraum mit einem um einige Kalendertage früheren oder
  späteren Ausstiegstag (wie empfindlich ist das Ergebnis gegen den genauen Tag?).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from datetime import timedelta

from seasonator.seasonal import (
    REFERENCE_YEAR,
    Prices,
    Stats,
    YearResult,
    as_bars,
    close_prices,
    on_year,
    season_medians,
    summarize,
    year_results,
)
from seasonator.seasonal_cycle import filter_years
from seasonator.seasonal_exits import REASON_OF, ExitRule

STOP_LEVELS = tuple(range(1, 21))  # % unter (Short: über) dem Einstieg
TAKE_PROFIT_LEVELS = (2, 3, 4, 5, 6, 8, 10, 12, 15, 20, 25, 30)  # % Gewinn
TRAILING_LEVELS = (2, 3, 4, 5, 6, 8, 10, 12, 15, 20)  # % Abstand zum Hoch seit Einstieg
BREAKEVEN_LEVELS = (1, 2, 3, 4, 5, 6, 8, 10, 15)  # % Gewinn, ab dem der Stop auf Einstand liegt
TIME_STOP_LEVELS = (3, 5, 8, 10, 15, 20, 30, 40)  # Handelstage nach dem Einstieg
TREND_LEVELS = (5, 10, 20, 30, 50)  # Tage des gleitenden Durchschnitts
SEASON_TARGET_LEVELS = (50, 75, 100, 125, 150, 200)  # % des Medians der Vorjahre
PARTIAL_LEVELS = (2, 3, 4, 5, 6, 8, 10, 12, 15, 20)  # % Gewinn für den Teilverkauf
EXIT_SHIFTS = (-15, -10, -5, -3, 0, 3, 5, 10, 15)  # Kalendertage früher (−) / später (+)

LEVELS: dict[str, tuple[int, ...]] = {
    "stop_pct": STOP_LEVELS,
    "take_profit_pct": TAKE_PROFIT_LEVELS,
    "trailing_pct": TRAILING_LEVELS,
    "breakeven_pct": BREAKEVEN_LEVELS,
    "time_stop_days": TIME_STOP_LEVELS,
    "trend_days": TREND_LEVELS,
    "season_target_pct": SEASON_TARGET_LEVELS,
    "partial_pct": PARTIAL_LEVELS,
}


@dataclass
class ExitRow:
    """Eine Stufe des Vergleichs; `level` None = ohne diese Regel (Vergleichsbasis)."""

    level: float | None
    stats: Stats
    triggered: int = 0  # Jahre, in denen diese Regel den Ausstieg ausgelöst hat
    better: int = 0  # Jahre mit höherer Rendite als ohne die Regel
    worse: int = 0  # Jahre mit niedrigerer Rendite als ohne die Regel
    delta_mean: float = math.nan  # Ø Rendite minus Ø Rendite ohne die Regel (Prozentpunkte)


@dataclass
class ShiftRow:
    """Ausstieg um `offset` Kalendertage verschoben; 0 = gewählter Ausstiegstag."""

    offset: int
    end: tuple[int, int]  # (Monat, Tag) des verschobenen Ausstiegs
    stats: Stats
    better: int = 0  # Jahre mit höherer Rendite als am gewählten Ausstiegstag
    worse: int = 0
    delta_mean: float = math.nan  # Ø Rendite minus Ø Rendite am gewählten Tag (Prozentpunkte)


def _versus(results: list[YearResult], base: dict[int, float]) -> tuple[int, int, float]:
    """Jahre besser / schlechter als die Vergleichsbasis und Ø Unterschied der Rendite."""
    diffs = [r.return_pct - base[r.year] for r in results if not r.running and r.year in base]
    better = sum(1 for d in diffs if d > 1e-9)
    worse = sum(1 for d in diffs if d < -1e-9)
    return better, worse, sum(diffs) / len(diffs) if diffs else math.nan


def _year_range(
    bars: Prices,
    first_year: int | None,
    last_year: int | None,
    phases: frozenset[str] | None = None,
) -> list[int]:
    prices = close_prices(bars)
    lo = max(first_year or prices.index[0].year, prices.index[0].year)
    hi = min(last_year or prices.index[-1].year, prices.index[-1].year)
    return filter_years(range(lo, hi + 1), phases)


def _triggered(result: YearResult, field: str) -> bool:
    """Hat die Regel `field` in diesem Jahr ausgelöst?"""
    if field == "partial_pct":
        return result.partial_date is not None
    return result.exit_reason == REASON_OF[field]


def exit_comparison(
    df,
    start: tuple[int, int],
    end: tuple[int, int],
    first_year: int | None = None,
    last_year: int | None = None,
    direction: int = 1,
    field: str = "stop_pct",
    base: ExitRule | None = None,
    levels: tuple[float, ...] | None = None,
    phases: frozenset[str] | None = None,
) -> list[ExitRow]:
    """Kennzahlen ohne die Regel `field` und je Stufe (gleiche Jahre wie die Auswertung).

    Die anderen Regeln aus `base` gelten in jeder Zeile unverändert.
    """
    if field not in LEVELS:
        raise ValueError(f"Unbekannte Ausstiegsregel: {field}")
    bars = as_bars(df)
    if close_prices(bars).empty:
        return []
    years = _year_range(bars, first_year, last_year, phases)
    base = base or ExitRule()
    # Median der Vorjahre für das Saisonziel: hängt nicht von der Stufe ab, also nur einmal
    needs_median = field == "season_target_pct" or base.season_target_pct
    medians = season_medians(bars, start, end, direction) if needs_median else {}
    rows: list[ExitRow] = []
    reference: dict[int, float] = {}
    for level in (None, *(levels or LEVELS[field])):
        rule = replace(base, **{field: level})
        results = year_results(bars, years, start, end, direction, rule, medians)
        if level is None:
            reference = {r.year: r.return_pct for r in results if not r.running}
        done = [r for r in results if not r.running]
        better, worse, delta = _versus(results, reference)
        rows.append(
            ExitRow(
                level=level,
                stats=summarize(results),
                triggered=sum(1 for r in done if level is not None and _triggered(r, field)),
                better=better,
                worse=worse,
                delta_mean=delta,
            )
        )
    return rows


def shift_day(md: tuple[int, int], days: int) -> tuple[int, int]:
    """(Monat, Tag) um Kalendertage verschieben (über den Jahreswechsel hinweg)."""
    shifted = on_year(md, REFERENCE_YEAR) + timedelta(days=days)
    return shifted.month, shifted.day


def _span(start: tuple[int, int], end: tuple[int, int]) -> int:
    """Länge des Zeitraums in Kalendertagen (Schaltjahr als Bezug)."""
    return (on_year(end, REFERENCE_YEAR) - on_year(start, REFERENCE_YEAR)).days % 366


def exit_date_comparison(
    df,
    start: tuple[int, int],
    end: tuple[int, int],
    first_year: int | None = None,
    last_year: int | None = None,
    direction: int = 1,
    rule: ExitRule | None = None,
    offsets: tuple[int, ...] = EXIT_SHIFTS,
    phases: frozenset[str] | None = None,
) -> list[ShiftRow]:
    """Kennzahlen mit verschobenem Ausstiegstag; Einstieg und Ausstiegsregeln bleiben gleich.

    Gerechnet wird nur mit Jahren, die bei jeder Verschiebung abgeschlossen sind, damit alle
    Zeilen dieselben Jahre vergleichen. Verschiebungen, die den Zeitraum auf unter einen Tag
    kürzen oder über ein Jahr dehnen würden, entfallen.
    """
    bars = as_bars(df)
    if close_prices(bars).empty:
        return []
    years = _year_range(bars, first_year, last_year, phases)
    span = _span(start, end)
    rule = rule or ExitRule()
    runs: dict[int, list[YearResult]] = {}
    for offset in sorted({0, *offsets}):
        if 0 < span + offset < 366:
            shifted = shift_day(end, offset)
            runs[offset] = year_results(bars, years, start, shifted, direction, rule)
    if 0 not in runs:
        return []
    common = set.intersection(*({r.year for r in res if not r.running} for res in runs.values()))
    reference = {r.year: r.return_pct for r in runs[0] if r.year in common}
    rows: list[ShiftRow] = []
    for offset, results in runs.items():
        kept = [r for r in results if r.year in common]
        better, worse, delta = _versus(kept, reference)
        rows.append(ShiftRow(offset, shift_day(end, offset), summarize(kept), better, worse, delta))
    return rows
