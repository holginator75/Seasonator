from datetime import date

import numpy as np
import pandas as pd
import pytest

from seasonator import seasonal_guard as guard
from seasonator import seasonal_strategy as strat
from seasonator.seasonal_exits import GUARD, PLAN
from seasonator.seasonal_upcoming import BUY_AGAIN, SELL, SKIP, Plan, guard_actions


def _series(start: str, end: str, price) -> pd.Series:
    days = pd.bdate_range(start, end)
    return pd.Series([float(price(d)) for d in days], index=days)


def test_trend_warning_band_and_hysteresis():
    prices = pd.Series([100.0] * 10 + [97.0, 99.0, 101.0, 103.0])
    warn = guard.trend_warning(prices, days=5, band=0.02)
    # 97 liegt mehr als 2 % unter dem Schnitt → Warnung; 99 und 101 im Band → bleibt;
    # 103 über Schnitt + 2 % → Entwarnung
    assert list(warn.iloc[9:]) == [False, True, True, True, False]


def test_monthly_trend_ignores_running_month():
    days = pd.bdate_range("2020-01-01", "2020-12-15")
    close = pd.Series(np.where(days.month < 12, 100.0 + days.month, 50.0), index=days)
    warn = guard.monthly_trend_warning(close, months=3)
    # Der Absturz im laufenden Dezember zählt erst nach Monatsschluss
    assert not warn.iloc[-1]
    warn_done = guard.monthly_trend_warning(
        pd.concat([close, pd.Series(50.0, index=pd.bdate_range("2020-12-16", "2021-01-05"))]),
        months=3,
    )
    assert not warn_done[pd.Timestamp("2020-12-30")]
    assert warn_done[pd.Timestamp("2020-12-31")]  # Monatsschluss bekannt, Handel am Folgetag


def test_unemployment_known_after_release_lag():
    months = pd.date_range("2019-01-01", "2020-06-01", freq="MS")
    rate = pd.Series(np.where(months < pd.Timestamp("2020-04-01"), 4.0, 10.0), index=months)
    days = pd.bdate_range("2020-04-01", "2020-06-30")
    warn = guard.unemployment_warning(rate, days)
    assert not warn[pd.Timestamp("2020-05-06")]  # April-Wert noch nicht veröffentlicht
    assert warn[pd.Timestamp("2020-05-07")]


def test_market_warning_needs_both():
    days = pd.bdate_range("2019-01-01", "2020-12-31")
    falling = pd.Series(np.linspace(200, 100, len(days)), index=days)
    months = pd.date_range("2018-01-01", "2020-12-01", freq="MS")
    calm = pd.Series(4.0, index=months)
    assert not guard.market_warning(falling, calm).any()
    rising_rate = pd.Series(np.linspace(3, 8, len(months)), index=months)
    assert guard.market_warning(falling, rising_rate).iloc[-1]


def test_held_segments_sell_after_warning_and_buy_back():
    warn = np.array([False, False, True, True, False, False, False, False])
    # Warnung am Schluss von Tag 2 → Verkauf Tag 3; frei am Schluss Tag 4 → Kauf Tag 5
    assert guard.held_segments(warn, 1, 7) == [(1, 3), (5, 7)]
    # Warnung am Vortag des Einstiegs → Kauf erst, wenn frei
    assert guard.held_segments(warn, 3, 7) == [(5, 7)]
    assert guard.held_segments(np.ones(8, dtype=bool), 1, 7) == []
    assert guard.plan_segments(warn, 1, 7, 7) == [(1, 3, GUARD), (5, 7, PLAN)]
    assert guard.plan_segments(warn, 1, -1, 7) == [(1, 3, GUARD), (5, -1, PLAN)]
    assert guard.plan_segments(None, 1, 7, 7) == [(1, 7, PLAN)]


def test_status_since():
    idx = pd.bdate_range("2020-01-01", periods=5)
    s = guard.status(guard.TREND, pd.Series([False, True, False, True, True], index=idx))
    assert s.warning and s.since == idx[3].date() and s.as_of == idx[4].date()
    assert "Warnung seit" in s.text
    assert guard.status(guard.TREND, None).text == "keine Daten"


def test_parse_mode():
    assert guard.parse_mode("") is None
    assert guard.parse_mode("trend") == guard.TREND
    with pytest.raises(ValueError):
        guard.parse_mode("irgendwas")


def _crash_prices() -> dict[str, pd.Series]:
    # 2019 steigt, im März 2020 Absturz um 40 %, ab Juni Erholung
    def price(d):
        if d.year < 2020:
            return 100.0 + d.day_of_year / 10
        if d.month < 3:
            return 136.0
        if d.month < 6:
            return 80.0
        return 140.0

    return {"A": _series("2019-01-01", "2020-12-31", price)}


