"""Aufbau einer saisonalen Strategie: Stränge (`Group`) und Positionen (`Leg`) als Baum.

Beschreibung des Baums und der Regeln: siehe `seasonal_strategy`. Hier liegen die Bausteine,
ihre Prüfung (`validate`), die Hinweise auf Überschneidungen (`overlaps`) und die Termine der
Simulation (`trading_calendar`, `schedule`).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from seasonator.seasonal_base import on_year
from seasonator.seasonal_cycle import keeps
from seasonator.seasonal_exits import ExitRule

REST = ""  # Wurzel: das Konto


@dataclass(frozen=True)
class Group:
    name: str
    weight: float  # Anteil am übergeordneten Strang, 0–1
    parent: str = REST
    start: tuple[int, int] | None = None  # (Monat, Tag); None = dauerhaft
    end: tuple[int, int] | None = None

    @property
    def windowed(self) -> bool:
        return self.start is not None and self.end is not None

    @property
    def wraps(self) -> bool:
        return self.windowed and self.end < self.start


@dataclass(frozen=True)
class Leg:
    symbol: str
    start: tuple[int, int]  # (Monat, Tag)
    end: tuple[int, int]
    weight: float  # Anteil am übergeordneten Strang (bzw. Konto), 0–1
    parent: str = REST
    stop: float | None = None  # Stop Loss in % unter dem Einstiegskurs
    take_profit: float | None = None  # Gewinnziel in % über dem Einstiegskurs
    trailing: float | None = None  # Trailing Stop in % unter dem Hoch seit Einstieg
    breakeven: float | None = None  # ab diesem Gewinn in % Stop auf Einstand
    time_stop: int | None = None  # Handelstage, nach denen die Position im Plus sein muss
    guard: str | None = None  # Crash-Schutz (`seasonal_guard.TREND`/`MARKET`), None = ohne
    cycle: frozenset[str] | None = None  # Wahlzyklus (`seasonal_cycle`), None = alle Jahre

    @property
    def wraps(self) -> bool:
        return self.end < self.start

    def trades_in(self, year: int) -> bool:
        """Wird die Position im Jahr `year` (Jahr des Einstiegs) laut Wahlzyklus gekauft?"""
        return keeps(year, self.cycle)

    @property
    def rule(self) -> ExitRule:
        return ExitRule(self.stop, self.take_profit, self.trailing, self.breakeven, self.time_stop)


def _days(start: tuple[int, int], end: tuple[int, int]) -> np.ndarray:
    """Tage des Referenzjahres 2001 im Zeitraum (Maske über 365 Tage)."""
    days = pd.date_range("2001-01-01", "2001-12-31")
    s, e = pd.Timestamp(on_year(start, 2001)), pd.Timestamp(on_year(end, 2001))
    return np.asarray((days >= s) | (days <= e) if end < start else (days >= s) & (days <= e))


def _occupancy(node: Group | Leg) -> np.ndarray:
    if isinstance(node, Group) and not node.windowed:
        return np.ones(365, dtype=bool)
    return _days(node.start, node.end)


def depth(groups: dict[str, Group], name: str) -> int:
    d = 0
    while name != REST:
        name = groups[name].parent
        d += 1
    return d


def path(groups: dict[str, Group], name: str) -> list[str]:
    out = []
    while name != REST:
        out.append(name)
        name = groups[name].parent
    return out[::-1]


def label(groups: dict[str, Group], leg: Leg) -> str:
    return " › ".join([*path(groups, leg.parent), leg.symbol])


def effective(groups: list[Group]) -> list[Group]:
    """Stränge ohne eigenen Zeitraum übernehmen den des nächsten übergeordneten Strangs mit
    Zeitraum (sie bestehen dann nur, solange dieser besteht). Setzt gültige Zuordnung voraus."""
    by_name = {g.name: g for g in groups}
    out = []
    for g in groups:
        name = g.parent
        while not g.windowed and name != REST:
            parent = by_name[name]
            if parent.windowed:
                g = Group(g.name, g.weight, g.parent, parent.start, parent.end)
            name = parent.parent
        out.append(g)
    return out


def validate(groups: list[Group], legs: list[Leg]) -> list[str]:
    """Fehler im Aufbau (unbekannte oder doppelte Namen, Kreise, Zeiträume außerhalb)."""
    errors = []
    by_name: dict[str, Group] = {}
    for g in groups:
        if not g.name:
            errors.append("Strang ohne Namen")
        elif g.name in by_name:
            errors.append(f"Strang „{g.name}“ doppelt")
        by_name[g.name] = g
        if (g.start is None) != (g.end is None):
            errors.append(f"Strang „{g.name}“: Beginn und Ende angeben oder beide leer lassen")
        if g.windowed and g.start == g.end:
            errors.append(f"Strang „{g.name}“: Beginn und Ende am selben Tag")
    if errors:
        return errors
    for g in groups:
        seen, name = set(), g.parent
        while name != REST:
            if name not in by_name:
                errors.append(f"Strang „{g.name}“: übergeordneter Strang „{name}“ fehlt")
                break
            if name in seen or name == g.name:
                errors.append(f"Strang „{g.name}“: Kreis in der Zuordnung")
                break
            seen.add(name)
            name = by_name[name].parent
    for leg in legs:
        if leg.parent != REST and leg.parent not in by_name:
            errors.append(f"{leg.symbol}: Strang „{leg.parent}“ fehlt")
    if errors:
        return errors
    # Zeiträume müssen in den Zeitraum aller übergeordneten Stränge passen
    groups = effective(groups)
    by_name = {g.name: g for g in groups}
    for node in [*groups, *legs]:
        own = _occupancy(node)
        name = node.parent
        while name != REST:
            parent = by_name[name]
            if parent.windowed and (own & ~_days(parent.start, parent.end)).any():
                who = node.name if isinstance(node, Group) else node.symbol
                errors.append(
                    f"„{who}“ liegt teilweise außerhalb des Zeitraums von Strang „{parent.name}“"
                )
                break
            name = parent.parent
    return errors


def _without_last_day(node: Group | Leg) -> np.ndarray:
    mask = _occupancy(node).copy()
    if not (isinstance(node, Group) and not node.windowed):
        mask[on_year(node.end, 2001).timetuple().tm_yday - 1] = False
    return mask


def overlaps(groups: list[Group], legs: list[Leg]) -> list[str]:
    """Hinweise, an welchen Tagen die Anteile innerhalb eines Strangs über 100 % liegen."""
    by_parent: dict[str, list[Group | Leg]] = {}
    for node in [*effective(groups), *legs]:
        by_parent.setdefault(node.parent, []).append(node)
    days = pd.date_range("2001-01-01", "2001-12-31")
    notes = []
    for parent, children in by_parent.items():
        # Am letzten Tag wird zuerst verkauft: ein Ende am Tag eines anderen Beginns überschneidet
        # sich nicht.
        load = sum(_without_last_day(c) * c.weight for c in children)
        over = days[load > 1.0001]
        if len(over):
            where = f"{parent}: " if parent else ""
            notes.append(
                f"{where}Anteile zusammen über 100 % zwischen {over[0]:%d.%m.} und "
                f"{over[-1]:%d.%m.} (höchstens {load.max() * 100:.0f} %) – verwendet wird nur "
                "das freie Geld."
            )
    return notes


def first_full_year(prices: dict[str, pd.Series]) -> int:
    """Erstes Jahr, ab dem alle Werte Kurse haben (Datenbeginn bis 10. Januar zählt mit)."""
    year = 0
    for s in prices.values():
        first = s.index[0]
        y = first.year if (first.month, first.day) <= (1, 10) else first.year + 1
        year = max(year, y)
    return year


def trading_calendar(
    prices: dict[str, pd.Series], first_year: int, last_year: int
) -> pd.DatetimeIndex:
    end = min(min(s.index[-1] for s in prices.values()), pd.Timestamp(last_year, 12, 31))
    return pd.bdate_range(pd.Timestamp(first_year, 1, 1), end)


def aligned(s: pd.Series, cal: pd.DatetimeIndex) -> np.ndarray:
    return s.reindex(s.index.union(cal)).ffill().reindex(cal).to_numpy(dtype=float)


def schedule(
    start: tuple[int, int],
    end: tuple[int, int],
    cal: pd.DatetimeIndex,
    first_year: int,
    last_year: int,
) -> list[tuple[int, int, int]]:
    """(Jahr, Index Beginn, Index Ende) im Kalender; Ende −1 = über das Ende hinaus."""
    out = []
    wraps = end < start
    for year in range(first_year, last_year + 1):
        entry_target = pd.Timestamp(on_year(start, year))
        exit_target = pd.Timestamp(on_year(end, year + 1 if wraps else year))
        i = int(cal.searchsorted(entry_target, side="left"))
        if i >= len(cal):
            continue
        j = int(cal.searchsorted(exit_target, side="right")) - 1
        if exit_target > cal[-1]:
            j = -1
        elif j <= i:
            continue
        out.append((year, i, j))
    return out
