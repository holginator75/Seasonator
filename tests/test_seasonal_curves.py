import dataclasses
from datetime import date

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from seasonator import seasonal
from seasonator.app import create_app
from seasonator.config import load_config
from seasonator.web.seasonal_params import curve_symbols


def _linear(start: str, end: str) -> pd.Series:
    """Jedes Jahr gleichmäßig um 10 % steigend (Vorjahresschluss = 100 → Jahresende 110)."""
    days = pd.bdate_range(start, end)
    return pd.Series([100 * 1.1 ** (d.year - 2000 + d.day_of_year / 366) for d in days], index=days)


def test_seasonal_path_over_given_years():
    path, used = seasonal.seasonal_path(_linear("2000-01-03", "2005-12-30"), [2002, 2003, 2004])
    assert used == [2002, 2003, 2004]
    assert path.iloc[-1] == pytest.approx(110.0, abs=0.2)
    # Später beginnende Werte: nur die Jahre mit Kursen ab Vorjahresschluss
    late, used = seasonal.seasonal_path(_linear("2003-06-02", "2005-12-30"), [2002, 2003, 2004])
    assert used == [2004] and not late.empty
    none, used = seasonal.seasonal_path(_linear("2010-01-04", "2011-12-30"), [2002, 2003])
    assert used == [] and none.empty


def test_curve_symbols_skip_empty_double_and_main():
    assert curve_symbols(["EXS1", "", "SXR8", "EXS1", None], "SXR8") == ["EXS1"]
    assert curve_symbols([" PPFB ", "EXS1"], "SXR8") == ["PPFB", "EXS1"]


@pytest.fixture
def client(tmp_path, monkeypatch):
    def fake_fetch(symbol):
        start = "2011-01-03" if symbol == "EXS1.DE" else "2000-01-03"
        s = _linear(start, "2024-06-28")
        return pd.DataFrame({"date": s.index.date, "close": s.to_numpy()})

    monkeypatch.setattr("seasonator.providers.yahoo.fetch_daily", fake_fetch)
    monkeypatch.setattr(
        "seasonator.providers.fred.fetch_series",
        lambda sid: pd.DataFrame({"date": [date(1999, 1, 4)], "value": [1.1]}),
    )
    config = dataclasses.replace(load_config(), data_dir=tmp_path)
    return TestClient(create_app(config))


def test_comparison_curves_on_page(client):
    base = "/saison?symbol=SXR8&von=01.03.&bis=30.04.&jahr_von=2005&historie=echt"
    off = client.get(base).text
    assert 'name="vgl"' in off and 'name="vgl3"' in off and "Vergleich:" not in off
    page = client.get(base + "&vgl=PPFB&vgl2=EXS1&vgl3=SXR8").text
    assert "Vergleich: PPFB, EXS1, gleiche Jahre" in page  # SXR8 = analysierter Wert entfällt
    assert '"curves": [{"name": "PPFB"' in page
    assert "Vergleich EXS1: Ø nur aus" in page  # EXS1 hat erst ab 2011 Kurse
    assert "&amp;vgl=PPFB" in page  # Umschalter der Seite behalten die Auswahl
