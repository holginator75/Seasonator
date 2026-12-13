import dataclasses
from datetime import date

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from seasonator import seasonal
from seasonator import seasonal_strategy as strat
from seasonator.app import create_app
from seasonator.config import load_config
from seasonator.seasonal_compare import exit_comparison
from seasonator.seasonal_exits import stop_exit


def _frame(rows: list[tuple[float, float, float, float]], start="2020-01-01") -> pd.DataFrame:
    days = pd.bdate_range(start, periods=len(rows))
    return pd.DataFrame(rows, columns=["open", "high", "low", "close"], index=days)


def test_stop_exit_long_short_and_gap():
    bars = np.array([[100, 100, 100, 100], [99, 101, 96, 97], [97, 98, 89, 90], [90, 95, 88, 94]])
    assert stop_exit(bars, 1, None) == (3, 94.0, False)
    assert stop_exit(bars, 1, 5) == (2, 95.0, True)  # Tief 89 unter 95
    gap = bars.copy()
    gap[2, 0] = 93.0  # Eröffnung schon unter dem Stop
    assert stop_exit(gap, 1, 5) == (2, 93.0, True)
    assert stop_exit(bars, 1, 15) == (3, 94.0, False)
    up = np.array([[100, 100, 100, 100], [101, 104, 100, 103], [106, 107, 105, 106]])
    assert stop_exit(up, -1, 5) == (2, 106.0, True)  # Short: Eröffnung über 105


def test_price_frame_adjusts_open_high_low():
    df = pd.DataFrame(
        {
            "date": [date(2020, 1, 2), date(2020, 1, 3)],
            "open": [10.0, 11.0],
            "high": [12.0, 12.5],
            "low": [9.0, 10.5],
            "close": [11.0, 12.0],
            "adj_close": [5.5, 6.0],
        }
    )
    f = seasonal.price_frame(df)
    assert f.iloc[0].tolist() == pytest.approx([5.0, 6.0, 4.5, 5.5])


def _yearly_bars(dip_low: float) -> pd.DataFrame:
    """Jedes Jahr: Einstieg 100 im März, Anfang April Tief `dip_low`, danach 110."""
    days = pd.bdate_range("2016-01-01", "2019-12-31")
    rows = []
    for d in days:
        if d.month == 4 and d.day <= 7:
            rows.append((100.0, 100.0, dip_low, 99.0))
        elif d.month < 4:
            rows.append((100.0, 100.0, 100.0, 100.0))
        else:
            rows.append((110.0, 110.0, 110.0, 110.0))
    return pd.DataFrame(rows, columns=["open", "high", "low", "close"], index=days)


def test_seasonal_stop_and_comparison():
    bars = _yearly_bars(92.0)
    plain = seasonal.analyze(bars, (3, 1), (5, 31), today=date(2020, 1, 10))
    assert plain.stats.mean == pytest.approx(10.0) and plain.stats.stopped == 0
    stopped = seasonal.analyze(bars, (3, 1), (5, 31), today=date(2020, 1, 10), stop_pct=5)
    assert stopped.stats.stopped == 4 and stopped.stats.mean == pytest.approx(-5.0)
    assert all(r.stopped for r in stopped.results)
    rows = {r.level: r for r in exit_comparison(bars, (3, 1), (5, 31), field="stop_pct")}
    assert len(rows) == 21 and rows[None].stats.mean == pytest.approx(10.0)
    assert rows[5].stats.stopped == 4 and rows[8].triggered == 4 and rows[9].triggered == 0
    assert rows[5].worse == 4 and rows[5].delta_mean == pytest.approx(-15.0)


def test_strategy_stop_keeps_cash_until_planned_exit():
    bars = _yearly_bars(92.0)
    flat = pd.Series(100.0, index=bars.index)
    legs = [
        strat.Leg("A", (3, 1), (5, 31), 1.0, stop=5),
        strat.Leg("B", (6, 1), (6, 30), 1.0),
    ]
    res = strat.simulate(
        {"A": bars["close"], "B": flat}, legs, 2017, 2018, capital=1000, bars={"A": bars}
    )
    a = [t for t in res.trades if t.leg == 0]
    assert all(t.stopped for t in a) and a[0].exit_date.month == 4
    assert a[0].pnl == pytest.approx(-50.0)
    b = next(t for t in res.trades if t.leg == 1)
    assert b.amount == pytest.approx(950.0)  # Geld nach dem Stopp bis Juni im Konto
    assert res.legs[0].stopped == 2
    # Ohne Stop: +10 % je Jahr
    no_stop = strat.simulate(
        {"A": bars["close"], "B": flat},
        [dataclasses.replace(legs[0], stop=None), legs[1]],
        2017,
        2018,
        capital=1000,
        bars={"A": bars},
    )
    assert no_stop.metrics.end_value == pytest.approx(1210.0)


