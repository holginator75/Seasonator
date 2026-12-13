import dataclasses
from datetime import date
from urllib.parse import urlencode

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from seasonator import seasonal_strategy as strat
from seasonator.app import create_app
from seasonator.config import load_config

G, L = strat.Group, strat.Leg


def _series(price, start="2019-12-02", end="2020-12-31") -> pd.Series:
    days = pd.bdate_range(start, end)
    return pd.Series([float(price(d)) for d in days], index=days)


def flat(_d):
    return 100.0


def test_permanent_strands_keep_their_own_money():
    # Strang 1 hält A (+10 % ab Februar), Strang 2 erst B (−10 % ab Februar), dann C (flach)
    prices = {
        "A": _series(lambda d: 100.0 if d.month < 2 else 110.0),
        "B": _series(lambda d: 100.0 if d.month < 2 else 90.0),
        "C": _series(flat),
    }
    groups = [G("S1", 0.5), G("S2", 0.5)]
    legs = [
        L("A", (1, 1), (12, 31), 1.0, "S1"),
        L("B", (1, 1), (6, 30), 1.0, "S2"),
        L("C", (7, 1), (12, 31), 1.0, "S2"),
    ]
    res = strat.simulate(prices, legs, 2020, 2020, capital=1000, groups=groups)
    c = next(t for t in res.trades if legs[t.leg].symbol == "C")
    assert c.amount == pytest.approx(450.0)  # ganzer Erlös von B, unabhängig von Strang 1
    assert not res.warnings
    assert res.metrics.end_value == pytest.approx(1000.0)
    assert res.groups["S1"].end_share == pytest.approx(55.0)
    # Ohne Stränge bekäme C 100 % des Kontos und es fehlte Geld (A läuft weiter)
    flat_legs = [L("A", (1, 1), (12, 31), 0.5), L("B", (1, 1), (6, 30), 0.5),
                 L("C", (7, 1), (12, 31), 0.5)]  # fmt: skip
    assert strat.simulate(prices, flat_legs, 2020, 2020, capital=1000).warnings


def test_windowed_substrands_flow_back_into_parent():
    prices = {
        "A": _series(lambda d: 100.0 if d.month < 3 else 120.0),
        "B": _series(flat),
        "GOLD": _series(lambda d: 100.0 if d.month < 9 else 105.0),
    }
    groups = [
        G("S", 2 / 3),
        G("a", 0.5, "S", (1, 1), (7, 31)),
        G("b", 0.5, "S", (1, 1), (7, 31)),
    ]
    legs = [
        L("A", (1, 1), (6, 15), 1.0, "a"),
        L("B", (1, 1), (7, 31), 1.0, "b"),
        L("GOLD", (8, 1), (9, 30), 1.0, "S"),
    ]
    res = strat.simulate(prices, legs, 2020, 2020, capital=900, groups=groups)
    gold = next(t for t in res.trades if legs[t.leg].symbol == "GOLD")
    # a: 300 → 360, b: 300 → 300, zurück in S: 660 → ganz in Gold
    assert gold.amount == pytest.approx(660.0)
    runs = {r.group: r for r in res.group_runs}
    assert runs["a"].return_pct == pytest.approx(20.0)
    assert runs["b"].return_pct == pytest.approx(0.0)
    assert res.groups["a"].mean == pytest.approx(20.0)
    # Rest des Kontos (1/3) bleibt Geld
    assert res.metrics.end_value == pytest.approx(300 + 660 * 1.05)


def test_substrand_without_window_inherits_parent_window():
    prices = {"A": _series(lambda d: 100.0 + d.month), "B": _series(flat)}
    groups = [G("S", 1.0), G("P", 1.0, "S", (1, 1), (7, 31)), G("x", 0.5, "P")]
    legs = [L("A", (1, 1), (6, 15), 1.0, "x"), L("B", (8, 1), (11, 30), 1.0, "S")]
    assert not strat.validate(groups, legs)
    eff = {g.name: g for g in strat.effective(groups)}
    assert eff["x"].start == (1, 1) and eff["x"].end == (7, 31)
    res = strat.simulate(prices, legs, 2020, 2020, capital=1000, groups=groups)
    assert {r.group for r in res.group_runs} == {"P", "x"}
    b = next(t for t in res.trades if legs[t.leg].symbol == "B")
    assert b.amount == pytest.approx(res.nav[pd.Timestamp("2020-07-31")])


