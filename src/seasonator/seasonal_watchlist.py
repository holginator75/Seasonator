"""Merkliste der Saison: feste Werte (`seasonal.WATCHLIST`) plus eigene Werte des Users.

Eigene Werte stehen in der Tabelle `seasonal_watch`. Beim Hinzufügen werden Name und Währung
bei Yahoo nachgeschlagen und die ganze Kurshistorie geladen; ohne Kurse wird nichts gespeichert.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from seasonator.db.models import SeasonalWatch
from seasonator.providers import yahoo
from seasonator.seasonal import WATCHLIST, Watch
from seasonator.storage.history_store import HistoryStore, ensure_prices

TICKER = re.compile(r"^[A-Z0-9^][A-Z0-9.\-=^]{0,31}$")
CONVERTIBLE = ("EUR", "USD")  # die Saison-Strategie rechnet nur diese Währungen in EUR um


def normalize(text: str) -> str:
    """Eingabe → Yahoo-Ticker (Großbuchstaben, ohne Leerzeichen); wirft ValueError."""
    ticker = text.strip().upper()
    if not TICKER.match(ticker):
        raise ValueError(f"„{text.strip()}“ ist kein gültiger Yahoo-Ticker (z. B. SAP.DE, AAPL)")
    return ticker


def to_watch(row: SeasonalWatch) -> Watch:
    return Watch(row.symbol, row.symbol, row.name, currency=row.currency, custom=True)


def custom_watches(session: Session) -> list[Watch]:
    rows = session.scalars(select(SeasonalWatch).order_by(SeasonalWatch.symbol))
    return [to_watch(r) for r in rows]


def all_watches(session: Session) -> tuple[Watch, ...]:
    """Feste und eigene Werte; eigene, die es in der festen Liste schon gibt, fallen heraus."""
    fixed = {k for w in WATCHLIST for k in (w.symbol, w.data_symbol.upper())}
    return WATCHLIST + tuple(w for w in custom_watches(session) if w.symbol not in fixed)


def find(watches: tuple[Watch, ...], ticker: str) -> Watch | None:
    key = ticker.upper()
    return next((w for w in watches if key in (w.symbol, w.data_symbol.upper())), None)


def symbols_to_load(watches: tuple[Watch, ...]) -> list[str]:
    """Alle Yahoo-Ticker der Merkliste samt Vorbildern der Nachbildung (ohne Doppelte)."""
    out = [w.data_symbol for w in watches] + [w.proxy for w in watches if w.proxy]
    return list(dict.fromkeys(out))


@dataclass(frozen=True)
class Added:
    watch: Watch
    first_day: date
    last_day: date
    days: int

    @property
    def strategy_ready(self) -> bool:
        """Lässt sich in der Saison-Strategie (Rechnung in EUR) verwenden."""
        return self.watch.currency in CONVERTIBLE


def add_watch(
    session: Session,
    store: HistoryStore,
    text: str,
    name: str | None = None,
    fetch_info: Callable[[str], yahoo.Info] | None = None,
) -> Added:
    """Wert prüfen, Kurse laden und speichern. Fehler als ValueError mit Text für den User."""
    ticker = normalize(text)
    existing = find(all_watches(session), ticker)
    if existing is not None:
        raise ValueError(f"{existing.symbol} steht schon in der Merkliste")
    try:
        info = (fetch_info or yahoo.fetch_info)(ticker)
    except OSError as exc:  # requests-Fehler sind OSError
        raise ValueError(f"Yahoo nicht erreichbar ({exc}). Später noch einmal versuchen.") from exc
    if ensure_prices(store, {ticker}, max_age_days=0):
        raise ValueError(f"Yahoo liefert keine Kurshistorie für {ticker}")
    bars = pd.read_parquet(store.daily_path(ticker), columns=["date"])
    if bars.empty:
        raise ValueError(f"Yahoo liefert keine Kurshistorie für {ticker}")
    row = SeasonalWatch(
        symbol=ticker,
        name=(name or "").strip()[:120] or info.name[:120] or ticker,
        currency=info.currency,
        added=datetime.now(UTC),
    )
    session.add(row)
    session.flush()
    days = pd.to_datetime(bars["date"])
    return Added(to_watch(row), days.min().date(), days.max().date(), len(days))


def remove_watch(session: Session, symbol: str) -> bool:
    """Eigenen Wert entfernen (die Kursdatei bleibt liegen); feste Werte bleiben."""
    row = session.scalar(select(SeasonalWatch).where(SeasonalWatch.symbol == symbol.upper()))
    if row is None:
        return False
    session.delete(row)
    return True


@dataclass(frozen=True)
class Coverage:
    first_day: date | None
    last_day: date | None


def coverage(store: HistoryStore, symbol: str) -> Coverage:
    """Erster und letzter Kurstag der lokalen Datei (ohne Download)."""
    path = store.daily_path(symbol)
    if not path.exists():
        return Coverage(None, None)
    days = pd.to_datetime(pd.read_parquet(path, columns=["date"])["date"])
    if days.empty:
        return Coverage(None, None)
    return Coverage(days.min().date(), days.max().date())


def export_custom(session: Session) -> list[dict]:
    """Eigene Werte als einfache Liste (Vorbelegung des weitergegebenen Pakets)."""
    rows = session.scalars(select(SeasonalWatch).order_by(SeasonalWatch.symbol))
    return [{"symbol": r.symbol, "name": r.name, "currency": r.currency} for r in rows]


def import_custom(session: Session, items: list[dict]) -> int:
    """Eigene Werte aus `export_custom` übernehmen (vorhandene bleiben); Anzahl der neuen."""
    known = {w.symbol for w in all_watches(session)}
    count = 0
    for item in items:
        symbol = normalize(item["symbol"])
        if symbol in known:
            continue
        name = item.get("name") or symbol
        row = SeasonalWatch(symbol=symbol, name=name, currency=item.get("currency"))
        row.added = datetime.now(UTC)
        session.add(row)
        known.add(symbol)
        count += 1
    return count
