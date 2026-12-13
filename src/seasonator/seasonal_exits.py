"""Ausstiegsregeln im Saison-Zeitraum: Stop Loss, Take-Profit, Trailing Stop, Break-even-Stop,
Zeit-Stop, Trendbruch, Saisonziel und Teilverkauf.

Regeln (alle Angaben in %, Long; Short jeweils gespiegelt):
- Geprüft wird ab dem Tag nach dem Einstieg mit Tageskerzen. Ohne ausgelöste Regel bleibt es
  beim geplanten Ausstieg zum Schluss des letzten Tags.
- Stop Loss: fester Abstand unter dem Einstiegskurs.
- Take-Profit: fester Abstand über dem Einstiegskurs (Limit-Verkauf).
- Trailing Stop: Abstand unter dem höchsten Tageshoch seit dem Einstieg (am Einstiegstag der
  Einstiegskurs).
- Break-even-Stop: Hat der Kurs den Gewinn von X % einmal erreicht, liegt der Stop auf dem
  Einstiegskurs.
- Es gilt jeweils der engste Stop. Trailing und Break-even werden mit dem Hoch eines Tages erst
  zum nächsten Tag nachgezogen (die Reihenfolge innerhalb eines Tages ist aus Tageskerzen
  nicht bekannt).
- Ausführung: Tagestief erreicht den Stop → Verkauf zum Stop-Kurs; eröffnet der Kurs schon
  jenseits des Stops → zum Eröffnungskurs. Take-Profit entsprechend mit dem Tageshoch; eröffnet
  der Kurs über dem Ziel → zum (besseren) Eröffnungskurs.
- Erreicht ein Tag Stop **und** Take-Profit, wird vorsichtig der Stop angenommen und der
  Ausstieg als `ambiguous` markiert.
- Zeit-Stop: Liegt der Schlusskurs N Handelstage nach dem Einstieg nicht über dem Einstiegskurs
  (Short: nicht darunter), wird zu diesem Schlusskurs verkauft. Ein Stop oder Take-Profit am
  selben Tag geht vor (er fällt in den Tagesverlauf, der Zeit-Stop auf den Schluss).
- Trendbruch: Verkauf zum Schlusskurs, sobald dieser unter dem gleitenden Durchschnitt der
  letzten N Schlusskurse liegt – aber erst, nachdem er seit dem Einstieg (Einstiegstag
  eingeschlossen) mindestens einmal darüber geschlossen hat. Der Durchschnitt braucht die
  Schlusskurse vor dem Einstieg (`before`).
- Saisonziel: Take-Profit beim angegebenen Anteil am Median der Rendite desselben Zeitraums
  in den Vorjahren (`season_median`, vom Aufrufer nur aus früheren Jahren berechnet). Ohne
  Median oder bei Median ≤ 0 gibt es in dem Jahr kein Ziel. Mit festem Take-Profit zusammen
  gilt das nähere Ziel.
- Teilverkauf: Erreicht der Kurs den angegebenen Gewinn, wird die Hälfte (`PARTIAL_SHARE`)
  verkauft; der Rest läuft nach den übrigen Regeln weiter. Liegt der Teilverkauf am selben Tag
  wie ein Stop, wird vorsichtig nur der Stop gerechnet (`ambiguous`).
"""

from __future__ import annotations

from dataclasses import dataclass, fields, replace

import numpy as np
import pandas as pd

PLAN = "plan"  # geplanter Ausstieg am Ende des Zeitraums
STOP = "stop"
BREAKEVEN = "breakeven"
TRAILING = "trailing"
TAKE_PROFIT = "take_profit"
TIME = "time"
TREND = "trend"
SEASON = "season"  # Saisonziel erreicht
GUARD = "guard"  # Crash-Schutz hat gewarnt (`seasonal_guard`, nur Saison-Strategie)
STOP_REASONS = (STOP, BREAKEVEN, TRAILING)
TARGET_REASONS = (TAKE_PROFIT, SEASON)
PARTIAL_SHARE = 0.5  # Anteil der Position, der beim Teilverkauf verkauft wird

