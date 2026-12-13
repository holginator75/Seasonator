"""Crash-Indikatoren im Verlauf für die Saisonalität: je Jahr, wann welcher Indikator gewarnt hat
(Untersuchung und Bewertung in architektur.md, 18.44).

Jeder Indikator ist eine Warnung je Handelstag, die zum Schluss dieses Tages bekannt war
(Veröffentlichungsverzug der Wirtschaftsdaten eingerechnet). Fehlt eine Datenquelle, entfällt
nur dieser Indikator.

`year_view` liefert den Kursverlauf eines Jahres rund um den saisonalen Zeitraum mit den
Warnphasen, `overview` je abgeschlossenem Jahr, welcher Indikator beim Einstieg bzw. irgendwann
im Zeitraum gewarnt hat.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

import pandas as pd

from seasonator.seasonal_base import on_year
from seasonator.seasonal_guard import (
    BAND,
    SMA_DAYS,
    market_warning,
    monthly_trend_warning,
    trend_warning,
    unemployment_warning,
)
from seasonator.seasonal_years import YearResult

# Datenquellen: Yahoo-Ticker bzw. FRED-Reihen
VIX = "^VIX"
CURVE_LONG, CURVE_SHORT = "DGS10", "DTB3"  # 10-jährige Staatsanleihe, 3-Monats-T-Bill
CREDIT_SPREAD = "BAA10Y"  # Moody's Baa minus 10 Jahre
FINANCIAL_CONDITIONS = "NFCI"  # Chicago Fed, wöchentlich
FRED_SERIES = ("UNRATE", CURVE_LONG, CURVE_SHORT, CREDIT_SPREAD, FINANCIAL_CONDITIONS)

DAILY_LAG_DAYS = 1  # Zins- und Spreadreihen: am Folgetag bekannt
NFCI_LAG_DAYS = 7  # Veröffentlichung am Mittwoch der Folgewoche
UNEMPLOYMENT_LAG_DAYS = 36
CURVE_MEMORY_DAYS = 365  # Inversion wirkt 12 Monate nach
SPREAD_RISE = 0.5  # Prozentpunkte über dem Schnitt des letzten Jahres
VIX_LEVEL = 30.0
SAHM_RISE = 0.5
LEAD_DAYS = 90  # Verlauf beginnt so viele Tage vor dem Einstieg
TAIL_DAYS = 30  # … und endet so viele nach dem Ausstieg


# Kurzbezeichnungen für Diagramm und Übersicht (schmale Bildschirme)
SHORT = {
    "trend": "Trend Wert",
    "markt": "Trend + Konj.",
    "sp500": "S&P-Trend",
    "arbeit": "Arbeitslos.",
    "sahm": "Sahm",
    "kurve": "Zinskurve",
    "spread": "Spread",
    "nfci": "NFCI",
    "vix": "VIX > 30",
}


@dataclass(frozen=True)
class Indicator:
    key: str
    label: str
    hint: str  # Regel und Einordnung (Tooltip)
    warning: pd.Series  # bool je Handelstag
    guard: bool = False  # als Crash-Schutz in der Saison-Strategie wählbar

    @property
    def short(self) -> str:
        return SHORT.get(self.key, self.label)


@dataclass
class Inputs:
    """Rohdaten der Indikatoren; None = Quelle nicht verfügbar."""

    close: pd.Series  # Kurs des analysierten Werts
    sp500: pd.Series | None = None
    unemployment: pd.Series | None = None  # monatlich, Datum = Monatsanfang
    curve_long: pd.Series | None = None
    curve_short: pd.Series | None = None
    credit_spread: pd.Series | None = None
    vix: pd.Series | None = None
    nfci: pd.Series | None = None
    missing: list[str] = field(default_factory=list)


def _published(s: pd.Series, lag_days: int) -> pd.Series:
    s = s.dropna().sort_index()
    return pd.Series(s.to_numpy(), index=s.index + pd.Timedelta(days=lag_days))


def _on_days(flags: pd.Series, index: pd.DatetimeIndex) -> pd.Series:
    merged = flags.astype(float).reindex(flags.index.union(index)).ffill().reindex(index)
    return merged.fillna(0).astype(bool)


def curve_warning(long: pd.Series, short: pd.Series, index: pd.DatetimeIndex) -> pd.Series:
    """Zinskurve 10 J. − 3 M. war in den letzten 12 Monaten invertiert."""
    spread = (_published(long, DAILY_LAG_DAYS) - _published(short, DAILY_LAG_DAYS)).dropna()
    inverted = (spread < 0).astype(float)
    recent = inverted.rolling(f"{CURVE_MEMORY_DAYS}D").max()
    return _on_days(recent, index)


def spread_warning(spread: pd.Series, index: pd.DatetimeIndex) -> pd.Series:
    """Kreditspread mehr als 0,5 Prozentpunkte über seinem Schnitt der letzten 12 Monate."""
    s = _published(spread, DAILY_LAG_DAYS)
    return _on_days(s > s.rolling("365D").mean() + SPREAD_RISE, index)


def sahm_warning(rate: pd.Series, index: pd.DatetimeIndex) -> pd.Series:
    """Sahm-Regel: 3-Monats-Schnitt der Arbeitslosenquote 0,5 Pp über seinem Tief der letzten
    12 Monate."""
    avg3 = rate.dropna().sort_index().rolling(3).mean()
    flags = (avg3 - avg3.rolling(12).min()) >= SAHM_RISE
    return _on_days(_published(flags, UNEMPLOYMENT_LAG_DAYS), index)


def level_warning(
    values: pd.Series, level: float, index: pd.DatetimeIndex, lag: int = 0
) -> pd.Series:
    """Wert über einer festen Schwelle (VIX > 30, NFCI > 0)."""
    s = _published(values, lag)
    return _on_days(s > level, index)


def build(inputs: Inputs) -> list[Indicator]:
    """Alle verfügbaren Indikatoren auf den Handelstagen des analysierten Werts."""
    idx = inputs.close.dropna().index
    out = [Indicator(
        "trend", "Trend des Werts",
        f"Schluss {BAND * 100:.0f} % unter dem {SMA_DAYS}-Tage-Schnitt, Entwarnung "
        f"{BAND * 100:.0f} % darüber. "
        "Crash-Schutz „Trend des Werts“.",
        trend_warning(inputs.close).reindex(idx, fill_value=False), guard=True,
    )]  # fmt: skip
    if inputs.sp500 is not None and inputs.unemployment is not None:
        out.append(Indicator(
            "markt", "Trend + Konjunktur",
            "S&P 500 unter 10-Monats-Schnitt UND Arbeitslosenquote über 12-Monats-Schnitt. "
            "Crash-Schutz „Trend + Konjunktur“.",
            _on_days(market_warning(inputs.sp500, inputs.unemployment), idx), guard=True,
        ))  # fmt: skip
    if inputs.sp500 is not None:
        out.append(Indicator(
            "sp500", "S&P 500 Monatstrend",
            "Monatsschluss des S&P 500 unter seinem 10-Monats-Schnitt (Faber). Allein: viele "
            "Fehlsignale.",
            _on_days(monthly_trend_warning(inputs.sp500), idx),
        ))  # fmt: skip
    if inputs.unemployment is not None:
        out.append(Indicator(
            "arbeit", "Arbeitslosigkeit steigt",
            "US-Arbeitslosenquote über ihrem 12-Monats-Schnitt (bekannt ~5 Wochen nach "
            "Monatsbeginn).",
            unemployment_warning(inputs.unemployment, idx),
        ))  # fmt: skip
        out.append(Indicator(
            "sahm", "Sahm-Regel",
            "Ø 3 Monate der Arbeitslosenquote 0,5 Pp über dem Tief der letzten 12 Monate. "
            "Erkennt Rezessionen, warnt für Aktien meist zu spät.",
            sahm_warning(inputs.unemployment, idx),
        ))  # fmt: skip
    if inputs.curve_long is not None and inputs.curve_short is not None:
        out.append(Indicator(
            "kurve", "Zinskurve invertiert",
            "10-jährige US-Rendite in den letzten 12 Monaten unter der 3-Monats-Rendite. Warnt "
            "oft 1–2 Jahre zu früh.",
            curve_warning(inputs.curve_long, inputs.curve_short, idx),
        ))  # fmt: skip
    if inputs.credit_spread is not None:
        out.append(Indicator(
            "spread", "Kreditspread steigt",
            "Moody's Baa minus 10 J. mehr als 0,5 Pp über dem Schnitt des letzten Jahres. Kommt "
            "meist erst im Abschwung.",
            spread_warning(inputs.credit_spread, idx),
        ))  # fmt: skip
    if inputs.nfci is not None:
        out.append(Indicator(
            "nfci", "Finanzierungsbedingungen",
            "Chicago-Fed-Index NFCI über 0 (straffer als im Schnitt). Werte werden rückwirkend "
            "überarbeitet.",
            level_warning(inputs.nfci, 0.0, idx, NFCI_LAG_DAYS),
        ))  # fmt: skip
    if inputs.vix is not None:
        out.append(Indicator(
            "vix", "VIX über 30",
            f"Volatilitätsindex über {VIX_LEVEL:.0f}: Panik ist schon da, warnt kaum im Voraus.",
            level_warning(inputs.vix, VIX_LEVEL, idx),
        ))  # fmt: skip
    return out


@dataclass(frozen=True)
class IndicatorYear:
    indicator: Indicator
    at_entry: bool  # Warnung am Schluss vor dem Einstieg (Kauf wäre ausgesetzt worden)
    share: float  # Anteil der Handelstage im Zeitraum mit Warnung, 0–1
    first: date | None  # erster Tag mit Warnung im Zeitraum
    warning: pd.Series  # bool je Tag im angezeigten Verlauf


@dataclass(frozen=True)
class YearView:
    year: int
    entry: date
    exit: date
    running: bool
    close: pd.Series  # Kurs im angezeigten Verlauf
    sma: pd.Series  # 200-Tage-Schnitt
    rows: list[IndicatorYear]
    result: YearResult | None  # Ergebnis des Jahres laut Auswertung (falls vorhanden)


def window(start: tuple[int, int], end: tuple[int, int], year: int) -> tuple[date, date]:
    """Kalendertage des Zeitraums, der im Jahr `year` beginnt."""
    return on_year(start, year), on_year(end, year + 1 if end < start else year)


def _state(
    ind: Indicator, entry: pd.Timestamp, exit_: pd.Timestamp
) -> tuple[bool, float, date | None]:
    w = ind.warning
    before = w[w.index < entry]
    at_entry = bool(before.iloc[-1]) if len(before) else False
    inside = w[(w.index >= entry) & (w.index <= exit_)]
    if inside.empty:
        return at_entry, 0.0, None
    hits = inside[inside]
    return at_entry, float(inside.mean()), hits.index[0].date() if len(hits) else None


def year_view(
    indicators: list[Indicator],
    close: pd.Series,
    start: tuple[int, int],
    end: tuple[int, int],
    year: int,
    results: list[YearResult],
) -> YearView:
    first_day, last_day = window(start, end, year)
    close = close.dropna()
    entry = pd.Timestamp(first_day)
    exit_ = min(pd.Timestamp(last_day), close.index[-1])
    shown = (close.index >= entry - pd.Timedelta(days=LEAD_DAYS)) & (
        close.index <= exit_ + pd.Timedelta(days=TAIL_DAYS)
    )
    sma = close.rolling(SMA_DAYS).mean()
    rows = []
    for ind in indicators:
        at_entry, share, first = _state(ind, entry, exit_)
        rows.append(IndicatorYear(ind, at_entry, share, first, ind.warning[shown]))
    result = next((r for r in results if r.year == year), None)
    return YearView(year, first_day, last_day, pd.Timestamp(last_day) > close.index[-1],
                    close[shown], sma[shown], rows, result)  # fmt: skip


@dataclass(frozen=True)
class OverviewRow:
    result: YearResult
    at_entry: dict[str, bool]  # Schlüssel des Indikators → Warnung beim Einstieg
    during: dict[str, bool]  # … irgendwann im Zeitraum


def overview(indicators: list[Indicator], results: list[YearResult]) -> list[OverviewRow]:
    """Je Jahr der Auswertung: welcher Indikator beim Einstieg bzw. im Zeitraum gewarnt hat."""
    rows = []
    for r in results:
        entry, exit_ = pd.Timestamp(r.entry_date), pd.Timestamp(r.exit_date)
        states = {i.key: _state(i, entry, exit_) for i in indicators}
        rows.append(OverviewRow(
            r, {k: s[0] for k, s in states.items()}, {k: s[1] > 0 for k, s in states.items()}
        ))  # fmt: skip
    return rows
