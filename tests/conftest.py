"""Gemeinsame Hilfen: App mit erfundenen Yahoo-/FRED-Kursen (ohne Netz)."""

from datetime import date

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from seasonator.app import create_app
from seasonator.config import Config


@pytest.fixture
def client_factory(tmp_path, monkeypatch):
    def fake_fetch(symbol):
        days = pd.bdate_range("2005-01-03", "2024-06-28")
        return pd.DataFrame({"date": days.date, "close": [100.0 + d.month for d in days]})

    monkeypatch.setattr("seasonator.providers.yahoo.fetch_daily", fake_fetch)
    monkeypatch.setattr(
        "seasonator.providers.fred.fetch_series",
        lambda sid: pd.DataFrame({"date": [date(1999, 1, 4)], "value": [1.1]}),
    )
    return lambda: TestClient(create_app(Config(tmp_path), preload=False))
