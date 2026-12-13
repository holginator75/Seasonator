"""Crash-Schutz für Saisonpositionen: Warnsignale aus Trend und Konjunktur (Untersuchung in
architektur.md, 18.44).

Stufen je Position (`Leg.guard`):
- `TREND` – Trend des Werts selbst: Warnung, sobald der Schlusskurs 2 % unter dem gleitenden
  Durchschnitt der letzten 200 Schlusskurse liegt; Entwarnung erst 2 % darüber (Band gegen
  ständiges Hin und Her).
- `MARKET` – Trend + Konjunktur: Warnung nur, wenn der S&P 500 zum Monatsschluss unter seinem
  10-Monats-Durchschnitt liegt **und** die US-Arbeitslosenquote über ihrem 12-Monats-Schnitt.
  Der Trend allein gibt in normalen Phasen zu viele Fehlsignale; erst zusammen mit der
  Konjunktur trennt das Signal lange Bärenmärkte (1973/74, 2000–02, 2008) von Korrekturen.
  Passt zu Aktienwerten, nicht zu Edelmetallen (die steigen in Krisen oft).

Zeitpunkte ohne Blick in die Zukunft: Ein Warnsignal steht zum Schluss eines Tages fest und wird
am nächsten Handelstag zum Schluss umgesetzt (`held_segments`). Die Arbeitslosenquote eines Monats
gilt erst `RELEASE_LAG_DAYS` nach Monatsbeginn als bekannt (Veröffentlichung Anfang Folgemonat).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd

from seasonator.seasonal_exits import GUARD, PLAN
from seasonator.seasonal_plan import Leg

TREND = "trend"
MARKET = "markt"
MODES = {TREND: "Trend des Werts", MARKET: "Trend + Konjunktur"}
SHORT = {TREND: "Schutz Trend", MARKET: "Schutz Konjunktur"}
TAGS = {TREND: "SC Trend", MARKET: "SC Konj."}

MARKET_INDEX = "^GSPC"  # S&P 500 (Yahoo)
UNEMPLOYMENT = "UNRATE"  # US-Arbeitslosenquote (FRED, monatlich)
SMA_DAYS = 200
BAND = 0.02
FABER_MONTHS = 10
UNEMPLOYMENT_MONTHS = 12
RELEASE_LAG_DAYS = 36


def parse_mode(text: str | None) -> str | None:
    """Feldwert → Stufe; leer = ohne Schutz."""
    raw = (text or "").strip().lower()
    if not raw:
        return None
    if raw not in MODES:
        raise ValueError(f"Schutz „{text}“ unbekannt")
    return raw


def trend_warning(close: pd.Series, days: int = SMA_DAYS, band: float = BAND) -> pd.Series:
    """Warnung je Handelstag (zum Schluss): Kurs unter dem Durchschnitt, mit Band und Hysterese."""
    close = close.dropna()
    sma = close.rolling(days).mean().to_numpy()
    out = np.zeros(len(close), dtype=bool)
    state = False
    for t, (price, avg) in enumerate(zip(close.to_numpy(), sma, strict=True)):
        if np.isfinite(avg):
            if not state and price < avg * (1 - band):
                state = True
            elif state and price > avg * (1 + band):
                state = False
        out[t] = state
    return pd.Series(out, index=close.index)


def _complete_month_ends(close: pd.Series) -> pd.Series:
    """Schlusskurs am letzten Handelstag jedes abgeschlossenen Monats (Index: dieser Tag)."""
    close = close.dropna()
    last_days = close.index.to_series().groupby(close.index.to_period("M")).max()
    ends = close.loc[last_days.to_numpy()]
    final = close.index[-1]
    if (final + pd.offsets.BDay(1)).month == final.month:
        ends = ends.iloc[:-1]  # laufender Monat noch nicht abgeschlossen
    return ends


def monthly_trend_warning(close: pd.Series, months: int = FABER_MONTHS) -> pd.Series:
    """Warnung je Handelstag: letzter Monatsschluss unter dem Durchschnitt der letzten Monate."""
    ends = _complete_month_ends(close)
    flags = (ends < ends.rolling(months).mean()).astype(float)
    return _daily(flags, close.dropna().index)


def unemployment_warning(rate: pd.Series, index: pd.DatetimeIndex) -> pd.Series:
    """Warnung je Handelstag: Arbeitslosenquote über ihrem 12-Monats-Schnitt (ab Bekanntgabe)."""
    rate = rate.dropna().sort_index()
    flags = (rate > rate.rolling(UNEMPLOYMENT_MONTHS).mean()).astype(float)
    flags.index = flags.index + pd.Timedelta(days=RELEASE_LAG_DAYS)
    return _daily(flags, index)


def market_warning(index_close: pd.Series, unemployment: pd.Series) -> pd.Series:
    """Trend + Konjunktur: Monatstrend des Index UND steigende Arbeitslosigkeit."""
    trend = monthly_trend_warning(index_close)
    return trend & unemployment_warning(unemployment, trend.index)


def _daily(flags: pd.Series, index: pd.DatetimeIndex) -> pd.Series:
    merged = flags.reindex(flags.index.union(index)).ffill().reindex(index)
    return merged.fillna(0).astype(bool)


def aligned_warning(warning: pd.Series | None, cal: pd.DatetimeIndex) -> np.ndarray:
    """Warnsignal auf einen Kalender (fortgeschrieben; vor Datenbeginn keine Warnung)."""
    if warning is None or warning.empty:
        return np.zeros(len(cal), dtype=bool)
    merged = warning.astype(float).reindex(warning.index.union(cal)).ffill().reindex(cal)
    return merged.fillna(0).to_numpy(dtype=bool)


def held_segments(
    warn: np.ndarray, i: int, j: int, open_end: bool = False
) -> list[tuple[int, int]]:
    """Haltephasen (Kauf-, Verkaufstag) im Zeitraum i…j: gekauft wird zum Schluss eines Tages,
    wenn am Vortag keine Warnung bestand; verkauft zum Schluss des Tages nach einer Warnung.
    Die letzte Phase endet am geplanten Ausstieg j. `open_end`: j ist nur das Datenende (der
    Zeitraum läuft noch), ein Kauf am Tag j ist dann möglich."""
    segments: list[tuple[int, int]] = []
    start = None
    for t in range(i, j + 1):
        blocked = t > 0 and bool(warn[t - 1])
        if start is None:
            if not blocked and (t < j or open_end):
                start = t
        elif blocked:
            segments.append((start, t))
            start = None
    if start is not None:
        segments.append((start, j))
    return segments


def plan_segments(warn: np.ndarray | None, i: int, j: int, last: int) -> list[tuple[int, int, str]]:
    """Käufe eines Jahres als (Kauftag, Verkaufstag, Grund des Verkaufs). Verkaufstag −1 =
    über das Datenende hinaus (wie `seasonal_plan.schedule`). Ohne Schutz eine Phase i…j."""
    if warn is None:
        return [(i, j, PLAN)]
    end = j if j >= 0 else last
    return [
        (s, j, PLAN) if e == end else (s, e, GUARD)
        for s, e in held_segments(warn, i, end, open_end=j < 0)
    ]


def guard_arrays(
    legs: list[Leg],
    prices: dict[str, pd.Series],
    cal: pd.DatetimeIndex,
    market_warning: pd.Series | None,
) -> dict[int, np.ndarray]:
    """Warnsignal je Position mit Crash-Schutz, auf den Kalender der Simulation gelegt."""
    out: dict[int, np.ndarray] = {}
    trend: dict[str, np.ndarray] = {}
    for k, leg in enumerate(legs):
        if leg.guard == TREND:
            if leg.symbol not in trend:
                trend[leg.symbol] = aligned_warning(trend_warning(prices[leg.symbol]), cal)
            out[k] = trend[leg.symbol]
        elif leg.guard == MARKET:
            if market_warning is None:
                raise ValueError("Daten für den Schutz „Trend + Konjunktur“ fehlen")
            out[k] = aligned_warning(market_warning, cal)
    return out


@dataclass(frozen=True)
class Status:
    """Aktueller Stand eines Schutzsignals (für Saison › Anstehend)."""

    mode: str
    warning: bool
    since: date | None  # erster Tag der aktuellen Phase (Warnung bzw. Entwarnung)
    as_of: date | None  # letzter Tag mit Daten

    @property
    def text(self) -> str:
        if self.as_of is None:
            return "keine Daten"
        state = "Warnung" if self.warning else "keine Warnung"
        return f"{state} seit {self.since:%d.%m.%Y}" if self.since else state


def status(mode: str, warning: pd.Series | None) -> Status:
    if warning is None or warning.empty:
        return Status(mode, False, None, None)
    values = warning.to_numpy(dtype=bool)
    now = bool(values[-1])
    changed = np.nonzero(values != now)[0]
    since = warning.index[changed[-1] + 1].date() if len(changed) else None
    return Status(mode, now, since, warning.index[-1].date())
