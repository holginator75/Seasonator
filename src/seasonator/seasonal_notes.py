"""Hinweistexte zur Strategie-Simulation: fehlende Kurse, aufgefüllte Jahre, zu wenig Geld."""

from __future__ import annotations

from datetime import date

import numpy as np

from seasonator.seasonal_plan import Group, Leg, label
from seasonator.seasonal_results import GroupRun, Trade


def _de(value: float, digits: int = 1) -> str:
    return f"{value:.{digits}f}".replace(".", ",")


def shortfall_notes(
    shortfalls: dict[str, list[float]],
    trades: list[Trade],
    runs: list[GroupRun],
    legs: list[Leg],
    gmap: dict[str, Group],
) -> list[str]:
    """Eine Zeile je Position oder Strang, die beim Einstieg nicht den vollen Anteil bekam.

    Ursache: Laufende Positionen haben sich seit ihrem Kauf anders entwickelt als der Rest ihres
    Strangs. Steigt ihr Anteil (z. B. von 66,7 % auf 67,6 %), bleibt für eine neue Position weniger
    freies Geld als geplant. Verwendet wird dann nur das freie Geld, ohne Kredit.
    """
    planned = {label(gmap, leg): leg.weight for leg in legs}
    planned |= {f"Strang {g.name}": g.weight for g in gmap.values()}
    counts: dict[str, int] = {}
    for t in trades:
        key = label(gmap, legs[t.leg])
        counts[key] = counts.get(key, 0) + 1
    for r in runs:
        counts[f"Strang {r.group}"] = counts.get(f"Strang {r.group}", 0) + 1
    notes = []
    for who, got in shortfalls.items():
        notes.append(
            f"{who} ({_de(planned[who] * 100)} % geplant): in {len(got)} von "
            f"{max(counts.get(who, 0), len(got))} Jahren etwas weniger investiert – im Schnitt "
            f"{_de(float(np.mean(got)))} %, mindestens {_de(min(got))} %."
        )
    return notes


def years_text(years: list[int]) -> str:
    """[2000, 2001, 2002, 2005] → „2000–2002, 2005“."""
    if not years:
        return ""
    parts, start, prev = [], years[0], years[0]
    for y in years[1:] + [None]:
        if y is not None and y == prev + 1:
            prev = y
            continue
        parts.append(str(start) if start == prev else f"{start}–{prev}")
        if y is not None:
            start = prev = y
    return ", ".join(parts)


def filled_note(years: list[int]) -> str | None:
    """Bemerkung für den Jahresplan: Jahre mit angenommener Ø-Rendite."""
    return f"Ø angenommen {years_text(years)}" if years else None


def coverage_note(total: int, missing: list[int], first_year: int | None = None) -> str | None:
    """Kurze Bemerkung für den Jahresplan, wenn nicht alle Jahre ausgewertet wurden."""
    if not missing:
        return None
    used = total - len(missing)
    if used <= 0:
        return "keine Kurse im Zeitraum"
    if first_year is not None and missing == list(range(first_year, first_year + len(missing))):
        return f"erst ab {missing[-1] + 1} ({used} von {total} J.)"
    return f"{used} von {total} Jahren"


def missing_notes(
    legs: list[Leg],
    gmap: dict[str, Group],
    trades: list[Trade],
    missing: list[tuple[int, int, date]],
    leg_years: dict[int, set[int]],
    assumed: dict[int, float | None],
) -> tuple[dict[int, set[int]], dict[int, list[int]], list[str]]:
    """Jahre ohne Kurse je Position: (fehlende Jahre, mit Ø aufgefüllte Jahre, Hinweistexte)."""
    leg_missing: dict[int, set[int]] = {}
    for k, y, _d in missing:
        leg_missing.setdefault(k, set()).add(y)
    leg_filled = {
        k: sorted({t.year for t in trades if t.leg == k and t.synthetic}) for k in range(len(legs))
    }
    fill_notes = []
    for k, leg in enumerate(legs):
        if not leg_missing.get(k):
            continue
        years = years_text(sorted(leg_missing[k]))
        if leg_filled[k]:
            used = len(leg_years[k]) - len(leg_missing[k])
            mean = _de(assumed[k] * 100, 2)
            fill_notes.append(
                f"{label(gmap, leg)}: {years} ohne Kurse – angenommen Ø {mean} % je Jahr "
                f"(aus {used} Jahren mit Kursen)."
            )
        else:
            fill_notes.append(
                f"{label(gmap, leg)}: {years} ohne Kurse – Anteil blieb als Geld liegen."
            )
    return leg_missing, leg_filled, fill_notes