def test_assumed_mean_uses_stop():
    bars = _yearly_bars(92.0)
    late = bars[bars.index >= "2018-01-01"]
    legs = [strat.Leg("A", (3, 1), (5, 31), 1.0, stop=5)]
    res = strat.simulate({"A": late["close"]}, legs, 2016, 2019, capital=1000, bars={"A": late})
    assert res.legs[0].assumed_mean == pytest.approx(-5.0)
    assert [t.year for t in res.trades if t.synthetic] == [2016, 2017]


@pytest.fixture
def client(tmp_path, monkeypatch):
    def fake_fetch(symbol):
        days = pd.bdate_range("2005-01-03", "2024-06-28")
        close = [100.0 + d.month for d in days]
        return pd.DataFrame(
            {
                "date": days.date,
                "open": close,
                "high": [c + 1 for c in close],
                "low": [c - 8 for c in close],
                "close": close,
                "adj_close": close,
            }
        )

    monkeypatch.setattr("seasonator.providers.yahoo.fetch_daily", fake_fetch)
    monkeypatch.setattr(
        "seasonator.providers.fred.fetch_series",
        lambda sid: pd.DataFrame({"date": [date(1999, 1, 4)], "value": [1.1]}),
    )
    config = dataclasses.replace(load_config(), data_dir=tmp_path)
    return TestClient(create_app(config))


def test_pages_with_stop(client):
    page = client.get("/saison?symbol=SXR8&von=01.03.&bis=31.05.&stop=5")
    assert page.status_code == 200
    assert "Ausstiege im Vergleich" in page.text and "Stop Loss 5,0 %" in page.text
    assert "stop-badge" in page.text and "NaN" not in page.text
    combined = client.get(
        "/saison?symbol=SXR8&von=01.03.&bis=31.05.&stop=5&tp=4&trailing=6&breakeven=3&vergleich=tp"
    )
    assert combined.status_code == 200 and "NaN" not in combined.text
    assert "Take-Profit 4,0 %" in combined.text and "fest: Stop Loss 5,0 %" in combined.text
    assert 'data-exit-field="tp"' in combined.text and "vergleich=trailing" in combined.text
    assert "Take-Profit zwischen" in client.get("/saison?symbol=SXR8&tp=80").text
    timed = client.get("/saison?symbol=SXR8&von=01.03.&bis=31.05.&zeit=10&vergleich=zeit")
    assert timed.status_code == 200 and "NaN" not in timed.text
    assert "Zeit-Stop 10 Tage" in timed.text and 'data-exit-field="zeit"' in timed.text
    assert "Ausstiegstag verschieben" in timed.text and 'data-exit-day="31.05."' in timed.text
    assert "Zeit-Stop zwischen" in client.get("/saison?symbol=SXR8&zeit=999").text
    bad = client.get("/saison?symbol=SXR8&von=01.03.&bis=31.05.&stop=99")
    assert "Stop Loss zwischen" in bad.text
    q = "k=p&n=&p=&w=SXR8&v=01.03.&b=31.05.&a=100&s=5&vergleich="
    strategy = client.get(f"/saison/strategie?{q}")
    assert strategy.status_code == 200 and "SL 5 %" in strategy.text
    assert "stop-badge" in strategy.text


def test_strategy_positions_link_to_seasonal_page(client):
    q = "k=p&n=&p=&w=SXR8&v=01.03.&b=31.05.&a=100&s=7,5&vergleich=&jahr_von=2010&jahr_bis=2020"
    page = client.get(f"/saison/strategie?{q}")
    link = (
        "saison?symbol=SXR8&amp;von=01.03.&amp;bis=31.05.&amp;jahr_von=2010&amp;jahr_bis=2020"
        "&amp;richtung=long&amp;historie=nachbildung&amp;stop=7.5"
    )
    assert f'href="{link}&amp;zurueck=' in page.text
    target = client.get(link.replace("&amp;", "&"))
    assert target.status_code == 200 and "Stop Loss 7,5 %" in target.text