def test_validation_and_overlaps():
    assert strat.validate([G("S", 1.0, "fehlt")], [])
    assert strat.validate([G("S", 1.0), G("S", 0.5)], [])
    assert strat.validate([G("A", 1.0, "B"), G("B", 1.0, "A")], [])
    outside = [L("X", (6, 1), (8, 31), 1.0, "w")]
    errors = strat.validate([G("w", 1.0, start=(1, 1), end=(7, 31))], outside)
    assert errors and "außerhalb" in errors[0]
    over = strat.overlaps([G("a", 0.7), G("b", 0.5)], [])
    assert over and "über 100 %" in over[0]
    with pytest.raises(ValueError):
        strat.simulate({"X": _series(flat)}, outside, 2020, 2020,
                       groups=[G("w", 1.0, start=(1, 1), end=(7, 31))])  # fmt: skip


@pytest.fixture
def client(tmp_path, monkeypatch):
    def fake_fetch(symbol):
        days = pd.bdate_range("2005-01-03", "2024-06-28")
        return pd.DataFrame({"date": days.date, "close": [100.0 + d.month for d in days]})

    monkeypatch.setattr("seasonator.providers.yahoo.fetch_daily", fake_fetch)
    monkeypatch.setattr(
        "seasonator.providers.fred.fetch_series",
        lambda sid: pd.DataFrame({"date": [date(1999, 1, 4)], "value": [1.1]}),
    )
    config = dataclasses.replace(load_config(), data_dir=tmp_path)
    return TestClient(create_app(config))


def _query(nodes: list[dict], **extra) -> str:
    keys = ("k", "n", "p", "w", "v", "b", "a")
    pairs = [(k, n.get(k, "")) for n in nodes for k in keys]
    return urlencode(pairs + list(extra.items()))


def test_strategy_page_with_strands(client):
    nodes = [
        {"k": "g", "n": "Strang 1", "a": "66,67"},
        {"k": "g", "n": "1a", "p": "Strang 1", "a": "50", "v": "01.01.", "b": "31.07."},
        {"k": "p", "p": "1a", "w": "C005", "v": "01.01.", "b": "15.06.", "a": "100"},
        {"k": "p", "p": "1a", "w": "PPFD", "v": "15.07.", "b": "31.07.", "a": "100"},
        {"k": "g", "n": "1b", "p": "Strang 1", "a": "50", "v": "01.01.", "b": "31.07."},
        {"k": "p", "p": "1b", "w": "PPFB", "v": "01.01.", "b": "28.02.", "a": "100"},
        {"k": "p", "p": "Strang 1", "w": "PPFB", "v": "01.08.", "b": "30.09.", "a": "100"},
        {"k": "g", "n": "Strang 2", "a": "33,33"},
        {"k": "p", "p": "Strang 2", "w": "XPPT", "v": "01.12.", "b": "28.02.", "a": "50"},
        {"k": "p", "p": "Strang 2", "w": "BRK.B", "v": "15.07.", "b": "15.11.", "a": "100"},
    ]
    page = client.get(f"/saison/strategie?{_query(nodes, vergleich='SXR8')}")
    assert page.status_code == 200, page.text
    text = page.text
    assert "Jahresplan" in text and "plan-box plan-g" in text and "Stränge" in text
    assert "Strang 1 › 1a › C005" in text
    assert "NaN" not in text
    # Editor zeigt die Verschachtelung wieder an
    assert text.count('class="node strand"') >= 4  # 4 Stränge + Vorlage
    bad = [{"k": "p", "p": "gibtsnicht", "w": "SXR8", "v": "01.01.", "b": "31.01.", "a": "100"}]
    assert "fehlt" in client.get(f"/saison/strategie?{_query(bad)}").text


