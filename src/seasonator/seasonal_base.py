"""Grundlagen der Saison-Auswertung: Werte der Merkliste, Tagesangaben (TT.MM.), Kursreihen.

- Kurs ist der dividendenbereinigte Schlusskurs (`adj_close`, Gesamtrendite), sonst `close`;
  Eröffnung, Hoch und Tief werden mit demselben Faktor bereinigt.
- 29.02. gilt in Nicht-Schaltjahren als 28.02.
"""

from __future__ import annotations

import calendar
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd

REFERENCE_YEAR = 2000  # Schaltjahr, nur für die X-Achse des saisonalen Verlaufs


@dataclass(frozen=True)
class Watch:
    symbol: str  # Kürzel wie beim Broker
    data_symbol: str  # bei Yahoo
    name: str
    currency: str | None = "EUR"  # Währung der Kurse von `data_symbol` (None = unbekannt)
    note: str | None = None
    data_from: date | None = None  # ältere Yahoo-Kurse fehlerhaft → erst ab hier echte Kurse
    proxy: str | None = None  # Yahoo-Ticker zur Nachbildung vor Auflage bzw. vor `data_from`
    proxy_currency: str = "USD"
    proxy_name: str | None = None
    custom: bool = False  # vom User ergänzt (Tabelle `seasonal_watch`), entfernbar


YAHOO_GAP_2010 = "Yahoo-Kurse vor dem 01.11.2010 fehlerhaft (Sprung um rund −25 % an einem Tag)"
JUMP_PCT = 20.0  # Tagesbewegung, ab der die Seite auf mögliche Datenfehler hinweist
EUR_USD = "DEXUSEU"  # FRED: US-Dollar je Euro, täglich seit 1999
WATCHLIST: tuple[Watch, ...] = (
    Watch("SXR8", "SXR8.DE", "iShares Core S&P 500", note=YAHOO_GAP_2010,
          data_from=date(2010, 11, 1), proxy="SPY", proxy_name="SPDR S&P 500 ETF (SPY)"),
    Watch("SXRV", "SXRV.DE", "iShares Nasdaq 100", note=YAHOO_GAP_2010,
          data_from=date(2010, 11, 1), proxy="QQQ", proxy_name="Invesco QQQ (QQQ)"),
    Watch("QDVE", "QDVE.DE", "iShares S&P 500 Information Technology"),
    Watch("EXS1", "EXS1.DE", "iShares Core DAX", proxy="^GDAXI", proxy_currency="EUR",
          proxy_name="DAX-Index (Performance)"),
    Watch("C005", "C005.DE", "Amundi SDAX"),
    Watch("EXI1", "EXI1.DE", "iShares SLI (Schweiz)"),
    Watch("PPFB", "PPFB.DE", "iShares Physical Gold", proxy="GC=F", proxy_name="Gold-Future"),
    Watch("XGDU", "XGDU.DE", "Xtrackers Physical Gold", proxy="GC=F", proxy_name="Gold-Future"),
    Watch("XPPT", "XPPT.DE", "Xtrackers Physical Platinum", proxy="PL=F",
          proxy_name="Platin-Future"),
    Watch("PPFD", "ISLN.L", "iShares Physical Silver", currency="USD",
          note="Kurse aus London in USD (Xetra-Notiz bei Yahoo nicht verfügbar)",
          proxy="SI=F", proxy_name="Silber-Future"),
    Watch("VZLA", "VZLA", "Vizsla Silver", currency="USD"),
    Watch("BRK.B", "BRK-B", "Berkshire Hathaway B", currency="USD"),
)  # fmt: skip


Prices = pd.Series | pd.DataFrame  # Schlusskurse oder Kerzen (open, high, low, close)


def close_prices(prices: Prices) -> pd.Series:
    return prices["close"] if isinstance(prices, pd.DataFrame) else prices


def to_currency(prices: Prices, source: str, target: str, usd_per_eur: pd.Series | None) -> Prices:
    """Kurse von `source` in `target` umrechnen (nur EUR ↔ USD; Kurs mit dem letzten Fixing)."""
    if source == target:
        return prices
    if {source, target} != {"EUR", "USD"} or usd_per_eur is None:
        raise ValueError(f"Umrechnung {source} → {target} nicht möglich")
    fx = usd_per_eur.reindex(usd_per_eur.index.union(prices.index)).ffill().reindex(prices.index)
    if isinstance(prices, pd.DataFrame):
        out = prices.div(fx, axis=0) if source == "USD" else prices.mul(fx, axis=0)
    else:
        out = prices / fx if source == "USD" else prices * fx
    return out.dropna()


