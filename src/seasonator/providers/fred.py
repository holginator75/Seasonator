"""FRED (Federal Reserve Bank of St. Louis): Zinsreihen als CSV, ohne API-Schlüssel."""

from __future__ import annotations

import io

import pandas as pd
import requests

CSV_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv"


def fetch_series(series_id: str, session: requests.Session | None = None) -> pd.DataFrame:
    """Ganze Reihe als `date`, `value` (Prozent p. a. bei Zinsreihen wie `DFF`)."""
    session = session or requests.Session()
    response = session.get(CSV_URL, params={"id": series_id}, timeout=30)
    response.raise_for_status()
    return parse_csv(response.text)


def parse_csv(text: str) -> pd.DataFrame:
    raw = pd.read_csv(io.StringIO(text))
    date_col, value_col = raw.columns[0], raw.columns[1]
    # Fehlende Werte stehen als „.“ in der Datei.
    values = pd.to_numeric(raw[value_col], errors="coerce")
    df = pd.DataFrame({"date": pd.to_datetime(raw[date_col]).dt.date, "value": values})
    return df.dropna(ignore_index=True)
