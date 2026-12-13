"""Ergebnis eines Saison-Zeitraums je Jahr und Kennzahlen über die Jahre.

Regeln zu Ein- und Ausstieg: siehe `seasonal`; Ausstiegsregeln: `seasonal_exits`.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd

from seasonator.seasonal_base import Prices, close_prices, on_year
from seasonator.seasonal_exits import (
    PARTIAL_SHARE,
    PLAN,
    TARGET_REASONS,
    TIME,
    TREND,
    ExitRule,
    find_exit,
)

MIN_PRIOR_YEARS = 5  # so viele Vorjahre braucht das Saisonziel eines Jahres


@dataclass
class YearResult:
    year: int
    entry_date: date
    entry_price: float
    exit_date: date
    exit_price: float
    return_pct: float
    max_drawdown_pct: float  # ≤ 0, schlechtester Stand gegenüber dem bisherigen Hoch
    max_adverse_pct: float  # ≤ 0, tiefster Stand unter dem Einstiegskurs (Tagestief) bis Ausstieg
    max_rise_pct: float  # ≥ 0, bester Stand gegenüber dem Einstieg
    trading_days: int
    running: bool = False
    stopped: bool = False  # durch Stop Loss, Trailing Stop oder Break-even-Stop verkauft
    exit_reason: str = PLAN  # siehe `seasonal_exits`
    ambiguous: bool = False  # Stop und Take-Profit am selben Tag, Stop angenommen
    partial_date: date | None = None  # Teilverkauf (Hälfte der Position)
    partial_price: float | None = None


@dataclass
class Stats:
    years: int = 0
    winners: int = 0
    losers: int = 0
    hit_rate: float = math.nan
    mean: float = math.nan
    median: float = math.nan
    std: float = math.nan
    annualized: float = math.nan
    best: float = math.nan
    worst: float = math.nan
    avg_gain: float = math.nan
    avg_loss: float = math.nan
    profit_factor: float = math.nan
    cumulative: float = math.nan
    avg_drawdown: float = math.nan
    max_drawdown: float = math.nan
    avg_adverse: float = math.nan  # Ø tiefster Stand unter dem Einstieg
    max_adverse: float = math.nan  # schlechtester tiefster Stand unter dem Einstieg
    avg_rise: float = math.nan
    calendar_days: float = math.nan
    trading_days: float = math.nan
    buy_hold_annual: float = math.nan  # Ø Jahresrendite (Kalenderjahre) zum Vergleich
    stopped: int = 0  # ausgestoppte Jahre (Stop Loss, Trailing Stop, Break-even-Stop)
    took_profit: int = 0  # Jahre mit erreichtem Take-Profit oder Saisonziel
    time_stopped: int = 0  # Jahre mit Verkauf durch den Zeit-Stop
    trend_stopped: int = 0  # Jahre mit Verkauf durch den Trendbruch
    partials: int = 0  # Jahre mit Teilverkauf
    ambiguous: int = 0  # Jahre, in denen Stop und Take-Profit am selben Tag lagen


def _window(prices: pd.Series, entry_target: date, exit_target: date) -> pd.Series:
    return prices[(prices.index >= pd.Timestamp(entry_target))
                  & (prices.index <= pd.Timestamp(exit_target))]  # fmt: skip


def year_result(
    prices: Prices,
    year: int,
    start: tuple[int, int],
    end: tuple[int, int],
    direction: int,
    stop_pct: float | None = None,
    rule: ExitRule | None = None,
    season_median: float | None = None,
) -> YearResult | None:
    """Ergebnis eines Jahres. `prices` als Kerzen (open, high, low, close) erlaubt Stop und
    Take-Profit im Tagesverlauf; mit reinen Schlusskursen wird auf Schlusskursbasis geprüft.
    `rule` hat Vorrang vor `stop_pct`. `season_median`: Median der Vorjahre für das Saisonziel."""
    rule = rule or ExitRule(stop_pct=stop_pct)
    entry_target = on_year(start, year)
    exit_target = on_year(end, year + 1 if end < start else year)
    if prices.empty or pd.Timestamp(entry_target) < prices.index[0]:
        return None
    path = _window(prices, entry_target, exit_target)
    if len(path) < 2:
        return None
    running = pd.Timestamp(exit_target) > prices.index[-1]
    if isinstance(path, pd.DataFrame):
        bars = path[["open", "high", "low", "close"]].to_numpy(dtype=float)
    else:
        bars = np.repeat(path.to_numpy(dtype=float)[:, None], 4, axis=1)
    before = None
    if rule.trend_days:  # Schlusskurse vor dem Einstieg für den gleitenden Durchschnitt
        series = close_prices(prices)
        pos = series.index.get_loc(path.index[0])
        before = series.iloc[max(pos - rule.trend_days + 1, 0) : pos].to_numpy(dtype=float)
    found = find_exit(bars, direction, rule, before, season_median)
    k, exit_price, stopped = found.index, found.price, found.stopped
    closes = bars[: k + 1, 3].copy()
    closes[k] = exit_price
    rel = closes / bars[0, 3]
    equity = 1 + direction * (rel - 1)
    p = found.partial_index
    if p is not None:  # ab dem Teilverkauf: Hälfte festgeschrieben, Hälfte läuft weiter
        fixed = 1 + direction * (found.partial_price / bars[0, 3] - 1)
        equity[p:] = PARTIAL_SHARE * fixed + (1 - PARTIAL_SHARE) * equity[p:]
    peak = np.maximum.accumulate(equity)  # Drawdown auf Schlusskursbasis (wie ohne Stop)
    return YearResult(
        year=year,
        entry_date=path.index[0].date(),
        entry_price=float(bars[0, 3]),
        exit_date=path.index[k].date(),
        exit_price=exit_price,
        return_pct=float(equity[-1] - 1) * 100,
        max_drawdown_pct=float((equity / peak - 1).min()) * 100,
        max_adverse_pct=_adverse(bars, k, exit_price, stopped, direction),
        max_rise_pct=float(max(equity.max() - 1, 0)) * 100,
        trading_days=k,
        running=running and found.reason == PLAN,
        stopped=stopped,
        exit_reason=found.reason,
        ambiguous=found.ambiguous,
        partial_date=path.index[p].date() if p is not None else None,
        partial_price=found.partial_price,
    )


def season_medians(
    prices: Prices, start: tuple[int, int], end: tuple[int, int], direction: int
) -> dict[int, float]:
    """Je Jahr der Median der Rendite des Zeitraums in den Vorjahren (ohne Ausstiegsregeln).

    Nur abgeschlossene frühere Jahre zählen; Jahre mit weniger als `MIN_PRIOR_YEARS`
    Vorjahren fehlen (dann gibt es kein Saisonziel).
    """
    closes = close_prices(prices)
    if closes.empty:
        return {}
    medians: dict[int, float] = {}
    earlier: list[float] = []
    for year in range(closes.index[0].year, closes.index[-1].year + 1):
        r = year_result(prices, year, start, end, direction)
        if r is None:
            continue
        if len(earlier) >= MIN_PRIOR_YEARS:
            medians[year] = float(np.median(earlier))
        if not r.running:
            earlier.append(r.return_pct)
    return medians


def year_results(
    prices: Prices,
    years: range,
    start: tuple[int, int],
    end: tuple[int, int],
    direction: int,
    rule: ExitRule,
    medians: dict[int, float] | None = None,
) -> list[YearResult]:
    """Ergebnisse der Jahre mit Daten; das Saisonziel je Jahr aus den Vorjahren."""
    if rule.season_target_pct and medians is None:
        medians = season_medians(prices, start, end, direction)
    medians = medians or {}
    return [
        r
        for y in years
        if (r := year_result(prices, y, start, end, direction, None, rule, medians.get(y)))
        is not None
    ]


def _adverse(bars: np.ndarray, k: int, exit_price: float, stopped: bool, direction: int) -> float:
    """Tiefster Stand unter dem Einstiegskurs in % (≤ 0), vom Tag nach dem Einstieg bis zum
    Ausstieg, mit dem Tagestief (Short: Tageshoch). Beim Stopp zählt der Verkaufskurs."""
    entry = bars[0, 3]
    col = 2 if direction > 0 else 1
    extremes = bars[1 : k + 1, col].copy()
    if not len(extremes):
        return 0.0
    if stopped:
        extremes[-1] = exit_price
    if direction > 0:
        return float(min(extremes.min() / entry - 1, 0.0)) * 100
    return float(min(-(extremes.max() / entry - 1), 0.0)) * 100


def summarize(results: list[YearResult], buy_hold_annual: float = math.nan) -> Stats:
    done = [r for r in results if not r.running]
    if not done:
        return Stats(buy_hold_annual=buy_hold_annual)
    r = np.array([x.return_pct for x in done])
    gains, losses = r[r > 0], r[r < 0]
    days = np.array([(x.exit_date - x.entry_date).days for x in done], dtype=float)
    growth = np.prod(1 + r / 100)
    geo = growth ** (1 / len(r))
    avg_days = float(days.mean())
    annualized = (geo ** (365 / avg_days) - 1) * 100 if avg_days > 0 and geo > 0 else math.nan
    return Stats(
        years=len(r),
        winners=int((r > 0).sum()),
        losers=int((r < 0).sum()),
        hit_rate=float((r > 0).mean() * 100),
        mean=float(r.mean()),
        median=float(np.median(r)),
        std=float(r.std(ddof=1)) if len(r) > 1 else math.nan,
        annualized=annualized,
        best=float(r.max()),
        worst=float(r.min()),
        avg_gain=float(gains.mean()) if len(gains) else math.nan,
        avg_loss=float(losses.mean()) if len(losses) else math.nan,
        profit_factor=float(gains.sum() / -losses.sum()) if len(losses) else math.inf,
        cumulative=float(growth - 1) * 100,
        avg_drawdown=float(np.mean([x.max_drawdown_pct for x in done])),
        max_drawdown=float(min(x.max_drawdown_pct for x in done)),
        avg_adverse=float(np.mean([x.max_adverse_pct for x in done])),
        max_adverse=float(min(x.max_adverse_pct for x in done)),
        avg_rise=float(np.mean([x.max_rise_pct for x in done])),
        calendar_days=avg_days,
        trading_days=float(np.mean([x.trading_days for x in done])),
        buy_hold_annual=buy_hold_annual,
        stopped=sum(1 for x in done if x.stopped),
        took_profit=sum(1 for x in done if x.exit_reason in TARGET_REASONS),
        time_stopped=sum(1 for x in done if x.exit_reason == TIME),
        trend_stopped=sum(1 for x in done if x.exit_reason == TREND),
        partials=sum(1 for x in done if x.partial_date is not None),
        ambiguous=sum(1 for x in done if x.ambiguous),
    )
