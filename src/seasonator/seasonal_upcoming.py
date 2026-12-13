"""Anstehende Käufe und Verkäufe gespeicherter Saison-Strategien und die gerade laufenden
Positionen (für Saison › Anstehend).

Zeitpunkte wie in der Simulation (`seasonal_strategy`): Kauf am ersten Werktag ab dem Einstiegs-
datum, Verkauf am letzten Werktag bis zum Ausstiegsdatum. Werktage = Montag bis Freitag;
Börsenfeiertage sind nicht berücksichtigt (Hinweis in der Oberfläche).

Crash-Schutz (`guard_actions`): Was laut Schutzregel jetzt zu tun ist – laufende Position bei
Warnung verkaufen, nach Entwarnung im Zeitraum wieder kaufen, anstehenden Kauf bei Warnung
aussetzen. Im Tradinator Grundlage für den Hinweis auf „Heute“; in Seasonator noch ohne
Anzeige (nächster Schritt: Hinweis unter „Anstehend“, docs/architektur.md).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from seasonator.seasonal import on_year
from seasonator.seasonal_guard import Status
from seasonator.seasonal_strategy import REST, Group, Leg, label

HORIZON_DAYS = 60  # so weit voraus zeigt „Anstehend“ Käufe und Verkäufe
TODO_DAYS = 4  # Käufe so viele Tage voraus prüft der Crash-Schutz (Freitag → Montag)


@dataclass(frozen=True)
class Plan:
    """Eine gespeicherte Strategie, schon in Stränge und Positionen zerlegt."""

    name: str
    groups: list[Group]
    legs: list[Leg]


@dataclass(frozen=True)
class Event:
    day: date
    action: str  # „Kauf“ oder „Verkauf“
    symbol: str
    path: str  # Strang › … › Wert
    weight: float  # Anteil am Konto (Produkt der Anteile entlang des Pfads), 0–1
    strategy: str
    leg: Leg


@dataclass(frozen=True)
class Holding:
    symbol: str
    path: str
    weight: float
    since: date  # Kauftag
    until: date  # geplanter Verkaufstag
    strategy: str
    leg: Leg


def account_weight(groups: list[Group], leg: Leg) -> float:
    by_name = {g.name: g for g in groups}
    weight, name = leg.weight, leg.parent
    while name != REST:
        weight *= by_name[name].weight
        name = by_name[name].parent
    return weight


def _workday(day: date, forward: bool) -> date:
    step = timedelta(days=1 if forward else -1)
    while day.weekday() >= 5:
        day += step
    return day


def buy_day(leg: Leg, year: int) -> date:
    return _workday(on_year(leg.start, year), forward=True)


def sell_day(leg: Leg, year: int) -> date:
    """Verkauf des Durchlaufs, der im Jahr `year` beginnt (bei Jahreswechsel im Folgejahr)."""
    return _workday(on_year(leg.end, year + 1 if leg.wraps else year), forward=False)


def _runs(leg: Leg, today: date) -> list[tuple[date, date]]:
    """Kauf- und Verkaufstag der Durchläufe rund um heute (Vorjahr bis nächstes Jahr); nur Jahre
    im gewählten Wahlzyklus der Position."""
    return [
        (buy_day(leg, y), sell_day(leg, y))
        for y in range(today.year - 1, today.year + 2)
        if leg.trades_in(y)
    ]


def _event_order(e: Event) -> tuple:
    # Am selben Tag erst verkaufen, dann kaufen (wie in der Simulation)
    return (e.day, e.action != "Verkauf", e.strategy, e.path)


def upcoming(plan: Plan, today: date, horizon_days: int = HORIZON_DAYS) -> list[Event]:
    groups = {g.name: g for g in plan.groups}
    last = today + timedelta(days=horizon_days)
    events = []
    for leg in plan.legs:
        path, weight = label(groups, leg), account_weight(plan.groups, leg)
        for buy, sell in _runs(leg, today):
            for day, action in ((buy, "Kauf"), (sell, "Verkauf")):
                if today <= day <= last:
                    events.append(Event(day, action, leg.symbol, path, weight, plan.name, leg))
    return sorted(events, key=_event_order)


def upcoming_all(plans: list[Plan], today: date) -> list[Event]:
    return sorted((e for p in plans for e in upcoming(p, today)), key=_event_order)


def holdings(plan: Plan, today: date) -> list[Holding]:
    groups = {g.name: g for g in plan.groups}
    out = []
    for leg in plan.legs:
        for buy, sell in _runs(leg, today):
            if buy <= today <= sell:
                path, weight = label(groups, leg), account_weight(plan.groups, leg)
                out.append(Holding(leg.symbol, path, weight, buy, sell, plan.name, leg))
    return sorted(out, key=lambda h: (h.until, h.path))


def holdings_all(plans: list[Plan], today: date) -> list[Holding]:
    return sorted((h for p in plans for h in holdings(p, today)), key=lambda h: (h.until, h.path))


SELL, BUY_AGAIN, SKIP = "verkaufen", "wieder kaufen", "nicht kaufen"


@dataclass(frozen=True)
class GuardAction:
    """Handlung laut Crash-Schutz einer Position einer verfolgten Strategie."""

    action: str  # SELL, BUY_AGAIN oder SKIP
    symbol: str
    path: str
    weight: float  # Anteil am Konto
    strategy: str
    leg: Leg
    status: Status
    day: date  # Kauf- bzw. Verkaufstag laut Plan (bei SKIP der geplante Kauf)

    @property
    def title(self) -> str:
        return {
            SELL: f"Crash-Schutz: {self.symbol} verkaufen",
            BUY_AGAIN: f"Crash-Schutz: {self.symbol} wieder kaufen",
            SKIP: f"Crash-Schutz: Kauf {self.symbol} aussetzen",
        }[self.action]

    @property
    def text(self) -> str:
        since = f" seit {self.status.since:%d.%m.%Y}" if self.status.since else ""
        share = f"{self.weight * 100:.0f} % vom Konto"
        if self.action == SELL:
            what = f"Warnung{since}. Laut Regel zum nächsten Handelsschluss verkaufen"
            what += f", Geld bis zur Entwarnung halten (Plan bis {self.day:%d.%m.%Y})"
        elif self.action == BUY_AGAIN:
            what = f"Entwarnung{since}. Laut Regel wieder kaufen (Plan bis {self.day:%d.%m.%Y})"
        else:
            what = f"Warnung{since}. Geplanten Kauf am {self.day:%d.%m.} aussetzen, kaufen "
            what += "erst nach Entwarnung"
        return f"{what} · {share} · Strategie „{self.strategy}“"


def guard_actions(
    plans: list[Plan],
    today: date,
    statuses: dict[tuple[str, str], Status],
    days: int = TODO_DAYS,
) -> list[GuardAction]:
    """Handlungen laut Crash-Schutz für laufende Positionen und Käufe der nächsten `days` Tage.

    Eine Entwarnung zählt nur, wenn davor im Zeitraum eine Warnung bestand (sie fiel dann nach
    dem Kauftag); das Programm weiß nicht, ob tatsächlich verkauft wurde.
    """
    out: dict[tuple, GuardAction] = {}
    for plan in plans:
        for h in holdings(plan, today):
            status = statuses.get((h.symbol, h.leg.guard or ""))
            if status is None or status.as_of is None:
                continue
            if status.warning:
                # Warnung schon vor dem Kauftag: laut Regel gar nicht gekauft
                started_before = status.since is not None and status.since <= h.since
                action = SKIP if started_before else SELL
            elif status.since and status.since > h.since:
                action = BUY_AGAIN
            else:
                continue
            day = h.since if action == SKIP else h.until
            act = GuardAction(action, h.symbol, h.path, h.weight, h.strategy, h.leg, status, day)
            out.setdefault((action, h.strategy, h.leg), act)
        for e in upcoming(plan, today, days):
            status = statuses.get((e.symbol, e.leg.guard or ""))
            if e.action != "Kauf" or status is None or not status.warning:
                continue
            act = GuardAction(SKIP, e.symbol, e.path, e.weight, e.strategy, e.leg, status, e.day)
            out.setdefault((SKIP, e.strategy, e.leg), act)
    return list(out.values())
