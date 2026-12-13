import dataclasses
from datetime import date

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from seasonator import seasonal
from seasonator.app import create_app
from seasonator.config import load_config


def _series() -> pd.Series:
    """2023 flach bei 100, 2024 linear von 100 auf 120, 2025 bis heute flach bei 120."""
    days = pd.bdate_range("2023-01-02", "2025-06-30")
    values = []
    for d in days:
        if d.year == 2024:
            values.append(100 + 20 * (d.day_of_year / 366))
        else:
            values.append(100.0 if d.year == 2023 else 120.0)
    return pd.Series(values, index=days)


def test_previous_year_path():
    a = seasonal.analyze(_series(), (3, 1), (4, 30), today=date(2025, 7, 1))
    assert a.previous_year == 2024
    assert len(a.previous) == 366 and a.previous.notna().all()
    assert a.previous.iloc[-1] == pytest.approx(120.0, abs=0.2)  # Jahresende relativ zu 2023
    # Auswahl im Wahlzyklus ändert das Vorjahr nicht
    b = seasonal.analyze(
        _series(), (3, 1), (4, 30), today=date(2025, 7, 1), phases=frozenset({"vorwahl"})
    )
    assert b.previous_year == 2024 and b.previous.equals(a.previous)


def test_no_previous_year_without_history():
    days = pd.bdate_range("2025-01-02", "2025-06-30")
    a = seasonal.analyze(pd.Series(100.0, index=days), (3, 1), (4, 30), today=date(2025, 7, 1))
    assert a.previous_year is None and a.previous.empty


@pytest.fixture
def client(tmp_path, monkeypatch):
    s = _series()
    df = pd.DataFrame({"date": s.index.date, "close": s.to_numpy()})
    monkeypatch.setattr("seasonator.providers.yahoo.fetch_daily", lambda symbol: df.copy())
    config = dataclasses.replace(load_config(), data_dir=tmp_path)
    return TestClient(create_app(config))


def test_toggle_on_page(client):
    year = date.today().year - 1
    url = "/saison?symbol=SXR8&von=01.03.&bis=30.04."
    off = client.get(url).text
    if f"Vorjahr {year} einblenden" not in off:
        pytest.skip("Testdaten reichen nicht bis ins Vorjahr des heutigen Datums")
    assert 'id="show-previous" >' in off and 'id="vorjahr-field" value=""' in off
    on = client.get(url + "&vorjahr=1").text
    assert 'id="show-previous" checked' in on and 'id="vorjahr-field" value="1"' in on
    assert "&amp;vorjahr=1" in on  # Umschalter des Vergleichs behalten die Einstellung


def test_previous_year_cut_at_last_price():
    days = pd.bdate_range("2023-01-02", "2024-06-28")
    a = seasonal.analyze(pd.Series(100.0, index=days), (3, 1), (4, 30), today=date(2025, 1, 15))
    assert a.previous_year == 2024 and a.previous.index[-1] == pd.Timestamp(2000, 6, 28)
