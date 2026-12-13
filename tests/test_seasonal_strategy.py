import dataclasses
from datetime import date

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from seasonator import seasonal
from seasonator import seasonal_strategy as strat
from seasonator.app import create_app
from seasonator.config import load_config


def _series(start: str, end: str, price) -> pd.Series:
    days = pd.bdate_range(start, end)
    return pd.Series([float(price(d)) for d in days], index=days)


def test_splice_scales_proxy_to_first_real_price():
    proxy = _series("2000-01-03", "2000-01-14", lambda d: 50.0 + d.day)
    actual = _series("2000-01-10", "2000-01-14", lambda d: 2 * (50.0 + d.day))
    out, real_from = seasonal.splice(actual, proxy)
    assert real_from == date(2000, 1, 10)
    assert out.index[0] == pd.Timestamp("2000-01-03")
    # Renditen der Nachbildung bleiben erhalten, Niveau passt am Übergang
    assert out.iloc[0] == pytest.approx(2 * 53.0)
    assert out[pd.Timestamp("2000-01-10")] == pytest.approx(120.0)


def test_to_currency():
    usd = _series("2020-01-01", "2020-01-10", lambda d: 110.0)
    fx = pd.Series([1.1], index=[pd.Timestamp("2019-12-31")])
    eur = seasonal.to_currency(usd, "USD", "EUR", fx)
    assert eur.iloc[-1] == pytest.approx(100.0)
    with pytest.raises(ValueError):
        seasonal.to_currency(usd, "CHF", "EUR", fx)


def test_rotation_without_costs():
    # A steigt im ersten Halbjahr um 10 %, B im zweiten um 10 %; sonst flach
    def a(d):
        return 100.0 if d.month < 2 else 110.0

    def b(d):
        return 100.0 if d.month < 8 else 110.0

    prices = {
        "A": _series("2019-12-02", "2020-12-31", a),
        "B": _series("2019-12-02", "2020-12-31", b),
    }
    legs = [strat.Leg("A", (1, 1), (6, 30), 1.0), strat.Leg("B", (7, 1), (12, 31), 1.0)]
    res = strat.simulate(prices, legs, 2020, 2020, capital=1000)
    assert res.metrics.end_value == pytest.approx(1210.0)
    assert len(res.trades) == 2 and not res.warnings
    assert res.metrics.max_drawdown == pytest.approx(0.0)
    assert res.legs[0].hit_rate == 100


def test_partial_weight_cash_interest_costs_and_overlap_warning():
    prices = {"A": _series("2019-12-02", "2021-12-31", lambda d: 100.0 + (d.month >= 3) * 10)}
    legs = [strat.Leg("A", (2, 1), (4, 30), 0.5)]
    res = strat.simulate(prices, legs, 2020, 2020, capital=1000, cost_pct=1.0)
    # 500 € investiert, 1 % Kosten je Seite: 500 × 0,99 × 1,1 × 0,99 − 500
    assert res.trades[0].pnl == pytest.approx(500 * 0.99 * 1.1 * 0.99 - 500)
    with_interest = strat.simulate(prices, legs, 2020, 2020, capital=1000, cash_rate_pct=3.0)
    assert with_interest.metrics.end_value > res.metrics.end_value
    over = [strat.Leg("A", (1, 1), (6, 30), 0.8), strat.Leg("A", (6, 1), (8, 31), 0.5)]
    assert strat.overlaps([], over)
    res = strat.simulate(prices, over, 2020, 2020)
    assert any("etwas weniger investiert" in w for w in res.warnings)


def test_wrap_and_running_position_and_first_full_year():
    prices = {"A": _series("2015-03-01", "2020-11-20", lambda d: 100.0 + d.day_of_year / 10)}
    assert strat.first_full_year(prices) == 2016
    res = strat.simulate(prices, [strat.Leg("A", (11, 1), (1, 31), 1.0)], 2016, 2020)
    assert res.trades[-1].running and res.trades[-1].year == 2020
    assert res.trades[0].exit_date.year == 2017


def test_metrics_drawdown_and_recovery():
    nav = pd.Series([100, 120, 90, 100, 130, 125.0], index=pd.bdate_range("2020-01-01", periods=6))
    m = strat.metrics(nav)
    assert m.max_drawdown == pytest.approx(-25.0)
    assert m.drawdown_peak == date(2020, 1, 2) and m.drawdown_recovered == date(2020, 1, 7)


@pytest.fixture
def client(tmp_path, monkeypatch):
    def fake_fetch(symbol):
        days = pd.bdate_range("2000-01-03", "2024-06-28")
        level = 100.0 if symbol.endswith(".DE") or symbol in ("ISLN.L",) else 50.0
        start = "2011-01-03" if symbol.endswith(".DE") else "2000-01-03"
        days = days[days >= start]
        return pd.DataFrame({"date": days.date, "close": [level + d.month for d in days]})

    monkeypatch.setattr("seasonator.providers.yahoo.fetch_daily", fake_fetch)
    monkeypatch.setattr(
        "seasonator.providers.fred.fetch_series",
        lambda sid: pd.DataFrame({"date": [date(1999, 1, 4)], "value": [1.1]}),
    )
    config = dataclasses.replace(load_config(), data_dir=tmp_path)
    return TestClient(create_app(config))