def test_missing_years_stay_cash_and_are_left_out_of_averages():
    # B hat erst ab 2018 Kurse; A durchgehend. Jahre 2016–2019.
    a = _series(lambda d: 100.0 * (1.1 if d.month >= 7 else 1.0), "2015-12-01", "2019-12-31")
    b = _series(lambda d: 100.0 if d.month < 3 else 105.0, "2017-12-01", "2019-12-31")
    groups = [G("S", 1.0), G("w", 0.5, "S", (1, 1), (4, 30))]
    legs = [L("B", (1, 1), (4, 30), 1.0, "w"), L("A", (6, 1), (12, 31), 0.5, "S")]
    res = strat.simulate(
        {"A": a, "B": b}, legs, 2016, 2019, capital=1000, groups=groups, fill_missing=False
    )
    s_b = res.legs[0]
    assert s_b.years_total == 4 and s_b.missing_years == [2016, 2017]
    assert s_b.trades == 2 and s_b.mean == pytest.approx(5.0)
    w = res.groups["w"]
    assert w.missing_years == [2016, 2017] and w.runs == 2 and w.mean == pytest.approx(5.0)
    assert res.groups["S"].missing_years == [2016, 2017]
    assert strat.coverage_note(4, [2016, 2017], 2016) == "erst ab 2018 (2 von 4 J.)"
    assert strat.coverage_note(4, [2017], 2016) == "3 von 4 Jahren"
    assert strat.coverage_note(4, [], 2016) is None
    # 2016: Geld für B lag als Bargeld im Strang, A lief trotzdem
    assert not res.warnings
    y2016 = res.yearly[2016]
    assert y2016 == pytest.approx(5.0, abs=0.01)  # nur A: 50 % × 10 %


def test_missing_years_filled_with_average_return():
    # B: +5 % in jedem Jahr mit Kursen (2018, 2019); 2016 und 2017 ohne Kurse → Ø 5 % angenommen
    a = _series(flat, "2015-12-01", "2019-12-31")
    b = _series(lambda d: 100.0 if d.month < 3 else 105.0, "2017-12-01", "2019-12-31")
    groups = [G("w", 0.5, start=(1, 1), end=(4, 30))]
    legs = [L("B", (1, 1), (4, 30), 1.0, "w"), L("A", (6, 1), (12, 31), 0.5)]
    res = strat.simulate({"A": a, "B": b}, legs, 2016, 2019, capital=1000, groups=groups)
    s_b = res.legs[0]
    assert s_b.filled_years == [2016, 2017] and s_b.assumed_mean == pytest.approx(5.0)
    assert s_b.trades == 2  # Statistik nur aus echten Kursen
    synthetic = [t for t in res.trades if t.synthetic]
    assert [t.year for t in synthetic] == [2016, 2017]
    assert synthetic[0].return_pct == pytest.approx(5.0)
    assert synthetic[0].pnl == pytest.approx(500 * 1.05 - 500)
    # Gruppe und Konto zählen die aufgefüllten Jahre mit, aber markiert
    w = res.groups["w"]
    assert w.runs == 4 and w.filled_years == [2016, 2017] and not w.missing_years
    assert res.filled_years == [2016, 2017]
    assert res.yearly[2016] == pytest.approx(2.5, abs=0.01)  # 50 % × 5 %
    assert res.fill_notes and "angenommen Ø 5,00 %" in res.fill_notes[0]
    assert strat.years_text([2000, 2001, 2002, 2005]) == "2000–2002, 2005"
    # Verlauf im Jahr: gleichmäßig, Ende des Zeitraums = 1,05
    mid = res.nav[pd.Timestamp("2016-02-29")]
    assert 1000 < mid < 1025


def test_no_data_at_all_stays_cash_even_when_filling():
    a = _series(flat, "2015-12-01", "2019-12-31")
    b = _series(flat, "2019-06-03", "2019-12-31")  # keine vollständige Periode Jan–Apr
    legs = [L("B", (1, 1), (4, 30), 0.5), L("A", (6, 1), (12, 31), 0.5)]
    res = strat.simulate({"A": a, "B": b}, legs, 2016, 2019, capital=1000)
    assert not any(t.synthetic for t in res.trades)
    assert "blieb als Geld liegen" in res.fill_notes[0]
