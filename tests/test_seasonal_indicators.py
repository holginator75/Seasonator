from datetime import date

import numpy as np
import pandas as pd

from seasonator import seasonal_indicators as si
from seasonator.seasonal_years import YearResult

DAYS = pd.bdate_range("2019-01-01", "2021-06-30")


def _daily(values) -> pd.Series:
    return pd.Series(values, index=DAYS, dtype=float)


def test_curve_inversion_lasts_twelve_months():
    long = _daily(np.where(DAYS < pd.Timestamp("2019-06-03"), 2.0, 1.0))
    short = _daily(np.where(DAYS < pd.Timestamp("2019-07-01"), 1.5, 0.5))
    warn = si.curve_warning(long, short, DAYS)
    # invertiert nur vom 03.06. bis 28.06.2019, bekannt am Folgetag, wirkt 12 Monate nach
    assert not warn[pd.Timestamp("2019-06-03")]
    assert warn[pd.Timestamp("2019-06-04")]
    assert warn[pd.Timestamp("2020-06-01")]
    assert not warn[pd.Timestamp("2020-07-15")]


def test_spread_and_level_warnings():
    spread = _daily(np.where(DAYS < pd.Timestamp("2020-03-02"), 2.0, 3.0))
    warn = si.spread_warning(spread, DAYS)
    assert not warn[pd.Timestamp("2020-02-28")] and warn[pd.Timestamp("2020-03-04")]
    vix = _daily(np.where(DAYS == pd.Timestamp("2020-03-16"), 80.0, 15.0))
    assert si.level_warning(vix, 30, DAYS).sum() == 1


def test_sahm_rule_published_with_lag():
    months = pd.date_range("2019-01-01", "2020-12-01", freq="MS")
    rate = pd.Series(np.where(months < pd.Timestamp("2020-04-01"), 3.5, 14.0), index=months)
    warn = si.sahm_warning(rate, DAYS)
    assert not warn[pd.Timestamp("2020-05-06")]
    assert warn[pd.Timestamp("2020-05-07")]


def _inputs() -> si.Inputs:
    close = _daily(np.where(DAYS < pd.Timestamp("2020-02-24"), 100.0 + np.arange(len(DAYS)) / 10,
                            60.0))  # fmt: skip
    return si.Inputs(close=close, vix=_daily(np.where(DAYS >= pd.Timestamp("2020-02-24"), 50, 15)))


def test_build_skips_missing_sources():
    keys = [i.key for i in si.build(_inputs())]
    assert keys == ["trend", "vix"]


def test_year_view_and_overview():
    inputs = _inputs()
    indicators = si.build(inputs)
    result = YearResult(2019, date(2019, 11, 1), 120.0, date(2020, 4, 30), 60.0, -50.0,
                        -50.0, -50.0, 0.0, 130)  # fmt: skip
    view = si.year_view(indicators, inputs.close, (11, 1), (4, 30), 2019, [result])
    assert view.entry == date(2019, 11, 1) and view.exit == date(2020, 4, 30)
    assert view.result is result and not view.running
    assert view.close.index[0] >= pd.Timestamp("2019-08-03")
    vix = next(r for r in view.rows if r.indicator.key == "vix")
    assert not vix.at_entry and vix.first == date(2020, 2, 24) and 0 < vix.share < 1
    row = si.overview(indicators, [result])[0]
    assert row.at_entry == {"trend": False, "vix": False}
    assert row.during == {"trend": True, "vix": True}
    # Laufender Zeitraum: Ausstieg nach dem Datenende
    running = si.year_view(indicators, inputs.close, (5, 1), (10, 31), 2021, [])
    assert running.running and running.result is None


def test_chart_data_rows_bottom_up():
    from seasonator.web.seasonal_indicators import chart_data

    inputs = _inputs()
    view = si.year_view(si.build(inputs), inputs.close, (11, 1), (4, 30), 2019, [])
    data = chart_data(view)
    assert data["labels"] == ["VIX > 30", "Trend Wert"]  # erste Zeile oben
    assert len(data["z"][0]) == len(data["x"]) == len(data["close"])
    assert data["window"] == ["2019-11-01", "2020-04-30"]