# Feld der Regel → Grund, mit dem sie auslöst (Teilverkauf: kein Ausstiegsgrund)
REASON_OF = {
    "stop_pct": STOP,
    "take_profit_pct": TAKE_PROFIT,
    "trailing_pct": TRAILING,
    "breakeven_pct": BREAKEVEN,
    "time_stop_days": TIME,
    "trend_days": TREND,
    "season_target_pct": SEASON,
}


@dataclass(frozen=True)
class ExitRule:
    stop_pct: float | None = None  # fester Stop unter dem Einstieg
    take_profit_pct: float | None = None  # Gewinnziel über dem Einstieg
    trailing_pct: float | None = None  # Abstand zum Hoch seit dem Einstieg
    breakeven_pct: float | None = None  # ab diesem Gewinn Stop auf Einstand
    time_stop_days: int | None = None  # Handelstage, nach denen der Trade im Plus sein muss
    trend_days: int | None = None  # Länge des gleitenden Durchschnitts für den Trendbruch
    season_target_pct: float | None = None  # Ziel in % des Medians der Vorjahre
    partial_pct: float | None = None  # Gewinn, bei dem die Hälfte verkauft wird

    @property
    def active(self) -> bool:
        return any(getattr(self, f.name) for f in fields(self))


@dataclass(frozen=True)
class Exit:
    index: int  # Zeile der Kerzen, in der verkauft wird
    price: float
    reason: str = PLAN
    ambiguous: bool = False  # Stop und Ziel/Teilverkauf am selben Tag, Stop angenommen
    partial_index: int | None = None  # Zeile des Teilverkaufs
    partial_price: float | None = None

    @property
    def stopped(self) -> bool:
        return self.reason in STOP_REASONS


def find_exit(
    window: pd.DataFrame | np.ndarray,
    direction: int,
    rule: ExitRule,
    before: np.ndarray | None = None,
    season_median: float | None = None,
) -> Exit:
    """Ausstieg im Zeitraum nach `rule`.

    `window` sind die Kerzen ab dem Einstiegstag (Zeile 0, Einstieg zum Schluss) bis zum
    geplanten Ausstieg (letzte Zeile, Ausstieg zum Schluss). Spalten open, high, low, close.
    `before`: Schlusskurse der Tage vor dem Einstieg (für den Trendbruch), `season_median`:
    Median der Rendite des Zeitraums in den Vorjahren in % (für das Saisonziel).
    """
    arr = window.to_numpy(dtype=float) if isinstance(window, pd.DataFrame) else window
    last = len(arr) - 1
    planned = Exit(last, float(arr[last, 3]))
    if not rule.active or last < 1:
        return planned
    # Alles mit Vorzeichen `s` gerechnet: größer = günstiger für die Position
    s = 1 if direction > 0 else -1
    entry = arr[0, 3]
    opens = s * arr[1:, 0]
    fav = s * (arr[1:, 1] if s > 0 else arr[1:, 2])
    adv = s * (arr[1:, 2] if s > 0 else arr[1:, 1])
    best = np.maximum.accumulate(np.concatenate(([s * entry], fav)))[:-1]  # Stand Vortag

    none = np.full(last, -np.inf)
    stops = np.vstack(
        [
            np.full(last, s * entry * (1 - s * rule.stop_pct / 100)) if rule.stop_pct else none,
            np.where(best >= s * entry * (1 + s * rule.breakeven_pct / 100), s * entry, -np.inf)
            if rule.breakeven_pct
            else none,
            best * (1 - s * rule.trailing_pct / 100) if rule.trailing_pct else none,
        ]
    )
    level = stops.max(axis=0)
    kind = stops.argmax(axis=0)
    target_pct, target_reason = _target(rule, season_median)
    target = s * entry * (1 + s * target_pct / 100) if target_pct else np.inf
    hit_stop = adv <= level
    hit_target = fav >= target
    hits = np.nonzero(hit_stop | hit_target)[0]
    closing = _first_closing(
        _time_stop(arr, s, rule.time_stop_days), _trend_break(arr, s, rule.trend_days, before)
    )
    if not len(hits) or (closing is not None and closing.index <= int(hits[0])):
        found = closing or planned
    else:
        i = int(hits[0])
        reason = STOP_REASONS[int(kind[i])]
        if opens[i] <= level[i]:
            found = Exit(i + 1, float(s * opens[i]), reason)
        elif opens[i] >= target:
            found = Exit(i + 1, float(s * opens[i]), target_reason)
        elif hit_stop[i]:
            found = Exit(i + 1, float(s * level[i]), reason, ambiguous=bool(hit_target[i]))
        else:
            found = Exit(i + 1, float(s * target), target_reason)
    return _with_partial(found, s, entry, opens, fav, rule.partial_pct)