def test_strategy_page_simulate_save_delete(client):
    empty = client.get("/saison/strategie")
    assert empty.status_code == 200 and "Beispiel laden" in empty.text
    query = "w=SXR8&v=01.11.&b=30.04.&a=100&w=PPFB&v=01.05.&b=31.10.&a=50&vergleich=SXR8"
    page = client.get(f"/saison/strategie?{query}")
    assert page.status_code == 200, page.text
    assert "Kennzahlen im Vergleich" in page.text and "NaN" not in page.text
    assert "nachgebildet" in page.text  # SXR8 vor 2010-11 aus SPY
    real = client.get(f"/saison/strategie?{query}&historie=echt&jahr_von=2005")
    assert "Kurse erst ab 03.01.2011" in real.text
    assert "Teilweise angenommene Renditen" in real.text and "Ø angenommen 2005–2010" in real.text
    cash = client.get(f"/saison/strategie?{query}&historie=echt&jahr_von=2005&fehlend=geld")
    assert "erst ab 2011" in cash.text and "Ø angenommen 2005" not in cash.text
    bad = client.get("/saison/strategie?w=SXR8&v=xx&b=30.04.&a=100")
    assert "Position 1" in bad.text
    saved = client.post(
        "/saison/strategie/speichern",
        content=f"name=Sell+in+May&query={query.replace('&', '%26').replace('=', '%3D')}",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        follow_redirects=True,
    )
    assert "Gespeichert als" in saved.text and "Sell in May" in saved.text
    client.post("/saison/strategie/1/loeschen")
    assert "Alle verwalten" not in client.get("/saison/strategie").text


def test_saved_strategies_tracked_on_upcoming(client):
    assert "Noch keine Strategie gespeichert" in client.get("/saison/anstehend").text
    # ganzjährig gestaffelt, damit immer etwas ansteht: Kauf und Verkauf jeden Monat
    legs = "&".join(f"w=SXR8&v=01.{m:02d}.&b=10.{m:02d}.&a=50&s=5&t=10" for m in range(1, 13))
    client.post(
        "/saison/strategie/speichern",
        content=f"name=Basis&query={legs.replace('&', '%26').replace('=', '%3D')}",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    assert "Keine Strategie verfolgt" in client.get("/saison/anstehend").text
    saved = client.get("/saison/gespeichert").text
    assert "Basis" in saved and ">Verfolgen</button>" in saved
    r = client.post("/saison/strategie/1/verfolgen", content="an=ja",
                    headers={"Content-Type": "application/x-www-form-urlencoded"})  # fmt: skip
    assert "Nicht mehr verfolgen" in r.text and "verfolgt" in r.text
    upcoming = client.get("/saison/anstehend").text
    assert "Nächste Käufe und Verkäufe" in upcoming and "50 %" in upcoming
    assert "Ausstiegsregeln" in upcoming and "Stop 5 %, Ziel 10 %" in upcoming
    assert 'aria-current="page">Anstehend' in upcoming
    client.post("/saison/strategie/1/verfolgen", content="an=nein",
                headers={"Content-Type": "application/x-www-form-urlencoded"})  # fmt: skip
    assert "Keine Strategie verfolgt" in client.get("/saison/anstehend").text


def test_seasonal_page_with_proxy(client):
    page = client.get("/saison?symbol=SXR8&von=01.11.&bis=30.11.")
    assert "nachgebildet aus SPDR S&amp;P 500" in page.text
    real = client.get("/saison?symbol=SXR8&von=01.11.&bis=30.11.&historie=echt")
    assert "nachgebildet aus" not in real.text


def test_up_to_three_comparisons():
    days = pd.bdate_range("2019-12-02", "2021-12-31")
    a = pd.Series(100.0, index=days)
    up = pd.Series([100.0 + i * 0.1 for i in range(len(days))], index=days)
    late = pd.Series(50.0, index=days[days >= "2021-01-04"])
    legs = [strat.Leg("A", (1, 1), (6, 30), 1.0)]
    res = strat.simulate(
        {"A": a}, legs, 2020, 2021, capital=1000,
        benchmarks={"UP": up, "FLAT": a, "LATE": late},
    )  # fmt: skip
    assert [c.symbol for c in res.comparisons] == ["UP", "FLAT", "LATE"]
    assert res.comparisons[0].nav.iloc[0] == pytest.approx(1000.0)
    assert res.comparisons[0].metrics.total_pct > 0 and res.comparisons[1].metrics.total_pct == 0
    # Später beginnender Vergleichswert startet beim damaligen Kontostand
    late_cmp = res.comparisons[2]
    assert late_cmp.nav.index[0] == pd.Timestamp("2021-01-04")
    assert late_cmp.nav.iloc[0] == pytest.approx(res.nav[pd.Timestamp("2021-01-04")])
    # Ältere Felder zeigen weiter auf den ersten Vergleichswert
    assert res.benchmark.equals(res.comparisons[0].nav)
    assert res.benchmark_metrics is res.comparisons[0].metrics


def test_strategy_page_with_three_comparisons(client):
    q = "w=SXR8&v=01.11.&b=30.04.&a=100&vergleich=SXR8&vergleich2=EXS1&vergleich3=PPFB"
    page = client.get(f"/saison/strategie?{q}").text
    assert "gestrichelt: SXR8, EXS1, PPFB kaufen und halten" in page
    for sym in ("SXR8", "EXS1", "PPFB"):
        assert f"<th>{sym} halten</th>" in page
    assert "Diff. zu SXR8" in page and "NaN" not in page
    # doppelte und leere Auswahl werden ignoriert, Vergleich 1 darf leer sein
    two = client.get("/saison/strategie?w=SXR8&v=01.11.&b=30.04.&a=100&vergleich=&vergleich2=EXS1"
                     "&vergleich3=EXS1").text  # fmt: skip
    assert "gestrichelt: EXS1 kaufen und halten" in two and "<th>EXS1 halten</th>" in two
    none = client.get("/saison/strategie?w=SXR8&v=01.11.&b=30.04.&a=100&vergleich=").text
    assert "halten</th>" not in none and "gestrichelt" not in none