def splice(actual: Prices, proxy: Prices) -> tuple[Prices, date | None]:
    """Vor dem ersten echten Kurs die Renditen der Nachbildung anhängen (Kursniveau angepasst).

    Liefert die Reihe und den ersten Tag mit echten Kursen (None ohne Nachbildung).
    """
    if actual.empty or proxy.empty:
        return actual, None
    first = actual.index[0]
    base = close_prices(proxy).asof(first)
    earlier = proxy[proxy.index < first]
    if earlier.empty or not np.isfinite(base) or base <= 0:
        return actual, None
    scaled = earlier / base * close_prices(actual).iloc[0]
    return pd.concat([scaled, actual]), first.date()


def jumps(prices: pd.Series, limit_pct: float = JUMP_PCT) -> list[tuple[date, float]]:
    """Tage mit Kursänderung über `limit_pct` (Hinweis auf Splits oder Datenfehler)."""
    change = prices.pct_change() * 100
    hits = change[change.abs() > limit_pct]
    return [(ts.date(), float(v)) for ts, v in hits.items()]


def watch_for(symbol: str, watches: Sequence[Watch] = WATCHLIST) -> Watch:
    """Eintrag der Liste (Standard: feste Merkliste) oder freier Yahoo-Ticker."""
    key = symbol.strip().upper()
    for w in watches:
        if key in (w.symbol, w.data_symbol.upper()):
            return w
    return Watch(key, key, key, currency=guess_currency(key))


EUR_SUFFIXES = (".DE", ".F", ".SG", ".MU", ".DU", ".HM", ".BE", ".PA", ".AS", ".MI", ".BR", ".MC")


def guess_currency(symbol: str) -> str | None:
    """Währung eines freien Yahoo-Tickers: ohne Börsenkürzel USD, Euro-Börsen EUR."""
    if "." not in symbol:
        return "USD"
    return "EUR" if symbol.upper().endswith(EUR_SUFFIXES) else None


def parse_day(text: str) -> tuple[int, int]:
    """„15.10“, „15.10.“ oder „2024-10-15“ → (Monat, Tag)."""
    raw = text.strip().rstrip(".")
    if "-" in raw:
        parts = raw.split("-")
        month, day = int(parts[-2]), int(parts[-1])
    else:
        parts = raw.split(".")
        if len(parts) < 2:
            raise ValueError(f"Datum „{text}“ bitte als TT.MM angeben")
        day, month = int(parts[0]), int(parts[1])
    date(REFERENCE_YEAR, month, day)  # prüft Gültigkeit (29.02. erlaubt)
    return month, day


def format_day(md: tuple[int, int]) -> str:
    return f"{md[1]:02d}.{md[0]:02d}."


def on_year(md: tuple[int, int], year: int) -> date:
    month, day = md
    if month == 2 and day == 29 and not calendar.isleap(year):
        day = 28
    return date(year, month, day)


def price_series(df: pd.DataFrame) -> pd.Series:
    """Tageskerzen (`date`, `close`, optional `adj_close`) → Schlusskurse mit DatetimeIndex."""
    col = "adj_close" if "adj_close" in df and df["adj_close"].notna().any() else "close"
    s = pd.Series(df[col].to_numpy(dtype=float), index=pd.to_datetime(df["date"]))
    s = s[s.notna() & (s > 0)]
    return s[~s.index.duplicated(keep="last")].sort_index()


def price_frame(df: pd.DataFrame) -> pd.DataFrame:
    """Tageskerzen → bereinigte Kerzen `open`, `high`, `low`, `close` (Faktor adj_close/close).

    Fehlende Eröffnung, Hoch oder Tief werden durch den Schlusskurs ersetzt.
    """
    close = price_series(df)
    raw = df.assign(date=pd.to_datetime(df["date"])).drop_duplicates("date", keep="last")
    raw = raw.set_index("date").reindex(close.index)
    factor = close / raw["close"].astype(float) if "adj_close" in raw else 1.0
    frame = pd.DataFrame({"close": close}, index=close.index)
    for col in ("open", "high", "low"):
        values = raw[col].astype(float) * factor if col in raw else close
        frame[col] = values.where(values > 0).fillna(close)
    frame["high"] = frame[["high", "open", "close"]].max(axis=1)
    frame["low"] = frame[["low", "open", "close"]].min(axis=1)
    return frame[["open", "high", "low", "close"]]


def as_bars(df: pd.DataFrame | pd.Series) -> Prices:
    """Eingabe vereinheitlichen: Schlusskurse bleiben Series, Yahoo-Rohdaten werden Kerzen."""
    if isinstance(df, pd.Series):
        return df
    if {"open", "high", "low", "close"} <= set(df.columns) and "date" not in df.columns:
        return df  # bereits bereinigte Kerzen
    if {"open", "high", "low"} <= set(df.columns):
        return price_frame(df)
    return price_series(df)
