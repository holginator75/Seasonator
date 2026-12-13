import dataclasses
from datetime import date

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from seasonator import seasonal
from seasonator.app import create_app
from seasonator.config import load_config


def _bars(start: str, end: str, price) -> pd.DataFrame:
    days = pd.bdate_range(start, end)
    return pd.DataFrame({"date": days.date, "close": [price(d) for d in days]})


def test_parse_day():
    assert seasonal.parse_day("15.10") == (10, 15)
    assert seasonal.parse_day("1.3.") == (3, 1)
    assert seasonal.parse_day("2024-02-29") == (2, 29)
    with pytest.raises(ValueError):
        seasonal.parse_day("31.02.")
    assert seasonal.on_year((2, 29), 2023) == date(2023, 2, 28)


def test_window_returns_and_drawdown():
    # Jedes Jahr: 100 bis Ende Juni, im Juli Einbruch auf 90, dann Anstieg auf 110 bis September
    def price(d):
        if d.month < 7:
            return 100.0
        if d.month == 7:
            return 90.0
        return 110.0

    df = _bars("2018-01-01", "2021-12-31", price)
    a = seasonal.analyze(df, (6, 15), (9, 15), today=date(2022, 1, 10))
    s = a.stats
    assert s.years == 4 and s.winners == 4 and s.hit_rate == 100
    assert s.mean == pytest.approx(10.0)
    assert s.max_drawdown == pytest.approx(-10.0)
    assert s.avg_rise == pytest.approx(10.0)
    short = seasonal.analyze(df, (6, 15), (9, 15), direction=-1, today=date(2022, 1, 10))
    assert short.stats.mean == pytest.approx(-10.0)
    assert short.stats.max_drawdown == pytest.approx(-20.0 / 1.1, rel=1e-3)


def test_wrap_year_end_and_running_year():
    df = _bars("2019-01-01", "2022-11-30", lambda d: 100.0 + d.day_of_year)
    a = seasonal.analyze(df, (11, 1), (1, 31), today=date(2022, 12, 1))
    years = {r.year: r for r in a.results}
    assert a.wraps
    assert years[2019].exit_date.year == 2020
    assert years[2022].running and 2022 not in [r.year for r in a.completed]
    assert a.stats.years == 3
    # Jahresfilter
    b = seasonal.analyze(df, (11, 1), (1, 31), first_year=2020, last_year=2020,
                         today=date(2022, 12, 1))  # fmt: skip
    assert [r.year for r in b.results] == [2020]


def test_first_year_without_full_window_is_skipped():
    df = _bars("2019-08-01", "2021-12-31", lambda d: 100.0)
    a = seasonal.analyze(df, (6, 1), (9, 1), today=date(2022, 1, 5))
    assert [r.year for r in a.results] == [2020, 2021]


def test_seasonal_curve_and_months():
    rng = np.random.default_rng(1)
    df = _bars("2015-01-01", "2020-12-31", lambda d: 0)
    df["close"] = 100 * np.cumprod(1 + rng.normal(0, 0.01, len(df)))
    a = seasonal.analyze(df, (3, 1), (4, 30), today=date(2021, 1, 15))
    assert a.seasonal_years == [2016, 2017, 2018, 2019, 2020]
    assert len(a.seasonal) == 366 and a.seasonal.notna().all()
    rows = seasonal.monthly_summary(a.monthly)
    assert len(rows) == 12 and all(r["years"] >= 5 for r in rows)


@pytest.fixture
def client(tmp_path, monkeypatch):
    df = _bars("2015-01-01", "2024-06-28", lambda d: 100.0 + (d.month == 11) * 5)
    monkeypatch.setattr("seasonator.providers.yahoo.fetch_daily", lambda symbol: df.copy())
    config = dataclasses.replace(load_config(), data_dir=tmp_path)
    return TestClient(create_app(config))


def test_seasonal_page(client):
    page = client.get("/saison?symbol=SXR8&von=01.11.&bis=30.11.")
    assert page.status_code == 200
    assert "Trefferquote" in page.text and "Einzelne Jahre" in page.text
    assert "NaN" not in page.text
    assert client.get("/saison").status_code == 200
    bad = client.get("/saison?von=xx&bis=01.12.")
    assert bad.status_code == 200 and "TT.MM" in bad.text
    free = client.get("/saison?ticker=SAP.DE&von=01.11.&bis=30.11.")
    assert "SAP.DE" in free.text
    every = client.get("/saison/alle?von=01.11.&bis=30.11.")
    assert every.status_code == 200 and "BRK.B" in every.text


def test_data_from_cuts_faulty_history_and_jumps_are_reported():
    df = _bars("2010-01-01", "2012-12-31", lambda d: 100.0 if d.year > 2010 else 130.0)
    a = seasonal.analyze(df, (12, 1), (12, 31), today=date(2013, 1, 10))
    assert a.jumps and a.jumps[0][0] == date(2011, 1, 3)
    b = seasonal.analyze(df, (12, 1), (12, 31), today=date(2013, 1, 10), data_from=date(2011, 1, 1))
    assert not b.jumps and [r.year for r in b.results] == [2011, 2012]
