"""Kursreihen der Saison: Yahoo-Kerzen laden, vor Auflage nachbilden, in EUR/USD umrechnen.

Die Dateien liegen lokal (`<data>/history/yahoo/`, `<data>/history/fred/`) und werden höchstens
einen Tag alt verwendet. `Preloader` lädt die ganze Merkliste im Hintergrund (erster Start der
eigenständigen Version), damit die Seiten danach ohne Wartezeit rechnen.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date

import pandas as pd

from seasonator import seasonal, seasonal_guard, seasonal_indicators
from seasonator.seasonal_plan import Leg
from seasonator.storage.history_store import HistoryStore, ensure_prices, ensure_rate

log = logging.getLogger(__name__)

MAX_AGE_DAYS = 1


def load_prices(
    store: HistoryStore, symbol: str, max_age_days: float = MAX_AGE_DAYS
) -> pd.DataFrame | None:
    """Tageskerzen von Yahoo (lokal zwischengespeichert, standardmäßig höchstens einen Tag alt)."""
    if symbol in ensure_prices(store, {symbol}, max_age_days=max_age_days):
        return None
    return pd.read_parquet(store.daily_path(symbol))


def load_usd_per_eur(store: HistoryStore) -> pd.Series | None:
    """EUR/USD-Referenzkurs von FRED (lokal, höchstens einen Tag alt)."""
    if not ensure_rate(store, seasonal.EUR_USD, MAX_AGE_DAYS):
        return None
    df = pd.read_parquet(store.rate_path(seasonal.EUR_USD))
    return pd.Series(df["value"].to_numpy(dtype=float), index=pd.to_datetime(df["date"]))


def load_market_warning(
    store: HistoryStore, max_age_days: float = MAX_AGE_DAYS
) -> pd.Series | None:
    """Signal „Trend + Konjunktur“ je Handelstag aus S&P 500 (Yahoo) und US-Arbeitslosenquote
    (FRED); None, wenn eine der Reihen nicht zu laden ist."""
    index = load_prices(store, seasonal_guard.MARKET_INDEX, max_age_days)
    if index is None or not ensure_rate(store, seasonal_guard.UNEMPLOYMENT, MAX_AGE_DAYS):
        return None
    df = pd.read_parquet(store.rate_path(seasonal_guard.UNEMPLOYMENT))
    rate = pd.Series(df["value"].to_numpy(dtype=float), index=pd.to_datetime(df["date"]))
    return seasonal_guard.market_warning(seasonal.price_frame(index)["close"], rate)


def load_rate(store: HistoryStore, series: str) -> pd.Series | None:
    """FRED-Reihe (lokal, höchstens einen Tag alt) als Werte je Datum."""
    if not ensure_rate(store, series, MAX_AGE_DAYS):
        return None
    df = pd.read_parquet(store.rate_path(series))
    return pd.Series(df["value"].to_numpy(dtype=float), index=pd.to_datetime(df["date"]))


def load_indicator_inputs(store: HistoryStore, close: pd.Series) -> seasonal_indicators.Inputs:
    """Rohdaten der Crash-Indikatoren (S&P 500 und VIX von Yahoo, Wirtschaftsdaten von FRED)."""
    inputs = seasonal_indicators.Inputs(close=close)

    def yahoo(symbol: str) -> pd.Series | None:
        df = load_prices(store, symbol)
        if df is None:
            inputs.missing.append(symbol)
            return None
        return seasonal.price_series(df)

    def fred(series: str) -> pd.Series | None:
        s = load_rate(store, series)
        if s is None:
            inputs.missing.append(series)
        return s

    inputs.sp500 = yahoo(seasonal_guard.MARKET_INDEX)
    inputs.vix = yahoo(seasonal_indicators.VIX)
    inputs.unemployment = fred(seasonal_guard.UNEMPLOYMENT)
    inputs.curve_long = fred(seasonal_indicators.CURVE_LONG)
    inputs.curve_short = fred(seasonal_indicators.CURVE_SHORT)
    inputs.credit_spread = fred(seasonal_indicators.CREDIT_SPREAD)
    inputs.nfci = fred(seasonal_indicators.FINANCIAL_CONDITIONS)
    return inputs


@dataclass
class Prices:
    bars: pd.DataFrame  # bereinigte Kerzen open, high, low, close
    currency: str | None
    real_from: date | None  # erster Tag mit echten Kursen, falls davor nachgebildet

    @property
    def series(self) -> pd.Series:
        return self.bars["close"]


def load_series(
    store: HistoryStore,
    watch: seasonal.Watch,
    proxy: bool = True,
    currency: str | None = None,
    max_age_days: float = MAX_AGE_DAYS,
) -> Prices | None:
    """Kerzen eines Werts: echte Kurse ab `data_from`, davor wahlweise die Nachbildung;
    auf Wunsch in `currency` umgerechnet (nur EUR ↔ USD)."""
    df = load_prices(store, watch.data_symbol, max_age_days)
    if df is None:
        return None
    prices = seasonal.price_frame(df)
    if watch.data_from:
        prices = prices[prices.index >= pd.Timestamp(watch.data_from)]
    use_proxy = proxy and watch.proxy is not None and watch.currency is not None
    convert = currency is not None and watch.currency is not None and currency != watch.currency
    fx = None
    if (use_proxy and watch.proxy_currency != watch.currency) or convert:
        fx = load_usd_per_eur(store)
    real_from = None
    if use_proxy:
        raw = load_prices(store, watch.proxy)  # Nachbildung: nur die Vergangenheit
        if raw is not None:
            try:
                substitute = seasonal.to_currency(
                    seasonal.price_frame(raw), watch.proxy_currency, watch.currency, fx
                )
                prices, real_from = seasonal.splice(prices, substitute)
            except ValueError as exc:
                log.warning("Nachbildung %s: %s", watch.symbol, exc)
    if convert:
        try:
            prices = seasonal.to_currency(prices, watch.currency, currency, fx)
        except ValueError as exc:
            log.warning("Umrechnung %s: %s", watch.symbol, exc)
            return None
        return Prices(prices, currency, real_from)
    return Prices(prices, watch.currency, real_from)


def guard_statuses(
    store: HistoryStore,
    legs: Iterable[Leg],
    watches: tuple[seasonal.Watch, ...] = seasonal.WATCHLIST,
    currency: str = "EUR",
    max_age_days: float = MAX_AGE_DAYS,
) -> dict[tuple[str, str], seasonal_guard.Status]:
    """Aktueller Stand des Crash-Schutzes je (Wert, Stufe) der Positionen mit Schutz; der Trend
    wird wie in der Simulation auf den Kurs in `currency` gerechnet. `max_age_days`: Alter der
    Kurse (für Benachrichtigungen kürzer)."""
    out: dict[tuple[str, str], seasonal_guard.Status] = {}
    market: pd.Series | None = None
    market_loaded = False
    for leg in legs:
        key = (leg.symbol, leg.guard or "")
        if not leg.guard or key in out:
            continue
        if leg.guard == seasonal_guard.MARKET:
            if not market_loaded:
                market, market_loaded = load_market_warning(store, max_age_days), True
            warning = market
        else:
            watch = seasonal.watch_for(leg.symbol, watches)
            loaded = load_series(store, watch, True, currency, max_age_days)
            warning = seasonal_guard.trend_warning(loaded.series) if loaded else None
        out[key] = seasonal_guard.status(leg.guard, warning)
    return out


@dataclass
class Preloader:
    """Lädt Kurse im Hintergrund und meldet den Fortschritt (für einen Hinweis auf den Seiten)."""

    store: HistoryStore
    total: int = 0
    done: int = 0
    current: str | None = None
    failed: list[str] = field(default_factory=list)
    running: bool = False
    _thread: threading.Thread | None = field(default=None, repr=False)

    def start(self, symbols: Iterable[str], fx: bool = True) -> None:
        if self.running:
            return
        todo = list(symbols)
        self.total, self.done, self.failed, self.running = len(todo) + int(fx), 0, [], True
        self._thread = threading.Thread(target=self._run, args=(todo, fx), daemon=True)
        self._thread.start()

    def join(self, timeout: float | None = None) -> None:
        if self._thread is not None:
            self._thread.join(timeout)

    def _run(self, symbols: list[str], fx: bool) -> None:
        try:
            if fx:
                self.current = "EUR/USD"
                ensure_rate(self.store, seasonal.EUR_USD, MAX_AGE_DAYS)
                self.done += 1
            for sym in symbols:
                self.current = sym
                if ensure_prices(self.store, {sym}, MAX_AGE_DAYS):
                    self.failed.append(sym)
                self.done += 1
        except Exception:  # noqa: BLE001 – Hintergrundaufgabe darf die App nicht beenden
            log.exception("Kurse vorab laden")
        finally:
            self.current, self.running = None, False
        log.info("Kurse geladen: %d Werte, ohne Daten: %s", self.done, self.failed or "keine")
