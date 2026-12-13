"""Ablage der langen Historie (Yahoo-Tageskerzen, FRED-Reihen) und Nachladen veralteter Dateien.

Dateien: `<root>/yahoo/<ticker>.parquet` und `<root>/fred/<reihe>.parquet`.
"""

from __future__ import annotations

import logging
import threading
import time
from pathlib import Path

import pandas as pd

from seasonator.providers import fred, yahoo

log = logging.getLogger(__name__)

DAY_SECONDS = 86400
# Je Datei nur ein Download gleichzeitig (Hintergrund-Laden und Seitenaufrufe greifen parallel zu)
_locks: dict[Path, threading.Lock] = {}
_locks_guard = threading.Lock()


def _lock(path: Path) -> threading.Lock:
    with _locks_guard:
        return _locks.setdefault(path, threading.Lock())


class HistoryStore:
    def __init__(self, root: Path) -> None:
        self.root = root

    def daily_path(self, symbol: str) -> Path:
        return self.root / "yahoo" / f"{symbol}.parquet"

    def rate_path(self, series: str) -> Path:
        return self.root / "fred" / f"{series}.parquet"

    def read_daily(self, symbol: str) -> pd.DataFrame:
        path = self.daily_path(symbol)
        if not path.exists():
            raise SystemExit(
                f"Keine Yahoo-Historie für {symbol} – noch nicht geladen."
            )
        return pd.read_parquet(path)

    def read_rate(self, series: str = "DFF") -> pd.DataFrame:
        path = self.rate_path(series)
        if not path.exists():
            raise SystemExit(f"Keine Zinsreihe {series} – noch nicht geladen.")
        return pd.read_parquet(path)


def _write(df: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    df.to_parquet(tmp, index=False)
    tmp.replace(path)


def is_fresh(path: Path, max_age_days: float) -> bool:
    return path.exists() and time.time() - path.stat().st_mtime < max_age_days * DAY_SECONDS


def ensure_prices(store: HistoryStore, symbols: set[str], max_age_days: float = 1) -> set[str]:
    """Lädt fehlende oder veraltete Tageskerzen von Yahoo; liefert die Ticker ohne Daten."""
    missing = set()
    for sym in sorted(symbols):
        path = store.daily_path(sym)
        with _lock(path):
            if is_fresh(path, max_age_days):
                continue
            try:
                _write(yahoo.fetch_daily(sym), path)
            except (ValueError, OSError) as exc:
                log.warning("Yahoo %s: keine Daten (%s)", sym, exc)
                if not path.exists():
                    missing.add(sym)
    return missing


def ensure_rate(store: HistoryStore, series: str, max_age_days: float = 1) -> bool:
    """Lädt eine FRED-Reihe, wenn sie fehlt oder veraltet ist; True, wenn eine Datei vorliegt."""
    path = store.rate_path(series)
    with _lock(path):
        if not is_fresh(path, max_age_days):
            try:
                _write(fred.fetch_series(series), path)
            except (OSError, ValueError) as exc:
                log.warning("FRED %s: %s", series, exc)
    return path.exists()
