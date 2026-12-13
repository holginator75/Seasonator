"""US-Wahlzyklus (Präsidentschaftszyklus) für die Saison-Auswertung.

Jedes Jahr gehört zu einer von vier Phasen: Wahljahr (durch 4 teilbar, z. B. 2024), Nachwahljahr
(2025), Midterm-Jahr (2026, Kongresswahlen zur Halbzeit) und Vorwahljahr (2027). Maßgeblich ist
das Jahr des Einstiegs; ein Zeitraum über den Jahreswechsel (z. B. 16.12.–14.02.) zählt also zur
Phase des Dezembers.

Die Auswahl ist eine Menge von Phasen-Schlüsseln; `None` heißt „alle Jahre“.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from seasonator.seasonal_base import Prices, close_prices
from seasonator.seasonal_exits import ExitRule
from seasonator.seasonal_years import Stats, summarize, year_results


@dataclass(frozen=True)
class Phase:
    key: str  # Query-Parameter `zyklus`
    label: str
    offset: int  # Jahr mod 4
    hint: str
    short: str  # im Jahresplan („nur Midterm/Vorwahl“)


PHASES: tuple[Phase, ...] = (
    Phase("wahl", "Wahljahr", 0, "Präsidentschaftswahl im November (2016, 2020, 2024 …)", "Wahl"),
    Phase("nachwahl", "Nachwahljahr", 1, "erstes Amtsjahr (2017, 2021, 2025 …)", "Nachwahl"),
    Phase(
        "midterm", "Midterm-Jahr", 2, "Kongresswahlen zur Halbzeit (2018, 2022, 2026 …)", "Midterm"
    ),
    Phase("vorwahl", "Vorwahljahr", 3, "Jahr vor der Wahl (2019, 2023, 2027 …)", "Vorwahl"),
)
BY_KEY = {p.key: p for p in PHASES}


def phase_of(year: int) -> Phase:
    return PHASES[year % 4]


def parse_phases(values: Iterable[str]) -> frozenset[str] | None:
    """Query-Werte → Auswahl. Keine Angabe oder alle vier → None (alle Jahre)."""
    chosen = {v.strip() for v in values if v.strip()}
    unknown = chosen - BY_KEY.keys()
    if unknown:
        raise ValueError(f"Unbekannte Phase im Wahlzyklus: {', '.join(sorted(unknown))}")
    if not chosen or chosen == BY_KEY.keys():
        return None
    return frozenset(chosen)


def keeps(year: int, phases: frozenset[str] | None) -> bool:
    return phases is None or phase_of(year).key in phases


def filter_years(years: Iterable[int], phases: frozenset[str] | None) -> list[int]:
    return [y for y in years if keeps(y, phases)]


def to_field(phases: frozenset[str] | None) -> str:
    """Auswahl als ein Feld (Saison-Strategie, Feld `c`): „midterm,vorwahl“; leer = alle."""
    return "" if phases is None else ",".join(p.key for p in PHASES if p.key in phases)


def from_field(text: str | None) -> frozenset[str] | None:
    return parse_phases((text or "").split(","))


def keys(phases: frozenset[str] | None) -> list[str]:
    """Auswahl in fester Reihenfolge, z. B. für wiederholte Query-Parameter; leer = alle."""
    return [] if phases is None else [p.key for p in PHASES if p.key in phases]


def tag(phases: frozenset[str] | None) -> str:
    """Kurzform für den Jahresplan: „nur Midterm/Vorwahl“; leer bei allen Jahren."""
    if phases is None:
        return ""
    return "nur " + "/".join(p.short for p in PHASES if p.key in phases)


def describe(phases: frozenset[str] | None) -> str:
    """Kurztext der Auswahl, z. B. „Wahljahr, Vorwahljahr“; leer bei allen Jahren."""
    if phases is None:
        return ""
    return ", ".join(p.label for p in PHASES if p.key in phases)


@dataclass
class PhaseRow:
    phase: Phase | None  # None = alle Jahre
    stats: Stats
    years: list[int]


def phase_comparison(
    df: Prices,
    start: tuple[int, int],
    end: tuple[int, int],
    first_year: int | None,
    last_year: int | None,
    direction: int,
    rule: ExitRule,
) -> list[PhaseRow]:
    """Kennzahlen je Phase des Wahlzyklus und für alle Jahre (gleiche Ausstiegsregeln)."""
    prices = close_prices(df)
    if prices.empty:
        return []
    lo = max(first_year or prices.index[0].year, prices.index[0].year)
    hi = min(last_year or prices.index[-1].year, prices.index[-1].year)
    results = year_results(df, range(lo, hi + 1), start, end, direction, rule)
    done = [r for r in results if not r.running]
    rows = [PhaseRow(None, summarize(results), sorted(r.year for r in done))]
    for phase in PHASES:
        mine = [r for r in results if phase_of(r.year) is phase]
        rows.append(PhaseRow(phase, summarize(mine), sorted(r.year for r in mine if not r.running)))
    return rows