def _target(rule: ExitRule, season_median: float | None) -> tuple[float | None, str]:
    """Gewinnziel in % und Grund: fester Take-Profit oder Saisonziel, das nähere gilt."""
    targets = []
    if rule.take_profit_pct:
        targets.append((rule.take_profit_pct, TAKE_PROFIT))
    if rule.season_target_pct and season_median is not None and season_median > 0:
        targets.append((rule.season_target_pct / 100 * season_median, SEASON))
    return min(targets) if targets else (None, TAKE_PROFIT)


def _first_closing(*candidates: Exit | None) -> Exit | None:
    """Frühester Ausstieg zum Schlusskurs (bei gleichem Tag der zuerst genannte)."""
    found = [c for c in candidates if c is not None]
    return min(found, key=lambda c: c.index) if found else None


def _time_stop(arr: np.ndarray, s: int, days: int | None) -> Exit | None:
    """Verkauf zum Schluss von Tag `days`, wenn der Trade dann nicht im Plus liegt."""
    if not days or days >= len(arr) - 1:
        return None
    n = int(days)
    if s * (arr[n, 3] - arr[0, 3]) > 0:
        return None
    return Exit(n, float(arr[n, 3]), TIME)


def _trend_break(
    arr: np.ndarray, s: int, days: int | None, before: np.ndarray | None
) -> Exit | None:
    """Verkauf zum ersten Schlusskurs unter dem Durchschnitt der letzten `days` Schlusskurse,
    nachdem der Kurs seit dem Einstieg schon einmal darüber geschlossen hat."""
    if not days:
        return None
    history = np.asarray(before, dtype=float) if before is not None else np.empty(0)
    closes = np.concatenate((history, arr[:, 3]))
    if len(closes) < days:
        return None
    average = pd.Series(closes).rolling(int(days)).mean().to_numpy()[len(history) :]
    known = np.isfinite(average)
    above = known & (s * (arr[:, 3] - average) >= 0)
    was_above = np.concatenate(([False], np.maximum.accumulate(above)[:-1]))
    breaks = np.nonzero(known & ~above & was_above)[0]
    if not len(breaks) or breaks[0] >= len(arr) - 1:
        return None
    n = int(breaks[0])
    return Exit(n, float(arr[n, 3]), TREND)


def _with_partial(
    found: Exit, s: int, entry: float, opens: np.ndarray, fav: np.ndarray, pct: float | None
) -> Exit:
    """Teilverkauf ergänzen, wenn sein Ziel vor dem Ausstieg `found` erreicht wird."""
    if not pct:
        return found
    level = s * entry * (1 + s * pct / 100)
    hits = np.nonzero(fav >= level)[0]
    if not len(hits) or int(hits[0]) + 1 > found.index:
        return found
    i = int(hits[0])
    gap = opens[i] >= level
    if i + 1 == found.index:
        if found.stopped and not gap:
            return replace(found, ambiguous=True)  # Reihenfolge unbekannt: nur der Stop zählt
        if found.reason in TARGET_REASONS and level >= s * found.price:
            return found  # das Gewinnziel der ganzen Position liegt näher
    price = float(s * (opens[i] if gap else level))
    return replace(found, partial_index=i + 1, partial_price=price)


def stop_exit(
    window: pd.DataFrame | np.ndarray, direction: int, stop_pct: float | None
) -> tuple[int, float, bool]:
    """Nur fester Stop Loss: (Index, Kurs, ausgestoppt)."""
    e = find_exit(window, direction, ExitRule(stop_pct=stop_pct))
    return e.index, e.price, e.stopped
