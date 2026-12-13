"""Saisonale Auswertung: fester Ein- und Ausstiegstag je Jahr (ähnlich seasonax).

Regeln:
- Kurs ist der dividendenbereinigte Schlusskurs (`adj_close`, Gesamtrendite), sonst `close`.
- Einstieg zum Schluss des ersten Handelstags ab dem Einstiegsdatum, Ausstieg zum Schluss des
  letzten Handelstags bis zum Ausstiegsdatum. Liegt der Ausstieg im Kalender vor dem Einstieg,
  läuft der Zeitraum über den Jahreswechsel (Ausstieg im Folgejahr).
- 29.02. gilt in Nicht-Schaltjahren als 28.02.
- Ein Jahr zählt nur, wenn die Kursdaten den ganzen Zeitraum abdecken. Das laufende Jahr
  (Einstieg erreicht, Ausstieg noch nicht) wird gezeigt, aber nicht in die Statistik gerechnet.
- Short: Rendite = −(Ausstieg/Einstieg − 1); Drawdown und Anstieg entsprechend gespiegelt.
- Stop Loss (optional, in % vom Einstiegskurs): ab dem Tag nach dem Einstieg; Tagestief (Short:
  Tageshoch) erreicht den Stop → Verkauf zum Stop-Kurs, eröffnet der Kurs schon jenseits des
  Stops → zum Eröffnungskurs. Eröffnung, Hoch und Tief werden wie der Schlusskurs bereinigt.
  Take-Profit, Trailing Stop, Break-even-Stop, Zeit-Stop, Trendbruch, Saisonziel und
  Teilverkauf: siehe `seasonal_exits`. Das Saisonziel eines Jahres ergibt sich nur aus den
  Vorjahren (`season_medians`), nie aus dem Jahr selbst oder späteren Jahren.
- Saisonaler Verlauf: jedes Jahr auf 100 zum Schluss des Vorjahres normiert, auf Kalendertage
  eines Schaltjahres gelegt (fehlende Tage mit dem letzten Kurs gefüllt) und gemittelt.
- Wahlzyklus (optional, `phases`): nur Jahre der gewählten Phasen (`seasonal_cycle`); das gilt
  für Kennzahlen, Jahre, saisonalen Verlauf, Monate und die Vergleichsrendite ganzer Jahre.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date

import pandas as pd

from seasonator.seasonal_base import (
    EUR_USD,
    JUMP_PCT,
    REFERENCE_YEAR,
    WATCHLIST,
    YAHOO_GAP_2010,
    Prices,
    Watch,
    as_bars,
    close_prices,
    format_day,
    guess_currency,
    jumps,
    on_year,
    parse_day,
    price_frame,
    price_series,
    splice,
    to_currency,
    watch_for,
)
from seasonator.seasonal_cycle import filter_years, keeps
from seasonator.seasonal_exits import ExitRule
from seasonator.seasonal_years import (
    MIN_PRIOR_YEARS,
    Stats,
    YearResult,
    season_medians,
    summarize,
    year_result,
    year_results,
)

# Dieses Modul ist der Einstieg für die Saison-Auswertung: Die Grundlagen (`seasonal_base`) und
# die Jahresergebnisse (`seasonal_years`) sind hier unter `seasonal.…` erreichbar.
__all__ = [
    "EUR_USD",
    "JUMP_PCT",
    "MIN_PRIOR_YEARS",
    "REFERENCE_YEAR",
    "WATCHLIST",
    "YAHOO_GAP_2010",
    "Analysis",
    "Prices",
    "Stats",
    "Watch",
    "YearResult",
    "analyze",
    "calendar_year_returns",
    "format_day",
    "guess_currency",
    "jumps",
    "monthly_returns",
    "monthly_summary",
    "on_year",
    "parse_day",
    "price_frame",
    "price_series",
    "season_medians",
    "splice",
    "summarize",
    "to_currency",
    "watch_for",
    "year_paths",
    "year_result",
    "year_results",
]


@dataclass
class Analysis:
    start: tuple[int, int]
    end: tuple[int, int]
    direction: int
    results: list[YearResult]
    stats: Stats
    first_year: int | None
    last_year: int | None
    data_start: date | None
    data_end: date | None
    seasonal: pd.Series = field(default_factory=pd.Series)  # Referenzjahr-Datum → Index
    current: pd.Series = field(default_factory=pd.Series)  # laufendes Jahr, gleiche Achse
    current_year: int | None = None
    previous: pd.Series = field(default_factory=pd.Series)  # Vorjahr (ganzes Jahr), gleiche Achse
    previous_year: int | None = None
    seasonal_years: list[int] = field(default_factory=list)
    monthly: pd.DataFrame = field(default_factory=pd.DataFrame)
    jumps: list[tuple[date, float]] = field(default_factory=list)
    stop_pct: float | None = None
    rule: ExitRule = field(default_factory=ExitRule)
    phases: frozenset[str] | None = None  # Wahlzyklus-Auswahl, None = alle Jahre

    @property
    def wraps(self) -> bool:
        return self.end < self.start

    @property
    def completed(self) -> list[YearResult]:
        return [r for r in self.results if not r.running]


def year_paths(prices: pd.Series, years: list[int]) -> pd.DataFrame:
    """Je Jahr eine Spalte: Kurs normiert auf 100 zum Vorjahresschluss, Index = Referenzdatum."""
    axis = pd.date_range(f"{REFERENCE_YEAR}-01-01", f"{REFERENCE_YEAR}-12-31", freq="D")
    cols = {}
    for y in years:
        before = prices[prices.index < pd.Timestamp(y, 1, 1)]
        inside = prices[prices.index.year == y]
        if before.empty or inside.empty:
            continue
        base = before.iloc[-1]
        ref = pd.to_datetime([f"{REFERENCE_YEAR}-{d.month:02d}-{d.day:02d}" for d in inside.index])
        s = pd.Series(inside.to_numpy() / base * 100, index=ref)
        s = s.reindex(axis).ffill()
        s.iloc[0] = 100.0 if math.isnan(s.iloc[0]) else s.iloc[0]
        cols[y] = s.ffill()
    return pd.DataFrame(cols, index=axis)


def seasonal_path(df: pd.DataFrame | pd.Series, years: list[int]) -> tuple[pd.Series, list[int]]:
    """Ø-Verlauf eines Vergleichswerts über die gegebenen Jahre (Vorjahresschluss = 100).

    Liefert auch die Jahre, für die Kurse vorlagen; fehlen Jahre, ist der Verlauf nur aus
    den übrigen gemittelt."""
    prices = close_prices(as_bars(df))
    paths = year_paths(prices, years) if not prices.empty else pd.DataFrame()
    if paths.empty:
        return pd.Series(dtype=float), []
    return paths.mean(axis=1), [int(y) for y in paths.columns]


def calendar_year_returns(prices: pd.Series, today: date) -> pd.Series:
    """Rendite je abgeschlossenem Kalenderjahr in %."""
    year_end = prices.groupby(prices.index.year).last()
    returns = year_end.pct_change().dropna() * 100
    return returns[returns.index < today.year]


def monthly_returns(prices: pd.Series, today: date) -> pd.DataFrame:
    """Monatsrenditen in %: Zeilen Jahre, Spalten 1–12 (nur abgeschlossene Monate)."""
    month_end = prices.groupby([prices.index.year, prices.index.month]).last()
    returns = (month_end.pct_change() * 100).iloc[1:]
    returns = returns.drop((today.year, today.month), errors="ignore")
    table = returns.unstack()
    table.index.name, table.columns.name = "year", "month"
    return table.reindex(columns=range(1, 13))


def analyze(
    df: pd.DataFrame | pd.Series,
    start: tuple[int, int],
    end: tuple[int, int],
    first_year: int | None = None,
    last_year: int | None = None,
    direction: int = 1,
    today: date | None = None,
    data_from: date | None = None,
    stop_pct: float | None = None,
    rule: ExitRule | None = None,
    phases: frozenset[str] | None = None,
) -> Analysis:
    """`df`: Yahoo-Tageskerzen, Schlusskurse (Series) oder bereinigte Kerzen (`price_frame`)."""
    if start == end:
        raise ValueError("Ein- und Ausstieg dürfen nicht auf denselben Tag fallen")
    rule = rule or ExitRule(stop_pct=stop_pct)
    bars = as_bars(df)
    if data_from:
        bars = bars[bars.index >= pd.Timestamp(data_from)]
    prices = close_prices(bars)
    if prices.empty:
        return Analysis(start, end, direction, [], Stats(), None, None, None, None)
    today = today or date.today()
    data_first, data_last = prices.index[0].year, prices.index[-1].year
    lo = max(first_year or data_first, data_first)
    hi = min(last_year or data_last, data_last)
    results = year_results(
        bars, filter_years(range(lo, hi + 1), phases), start, end, direction, rule
    )
    stat_years = [r.year for r in results if not r.running]
    yearly = calendar_year_returns(prices, today)
    yearly = yearly[[keeps(y, phases) for y in yearly.index]]
    if stat_years:
        yearly = yearly[(yearly.index >= min(stat_years)) & (yearly.index <= max(stat_years))]
    buy_hold = float(yearly.mean()) if len(yearly) else math.nan

    full_years = [y for y in range(lo, hi + 1) if data_first < y < today.year and keeps(y, phases)]
    paths = year_paths(prices, full_years)
    seasonal = paths.mean(axis=1) if not paths.empty else pd.Series(dtype=float)
    current = pd.Series(dtype=float)
    if data_last == today.year:
        cur = year_paths(prices, [today.year])
        if not cur.empty:
            ref_today = pd.Timestamp(on_year((today.month, today.day), REFERENCE_YEAR))
            current = cur[today.year][cur.index <= ref_today]

    # Vorjahr zum Einblenden (unabhängig von Jahresauswahl und Wahlzyklus)
    previous_year = today.year - 1
    previous = pd.Series(dtype=float)
    if data_first < previous_year <= data_last:
        prev = year_paths(prices, [previous_year])
        if not prev.empty:
            previous = prev[previous_year]
            if data_last == previous_year:  # Kurse enden im Vorjahr: nicht flach weiterziehen
                last = prices.index[-1]
                cut = pd.Timestamp(REFERENCE_YEAR, last.month, last.day)
                previous = previous[previous.index <= cut]

    monthly = monthly_returns(prices, today)
    monthly = monthly[(monthly.index >= lo) & (monthly.index <= hi)]
    monthly = monthly[[keeps(y, phases) for y in monthly.index]]
    return Analysis(
        start=start,
        end=end,
        direction=direction,
        results=results,
        stats=summarize(results, buy_hold),
        stop_pct=rule.stop_pct,
        rule=rule,
        phases=phases,
        first_year=lo,
        last_year=hi,
        data_start=prices.index[0].date(),
        data_end=prices.index[-1].date(),
        seasonal=seasonal,
        current=current,
        current_year=today.year if not current.empty else None,
        previous=previous,
        previous_year=previous_year if not previous.empty else None,
        seasonal_years=list(paths.columns),
        jumps=jumps(prices),
        monthly=monthly,
    )


def monthly_summary(monthly: pd.DataFrame) -> list[dict]:
    """Je Monat: Ø-Rendite, Median, Trefferquote, Anzahl Jahre."""
    rows = []
    for m in range(1, 13):
        col = monthly[m].dropna() if m in monthly else pd.Series(dtype=float)
        rows.append(
            {
                "month": m,
                "mean": float(col.mean()) if len(col) else math.nan,
                "median": float(col.median()) if len(col) else math.nan,
                "hit_rate": float((col > 0).mean() * 100) if len(col) else math.nan,
                "years": len(col),
            }
        )
    return rows