def test_round_trip_takes_stop_back_into_strategy(client):
    import html
    import re
    from urllib.parse import parse_qs, urlsplit

    nodes = (
        "k=g&n=S1&p=&w=&v=&b=&a=50&s="
        "&k=p&n=&p=S1&w=SXR8&v=01.03.&b=31.05.&a=100&s="
        "&k=p&n=&p=S1&w=EXS1&v=01.10.&b=30.11.&a=100&s=4"
    )
    page = client.get(f"/saison/strategie?{nodes}&vergleich=&gespeichert=Meine")
    links = re.findall(r'<a class="plan-box plan-p" href="([^"]+)"', page.text)
    second = html.unescape(next(x for x in links if "symbol=EXS1" in x))
    assert "pos=1" in second and "vorlage=Meine" in second
    seasonal_page = client.get("/" + second.replace("stop=4", "stop=12"))
    assert (
        "Aus der Saison-Strategie" in seasonal_page.text
        and "In Strategie übernehmen" in seasonal_page.text
    )
    take = re.search(r'href="(saison/uebernehmen\?[^"]+)"', seasonal_page.text).group(1)
    back = client.get("/" + html.unescape(take), follow_redirects=False)
    assert back.status_code == 303
    location = back.headers["location"]
    q = parse_qs(urlsplit(location).query, keep_blank_values=True)
    assert q["s"] == ["", "", "12"] and q["w"] == ["", "SXR8", "EXS1"]
    assert q["uebernommen"] == ["EXS1 01.10.–30.11., Stop 12 %"] and q["vorlage"] == ["Meine"]
    result = client.get(location)
    assert "Aus der Saisonalität übernommen" in result.text
    assert 'value="Meine"' in result.text and "SL 12 %" in result.text


def test_apply_position_legacy_link_and_unknown_position():
    from seasonator.web.strategy_plan import apply_position

    q = "w=SXR8&v=01.11.&b=30.04.&a=100&w=PPFB&v=01.05.&b=31.10.&a=100&vergleich=SXR8"
    out = apply_position(q, 1, {"s": "6"})
    assert "k=p" in out and out.count("&s=") == 2 and "s=6" in out and "vergleich=SXR8" in out
    with pytest.raises(ValueError):
        apply_position(q, 5, {"s": "6"})


def test_max_adverse_below_entry_not_drawdown_from_peak():
    # Wie XPPT 2025: +50 %, dann Rückfall, nie unter den Einstieg (Tief 97,5 am Tag 2)
    rows = [(100, 100, 100, 100), (100, 101, 97.5, 99), (120, 151, 119, 150),
            (140, 141, 104, 105), (108, 111, 106, 110)]  # fmt: skip
    r = seasonal.year_result(_frame(rows), 2020, (1, 1), (1, 7), 1)
    assert r.return_pct == pytest.approx(10.0)
    assert r.max_drawdown_pct == pytest.approx((105 / 150 - 1) * 100)  # vom Hoch
    assert r.max_adverse_pct == pytest.approx(-2.5)  # unter dem Einstieg
    # nie unter dem Einstieg → 0
    up = [(100, 100, 100, 100), (101, 103, 100.5, 102), (102, 105, 101, 104)]
    assert seasonal.year_result(_frame(up), 2020, (1, 1), (1, 3), 1).max_adverse_pct == 0.0
    # Stopp: der Verkaufskurs zählt, nicht ein tieferes Tagestief danach am selben Tag
    stop = [(100, 100, 100, 100), (99, 99, 80, 85), (85, 86, 70, 75)]
    s = seasonal.year_result(_frame(stop), 2020, (1, 1), (1, 3), 1, stop_pct=5)
    assert s.stopped and s.max_adverse_pct == pytest.approx(-5.0)
    # Short: Tageshoch über dem Einstieg
    short = [(100, 100, 100, 100), (101, 104, 99, 102), (98, 99, 90, 92)]
    sh = seasonal.year_result(_frame(short), 2020, (1, 1), (1, 3), -1)
    assert sh.max_adverse_pct == pytest.approx(-4.0) and sh.return_pct == pytest.approx(8.0)
    stats = seasonal.summarize([r, s])
    assert stats.max_adverse == pytest.approx(-5.0) and stats.avg_adverse == pytest.approx(-3.75)


