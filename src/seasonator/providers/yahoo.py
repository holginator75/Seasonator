"""Yahoo-Chart-API (inoffiziell, dieselbe Quelle wie yfinance): lange Tageshistorie von ETFs.

Nur als Fallback für Zeiträume, die Alpaca nicht abdeckt (vor 2016). Die Daten werden einmal
lokal gespeichert und als Quelle „yahoo“ geführt. `close` ist der offizielle Schlusskurs
(splitbereinigt); `adj_close` enthält zusätzlich Dividenden (Gesamtrendite).
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pandas as pd
import requests

log = logging.getLogger(__name__)

CHART_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
HEADERS = {"User-Agent": "Mozilla/5.0"}
MAX_RETRIES = 4
NY = ZoneInfo("America/New_York")  # Handelstag der Kerzen (wie market_calendar.NY)


def fetch_daily(symbol: str, session: requests.Session | None = None) -> pd.DataFrame:
    """Alle Tageskerzen seit Handelsbeginn des Wertes."""
    session = session or requests.Session()
    params: dict[str, str | int] = {
        "period1": 0,
        "period2": int(datetime.now(UTC).timestamp()),
        "interval": "1d",
        "events": "div,splits",
    }
    url = CHART_URL.format(symbol=symbol)
    for attempt in range(MAX_RETRIES):
        try:
            response = session.get(url, params=params, headers=HEADERS, timeout=30)
            if response.status_code == 429 or response.status_code >= 500:
                raise requests.HTTPError(f"HTTP {response.status_code}")
            if response.status_code == 404:
                # Unbekannter Ticker: eindeutig, kein neuer Versuch
                raise ValueError(f"Yahoo: {symbol} nicht gefunden")
            response.raise_for_status()
            return parse_chart(response.json())
        except (requests.ConnectionError, requests.Timeout, requests.HTTPError) as exc:
            if attempt == MAX_RETRIES - 1:
                raise
            delay = 2 ** (attempt + 1)
            log.warning("Yahoo %s: %s, neuer Versuch in %d s", symbol, exc, delay)
            time.sleep(delay)
    raise RuntimeError("unerreichbar")


@dataclass(frozen=True)
class Info:
    """Stammdaten eines Tickers aus der Chart-API."""

    symbol: str
    name: str
    currency: str | None
    exchange: str | None


def fetch_info(symbol: str, session: requests.Session | None = None) -> Info:
    """Name, Währung und Börse eines Tickers (kurze Abfrage, ein Monat Kurse)."""
    session = session or requests.Session()
    response = session.get(
        CHART_URL.format(symbol=symbol),
        params={"range": "1mo", "interval": "1d"},
        headers=HEADERS,
        timeout=30,
    )
    if response.status_code == 404:
        raise ValueError(f"Yahoo kennt den Ticker „{symbol}“ nicht")
    response.raise_for_status()
    return parse_info(response.json())


def parse_info(payload: dict) -> Info:
    error = payload.get("chart", {}).get("error")
    if error:
        raise ValueError(f"Yahoo: {error.get('description') or error}")
    results = payload["chart"].get("result") or []
    if not results:
        raise ValueError("Yahoo: keine Daten")
    meta = results[0].get("meta", {})
    symbol = meta.get("symbol", "")
    name = meta.get("longName") or meta.get("shortName") or symbol
    return Info(symbol, name, meta.get("currency"), meta.get("fullExchangeName"))


def parse_chart(payload: dict) -> pd.DataFrame:
    """Antwort der Chart-API → `date`, `open`, `high`, `low`, `close`, `adj_close`, `volume`."""
    error = payload.get("chart", {}).get("error")
    if error:
        raise ValueError(f"Yahoo: {error}")
    result = payload["chart"]["result"][0]
    quote = result["indicators"]["quote"][0]
    adj = result["indicators"].get("adjclose", [{}])[0].get("adjclose", quote["close"])
    df = pd.DataFrame(
        {
            "date": pd.to_datetime(result["timestamp"], unit="s", utc=True).tz_convert(NY).date,
            "open": quote["open"],
            "high": quote["high"],
            "low": quote["low"],
            "close": quote["close"],
            "adj_close": adj,
            "volume": quote["volume"],
        }
    )
    df = df.dropna(subset=["open", "high", "low", "close"])
    return df.drop_duplicates("date", keep="last").sort_values("date", ignore_index=True)
