"""Ergebnis der Strategie-Simulation: Datenstrukturen, Kennzahlen und Hinweistexte."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date

import numpy as np
import pandas as pd

from seasonator.seasonal_exits import GUARD, PLAN, STOP_REASONS
from seasonator.seasonal_plan import REST, Group, Leg


@dataclass
class Trade:
    leg: int
    year: int
    entry_date: date
    exit_date: date
    entry_price: float
    exit_price: float
    amount: float  # investiert (EUR, vor Kosten)
    weight: float  # tatsächlich investierter Anteil am übergeordneten Strang
    pnl: float  # Ergebnis in EUR nach Kosten
    running: bool = False
    synthetic: bool = False  # ohne Kurse: Ø-Rendite angenommen (Kurse dann 1 → 1 + Ø)
    stopped: bool = False  # durch Stop Loss, Trailing Stop oder Break-even-Stop beendet
    exit_reason: str = PLAN  # siehe `seasonal_exits`

    @property
    def return_pct(self) -> float:
        return (self.exit_price / self.entry_price - 1) * 100


@dataclass
class GroupRun:
    """Ein Durchlauf eines Strangs mit Zeitraum (ein Jahr)."""

    group: str
    year: int
    start_date: date
    end_date: date
    start_value: float
    end_value: float
    running: bool = False

    @property
    def return_pct(self) -> float:
        return (self.end_value / self.start_value - 1) * 100 if self.start_value else math.nan


@dataclass
class Metrics:
    start: date
    end: date
    start_value: float
    end_value: float
    total_pct: float
    cagr: float
    volatility: float
    sharpe: float
    max_drawdown: float
    drawdown_peak: date | None
    drawdown_trough: date | None
    drawdown_recovered: date | None
    longest_underwater_days: int
    calmar: float
    best_year: float
    worst_year: float
    positive_years: int
    years: int


@dataclass
class LegSummary:
    leg: Leg
    trades: int
    hit_rate: float
    mean: float
    worst: float
    pnl: float
    years_total: int = 0  # Jahre im gewählten Zeitraum, in denen die Position vorgesehen war
    missing_years: list[int] = field(default_factory=list)  # davon ohne Kurse
    filled_years: list[int] = field(default_factory=list)  # davon mit angenommener Ø-Rendite
    assumed_mean: float | None = None  # angenommene Ø-Rendite in % (aus den Jahren mit Kursen)
    stopped: int = 0  # ausgestoppte Jahre (nur echte Kurse)
    early: int = 0  # Jahre mit vorzeitigem Ausstieg durch irgendeine Regel (nur echte Kurse)
    guard_exits: int = 0  # Verkäufe durch den Crash-Schutz
    guard_skipped: list[int] = field(default_factory=list)  # Jahre ganz unter Warnung (0 %)


@dataclass
class GroupSummary:
    group: Group | None  # None = Konto
    runs: int  # abgeschlossene Durchläufe (mit Zeitraum) bzw. volle Kalenderjahre (dauerhaft)
    mean: float  # Ø Rendite je Durchlauf bzw. Kalenderjahr in %
    hit_rate: float
    worst: float
    nav: pd.Series  # Wert je Werktag (bei Zeitraum außerhalb 0)
    end_share: float  # Anteil am Konto am Ende in %
    total: int = 0  # Durchläufe bzw. volle Jahre insgesamt
    missing_years: list[int] = field(default_factory=list)  # ausgelassen: Position ohne Kurse
    filled_years: list[int] = field(default_factory=list)  # mitgezählt, aber mit Ø-Annahmen


@dataclass
class Comparison:
    """Vergleichswert „kaufen und halten“ über denselben Zeitraum wie die Strategie."""

    symbol: str
    nav: pd.Series  # Wert je Werktag, startet beim Kontostand des ersten Kurstags
    metrics: Metrics
    yearly: pd.Series  # Rendite je Kalenderjahr in %


@dataclass
class Result:
    nav: pd.Series  # Kontostand je Werktag
    exposure: pd.Series  # investierter Anteil je Werktag (0–1)
    trades: list[Trade]
    metrics: Metrics
    yearly: pd.Series  # Rendite je Kalenderjahr in %
    legs: list[LegSummary]
    warnings: list[str] = field(default_factory=list)
    benchmark: pd.Series | None = None
    benchmark_metrics: Metrics | None = None
    benchmark_yearly: pd.Series | None = None
    comparisons: list[Comparison] = field(default_factory=list)  # bis zu drei Vergleichswerte
    groups: dict[str, GroupSummary] = field(default_factory=dict)  # Name → Auswertung
    group_runs: list[GroupRun] = field(default_factory=list)
    fill_notes: list[str] = field(default_factory=list)  # je Baustein: angenommene Jahre
    filled_years: list[int] = field(default_factory=list)  # Kalenderjahre mit Ø-Annahmen

    @property
    def avg_exposure(self) -> float:
        return float(self.exposure.mean() * 100)


def metrics(nav: pd.Series, cash_rate_pct: float = 0.0) -> Metrics:
    values = nav.to_numpy(dtype=float)
    start, end = nav.index[0], nav.index[-1]
    days = max((end - start).days, 1)
    total = values[-1] / values[0]
    cagr = (total ** (365.25 / days) - 1) * 100 if total > 0 else math.nan
    daily = nav.pct_change().dropna()
    vol = float(daily.std() * math.sqrt(252) * 100) if len(daily) > 1 else math.nan
    peak = np.maximum.accumulate(values)
    dd = values / peak - 1
    trough_i = int(dd.argmin())
    max_dd = float(dd[trough_i] * 100)
    peak_i = int(values[: trough_i + 1].argmax())
    recovered = None
    after = np.nonzero(values[trough_i:] >= values[peak_i])[0]
    if max_dd < 0 and len(after):
        recovered = nav.index[trough_i + int(after[0])].date()
    # längste Zeit unter dem bisherigen Hoch (Kalendertage)
    longest, run_start = 0, None
    for ts, under in zip(nav.index, dd < 0, strict=True):
        if under and run_start is None:
            run_start = ts
        elif not under and run_start is not None:
            longest = max(longest, (ts - run_start).days)
            run_start = None
    if run_start is not None:
        longest = max(longest, (nav.index[-1] - run_start).days)
    yearly = yearly_returns(nav)
    return Metrics(
        start=start.date(),
        end=end.date(),
        start_value=float(values[0]),
        end_value=float(values[-1]),
        total_pct=(total - 1) * 100,
        cagr=cagr,
        volatility=vol,
        sharpe=(cagr - cash_rate_pct) / vol if vol and vol > 0 else math.nan,
        max_drawdown=max_dd,
        drawdown_peak=nav.index[peak_i].date() if max_dd < 0 else None,
        drawdown_trough=nav.index[trough_i].date() if max_dd < 0 else None,
        drawdown_recovered=recovered,
        longest_underwater_days=longest,
        calmar=cagr / -max_dd if max_dd < 0 else math.nan,
        best_year=float(yearly.max()) if len(yearly) else math.nan,
        worst_year=float(yearly.min()) if len(yearly) else math.nan,
        positive_years=int((yearly > 0).sum()),
        years=len(yearly),
    )


def yearly_returns(nav: pd.Series) -> pd.Series:
    """Rendite je Kalenderjahr in % (erstes und letztes Jahr ggf. angebrochen)."""
    year_end = nav.groupby(nav.index.year).last()
    base = pd.Series([nav.iloc[0], *year_end.iloc[:-1]], index=year_end.index)
    return (year_end / base - 1) * 100


def compare_to(
    symbol: str, prices: pd.Series, nav: pd.Series, cash_rate_pct: float = 0.0
) -> Comparison | None:
    """Kurse auf die Werktage der Strategie legen und als Kontowert skalieren. Startet der
    Vergleichswert später als die Strategie, beginnt er beim damaligen Kontostand."""
    cal = nav.index
    b = prices.reindex(prices.index.union(cal)).ffill().reindex(cal).dropna()
    if len(b) < 2:
        return None
    b = b / b.iloc[0] * nav[b.index[0]]
    return Comparison(symbol, b, metrics(b, cash_rate_pct), yearly_returns(b))


def full_year_returns(nav: pd.Series) -> pd.Series:
    """Rendite je vollständigem Kalenderjahr (Daten bis mindestens 28.12.)."""
    yearly = yearly_returns(nav)
    last = nav.index[-1]
    if (last.month, last.day) < (12, 28):
        yearly = yearly[yearly.index < last.year]
    return yearly


def return_stats(values: list[float]) -> tuple[int, float, float, float]:
    r = np.array([v for v in values if math.isfinite(v)])
    if not len(r):
        return 0, math.nan, math.nan, math.nan
    return len(r), float(r.mean()), float((r > 0).mean() * 100), float(r.min())


def make_trade(
    pos: dict,
    cal: pd.DatetimeIndex,
    t: int,
    price: float,
    value: float,
    running: bool,
    reason: str = PLAN,
):
    return Trade(
        leg=pos["leg"],
        year=pos["year"],
        entry_date=cal[pos["entry"]].date(),
        exit_date=cal[t].date(),
        entry_price=pos["price"],
        exit_price=price,
        amount=pos["amount"],
        weight=pos["weight"],
        pnl=value - pos["amount"],
        running=running,
        synthetic=bool(pos.get("synthetic")),
        stopped=reason in STOP_REASONS,
        exit_reason=reason,
    )


def leg_summary(
    leg: Leg,
    k: int,
    trades: list[Trade],
    years_total: int,
    missing_years: list[int],
    filled_years: list[int],
    assumed_mean: float | None,
    guard_skipped: list[int] | None = None,
) -> LegSummary:
    # Statistik nur aus echten Kursen; angenommene Jahre zählen nicht mit. Mit Crash-Schutz kann
    # ein Jahr aus mehreren Käufen bestehen: Rendite je Jahr verkettet, Jahre ganz unter Warnung
    # zählen mit 0 % (Geld).
    own = [t for t in trades if t.leg == k and not t.synthetic]
    running_years = {t.year for t in own if t.running}
    done = [t for t in own if t.year not in running_years]
    growth: dict[int, float] = {}
    for t in done:
        growth[t.year] = growth.get(t.year, 1.0) * t.exit_price / t.entry_price
    skipped = list(guard_skipped or [])
    count, mean, hit, worst = return_stats(
        [(g - 1) * 100 for g in growth.values()] + [0.0] * len(skipped)
    )
    return LegSummary(
        leg=leg,
        trades=count,
        hit_rate=hit,
        mean=mean,
        worst=worst,
        pnl=float(sum(t.pnl for t in trades if t.leg == k)),
        years_total=years_total,
        missing_years=missing_years,
        filled_years=filled_years,
        assumed_mean=assumed_mean,
        stopped=sum(1 for t in done if t.stopped),
        early=len({t.year for t in done if t.exit_reason not in (PLAN, GUARD)}),
        guard_exits=sum(1 for t in own if t.exit_reason == GUARD),
        guard_skipped=skipped,
    )


def group_summaries(
    names: list[str],
    gmap: dict[str, Group],
    legs: list[Leg],
    values: dict[str, np.ndarray],
    cal: pd.DatetimeIndex,
    runs: list[GroupRun],
    missing: list[tuple[int, int, date]],
    assumed: dict[int, float | None],
    fill_missing: bool,
) -> dict[str, GroupSummary]:
    """Kennzahlen je Strang und für das Konto.

    `missing`: (Position, Jahr, Einstiegstag) ohne Kurs; `assumed`: Ø-Rendite je Position aus
    den Jahren mit Kursen (None = keine). Durchläufe bzw. Jahre ohne Kurse zählen nicht, außer
    sie wurden mit der Ø-Rendite aufgefüllt.
    """
    last = len(cal) - 1
    # Positionen je Strang (auch in Untersträngen), für die Prüfung auf fehlende Kurse
    below: dict[str, set[int]] = {n: set() for n in names}
    for k, leg in enumerate(legs):
        name = leg.parent
        while True:
            below[name].add(k)
            if name == REST:
                break
            name = gmap[name].parent
    no_mean = {k for k in range(len(legs)) if assumed[k] is None}

    def unfillable(name: str, bad: set[int]) -> set[int]:
        """Jahre, in denen ein Baustein ganz ohne Kurse (auch ohne Ø) blieb."""
        return {y for k, y, _d in missing if k in below[name] and k in no_mean and y in bad}

    summaries = {}
    for n in names:
        series = pd.Series(values[n], index=cal)
        g = gmap.get(n)
        gaps = [(k, d) for k, _y, d in missing if k in below[n]]
        if g is not None and g.windowed:
            own = [r for r in runs if r.group == n and not r.running]
            # Ein Durchlauf zählt nur, wenn alle Positionen darin Kurse hatten
            bad = {r.year for r in own if any(r.start_date <= d <= r.end_date for _k, d in gaps)}
            skip = bad if not fill_missing else unfillable(n, bad)
            done = [r.return_pct for r in own if r.year not in skip]
            total = len(own)
        else:
            yearly = full_year_returns(series) if series.iloc[0] > 0 else pd.Series(dtype=float)
            bad = {d.year for _k, d in gaps} & set(yearly.index)
            skip = bad if not fill_missing else unfillable(n, bad)
            done = [v for y, v in yearly.items() if y not in skip]
            total = len(yearly)
        count, mean, hit, worst = return_stats(done)
        account = values[REST][last]
        summaries[n] = GroupSummary(
            group=g, runs=count, mean=mean, hit_rate=hit, worst=worst, nav=series,
            end_share=float(values[n][last] / account * 100) if account else 0.0,
            total=total, missing_years=sorted(skip), filled_years=sorted(bad - skip),
        )  # fmt: skip
    return summaries