def test_simulation_trend_guard_avoids_crash_and_buys_back():
    prices = _crash_prices()
    plain = strat.Leg("A", (2, 1), (12, 31), 1.0)
    guarded = strat.Leg("A", (2, 1), (12, 31), 1.0, guard=guard.TREND)
    without = strat.simulate(prices, [plain], 2020, 2020, capital=1000)
    with_guard = strat.simulate(prices, [guarded], 2020, 2020, capital=1000)
    reasons = [t.exit_reason for t in with_guard.trades]
    assert reasons[0] == GUARD and reasons[-1] == PLAN and len(reasons) == 2
    # verkauft am Tag nach dem Absturz (zu 80), zurück nach der Erholung über den Schnitt
    assert with_guard.trades[0].exit_price == pytest.approx(80.0)
    assert with_guard.trades[1].entry_price == pytest.approx(140.0)
    assert with_guard.legs[0].guard_exits == 1 and with_guard.legs[0].trades == 1
    # Ein Jahr mit zwei Käufen: Rendite verkettet
    assert with_guard.legs[0].mean == pytest.approx((80 / 136 * 140 / 140 - 1) * 100)
    assert without.metrics.end_value == pytest.approx(1000 * 140 / 136)


def test_simulation_skips_year_under_warning_and_needs_market_data():
    prices = {"A": _series("2019-01-01", "2020-12-31", lambda d: 200.0 - d.day_of_year / 5
                           - (d.year - 2019) * 80)}  # fmt: skip
    leg = strat.Leg("A", (3, 1), (4, 30), 1.0, guard=guard.TREND)
    res = strat.simulate(prices, [leg], 2020, 2020, capital=1000)
    assert not res.trades and res.legs[0].guard_skipped == [2020]
    assert res.legs[0].mean == 0
    with pytest.raises(ValueError, match="Konjunktur"):
        strat.simulate(prices, [strat.Leg("A", (3, 1), (4, 30), 1.0, guard=guard.MARKET)],
                       2020, 2020)  # fmt: skip


def test_plan_link_field_h():
    from starlette.datastructures import QueryParams

    from seasonator.web.strategy_plan import exit_tags, exit_text, parse_plan

    q = QueryParams("k=p&w=SXR8&v=01.11.&b=30.04.&a=100&h=markt&k=p&w=PPFB&v=01.05.&b=31.10.&a=100")
    _, _, legs, errors = parse_plan(q)
    assert not errors
    assert legs[0].guard == guard.MARKET and legs[1].guard is None
    assert exit_tags(legs[0]) == ["SC Konj."] and exit_text(legs[0]) == "Schutz Konjunktur"
    _, _, _, errors = parse_plan(QueryParams("k=p&w=SXR8&v=01.11.&b=30.04.&a=100&h=xyz"))
    assert errors and "Schutz" in errors[0]


# --- Handlungen laut Crash-Schutz (Heute, Benachrichtigung) ---------------------------------

WINTER = strat.Leg("SXR8", (11, 1), (4, 30), 1.0, guard=guard.MARKET)
GOLD = strat.Leg("XGDU", (12, 1), (1, 31), 0.5, guard=guard.TREND)
PLAIN = strat.Leg("SXRV", (11, 1), (4, 30), 0.2)
PLAN_G = Plan("Basis", [], [WINTER, GOLD, PLAIN])


def _status(mode, warning, since):
    return guard.Status(mode, warning, since, date(2026, 11, 26))


def test_guard_actions_sell_skip_and_buy_again():
    today = date(2026, 11, 27)  # Freitag; SXR8 läuft seit 02.11., XGDU-Kauf am 01.12.
    statuses = {
        ("SXR8", guard.MARKET): _status(guard.MARKET, True, date(2026, 11, 20)),
        ("XGDU", guard.TREND): _status(guard.TREND, True, date(2026, 9, 1)),
    }
    acts = guard_actions([PLAN_G], today, statuses)
    assert [(a.action, a.symbol) for a in acts] == [(SELL, "SXR8"), (SKIP, "XGDU")]
    assert "verkaufen" in acts[0].text and "01.12." in acts[1].text
    # Entwarnung nach dem Kauftag → wieder kaufen; Entwarnung schon vor dem Kauf → nichts
    statuses[("SXR8", guard.MARKET)] = _status(guard.MARKET, False, date(2026, 11, 25))
    statuses[("XGDU", guard.TREND)] = _status(guard.TREND, False, date(2026, 10, 1))
    acts = guard_actions([PLAN_G], today, statuses)
    assert [(a.action, a.symbol) for a in acts] == [(BUY_AGAIN, "SXR8")]
    statuses[("SXR8", guard.MARKET)] = _status(guard.MARKET, False, date(2026, 10, 1))
    assert guard_actions([PLAN_G], today, statuses) == []


def test_guard_warning_before_buy_day_means_skip_not_sell():
    statuses = {("SXR8", guard.MARKET): _status(guard.MARKET, True, date(2026, 10, 15))}
    acts = guard_actions([PLAN_G], date(2026, 11, 2), statuses)
    assert [(a.action, a.day) for a in acts] == [(SKIP, date(2026, 11, 2))]