def test_strategy_with_all_exit_rules_and_take_over(client):
    from urllib.parse import parse_qs, urlsplit

    from starlette.datastructures import QueryParams

    from seasonator.web import strategy_plan as plan

    q = "k=p&n=&p=&w=SXR8&v=01.03.&b=31.05.&a=100&s=5&t=10&r=6&e=3&z=8&vergleich="
    _rows, _groups, legs, errors = plan.parse_plan(QueryParams(q))
    assert not errors
    assert legs[0].rule == strat.Leg("SXR8", (3, 1), (5, 31), 1.0, "", 5, 10, 6, 3, 8).rule
    text = "Stop 5 %, Ziel 10 %, Trailing 6 %, Break-even 3 %, Zeit-Stop 8 Tage"
    assert plan.exit_text(legs[0]) == text
    assert plan.exit_tags(legs[0]) == ["SL 5 %", "TP 10 %", "TS 6 %", "BE 3 %", "ZS 8 T"]
    assert plan.exit_params(legs[0]) == {
        "stop": "5", "tp": "10", "trailing": "6", "breakeven": "3", "zeit": "8"
    }  # fmt: skip
    # Ältere Links ohne die neuen Felder bleiben gültig
    old = plan.parse_plan(QueryParams("k=p&n=&p=&w=SXR8&v=01.03.&b=31.05.&a=100&s=5"))
    assert not old[3] and old[2][0].rule.take_profit_pct is None and old[2][0].stop == 5
    bad = plan.parse_plan(QueryParams("k=p&n=&p=&w=SXR8&v=01.03.&b=31.05.&a=100&s=&z=abc"))
    assert any("Zeit-Stop zwischen" in e for e in bad[3])

    page = client.get(f"/saison/strategie?{q}")
    assert page.status_code == 200 and "NaN" not in page.text
    assert "TP 10 %" in page.text and "ZS 8 T" in page.text and 'name="z" value="8"' in page.text
    assert "Stop 5 %, Ziel 10 %, Trailing 6 %" in page.text
    assert "tp=10" in page.text and "zeit=8" in page.text  # Link zur Saisonalität

    plain = "k=p&n=&p=&w=SXR8&v=01.03.&b=31.05.&a=100&s=&vergleich="
    take = client.get(
        "/saison/uebernehmen",
        params={"zurueck": plain, "pos": 0, "symbol": "SXR8", "von": "01.03.", "bis": "31.05.",
                "stop": "5", "tp": "10", "zeit": "8"},
        follow_redirects=False,
    )  # fmt: skip
    assert take.status_code == 303
    got = parse_qs(urlsplit(take.headers["location"]).query, keep_blank_values=True)
    assert (got["s"], got["t"], got["r"], got["e"], got["z"]) == (["5"], ["10"], [""], [""], ["8"])
    assert got["uebernommen"] == ["SXR8 01.03.–31.05., Stop 5 %, Ziel 10 %, Zeit-Stop 8 Tage"]
    back = client.get("/saison?symbol=SXR8&von=01.03.&bis=31.05.&tp=10&zurueck=x&pos=0")
    assert "Take-Profit 10 %" in back.text and "tp=10" in back.text


def test_page_with_trend_season_target_and_partial_sale(client):
    url = "/saison?symbol=SXR8&von=01.03.&bis=31.05."
    page = client.get(url + "&trend=10&saisonziel=100&teil=5&vergleich=saisonziel")
    assert page.status_code == 200 and "NaN" not in page.text
    assert "Saisonziel 100,0 %" in page.text and "Trendbruch 10 Tage" in page.text
    assert "Teilverkauf 5,0 %" in page.text and 'data-exit-field="saisonziel"' in page.text
    for key in ("trend", "teil"):
        other = client.get(url + f"&vergleich={key}")
        assert other.status_code == 200 and f'data-exit-field="{key}"' in other.text
    assert "Saisonziel zwischen 0,5 und 300 %" in client.get(url + "&saisonziel=400").text
    assert "Trendbruch zwischen" in client.get(url + "&trend=0").text
