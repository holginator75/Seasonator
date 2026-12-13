import dataclasses
from datetime import date

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from seasonator import seasonal, seasonal_compare, seasonal_cycle
from seasonator.app import create_app
from seasonator.config import load_config
from seasonator.seasonal_exits import ExitRule
from seasonator.web.seasonal_params import cycle_values


def test_phase_of_and_parse():
    assert [seasonal_cycle.phase_of(y).key for y in (2024, 2025, 2026, 2027, 2028)] == [
        "wahl", "nachwahl", "midterm", "vorwahl", "wahl",
    ]  # fmt: skip
    assert seasonal_cycle.parse_phases([]) is None
    assert seasonal_cycle.parse_phases(["wahl", "nachwahl", "midterm", "vorwahl"]) is None
    assert seasonal_cycle.parse_phases(["vorwahl", " wahl"]) == {"wahl", "vorwahl"}
    with pytest.raises(ValueError):
        seasonal_cycle.parse_phases(["schaltjahr"])
    assert seasonal_cycle.describe(frozenset({"vorwahl", "wahl"})) == "Wahljahr, Vorwahljahr"
    assert cycle_values(["vorwahl", "wahl"]) == ["wahl", "vorwahl"]


def _bars() -> pd.Series:
    """Jedes Jahr März flach, im April je nach Wahlzyklus: Wahljahr −10 %, sonst +5 %."""
    days = pd.bdate_range("2011-12-01", "2023-12-31")
    level, values, year = 100.0, [], None
    for d in days:
        if d.year != year:
            year, base = d.year, level
        if d.month == 4:
            level = base * (0.9 if d.year % 4 == 0 else 1.05)
        values.append(level)
    return pd.Series(values, index=days)


def test_analyze_and_comparisons_use_only_selected_phases():
    bars = _bars()
    args = (bars, (3, 1), (5, 31), 2012, 2023)
    full = seasonal.analyze(*args, today=date(2024, 1, 10))
    assert full.stats.years == 12 and full.stats.losers == 3
    only = seasonal.analyze(*args, today=date(2024, 1, 10), phases=frozenset({"wahl"}))
    assert [r.year for r in only.results] == [2012, 2016, 2020]
    assert only.stats.mean == pytest.approx(-10.0) and only.phases == {"wahl"}
    assert set(only.seasonal_years) <= {2012, 2016, 2020}
    assert all(y % 4 == 0 for y in only.monthly.index)
    others = seasonal.analyze(
        *args, today=date(2024, 1, 10), phases=frozenset({"nachwahl", "midterm", "vorwahl"})
    )
    assert others.stats.years == 9 and others.stats.hit_rate == 100
    rows = seasonal_compare.exit_comparison(*args, field="stop_pct", phases=frozenset({"wahl"}))
    assert rows[0].stats.years == 3
    shifts = seasonal_compare.exit_date_comparison(*args, phases=frozenset({"midterm"}))
    assert all(r.stats.years == 3 for r in shifts)


def test_phase_comparison():
    rows = seasonal_cycle.phase_comparison(_bars(), (3, 1), (5, 31), 2012, 2023, 1, ExitRule())
    by = {(r.phase.key if r.phase else "alle"): r for r in rows}
    assert by["alle"].stats.years == 12 and by["alle"].years[0] == 2012
    assert by["wahl"].years == [2012, 2016, 2020] and by["wahl"].stats.mean == pytest.approx(-10)
    assert by["vorwahl"].stats.mean == pytest.approx(5.0)


@pytest.fixture
def client(tmp_path, monkeypatch):
    bars = _bars()
    df = pd.DataFrame({"date": bars.index.date, "close": bars.to_numpy()})
    monkeypatch.setattr("seasonator.providers.yahoo.fetch_daily", lambda symbol: df.copy())
    config = dataclasses.replace(load_config(), data_dir=tmp_path)
    return TestClient(create_app(config))


def test_page_with_cycle_selection(client):
    base = "/saison?symbol=SXR8&von=01.03.&bis=31.05.&jahr_von=2012&jahr_bis=2023"
    page = client.get(base)
    assert page.status_code == 200
    text = page.text
    assert "Wahlzyklus im Vergleich" in text and text.count('name="zyklus"') == 4
    assert text.count('name="zyklus" value="wahl" checked') == 1  # ohne Auswahl: alle angehakt
    chosen = client.get(base + "&zyklus=wahl&zyklus=vorwahl").text
    assert "Wahlzyklus: Wahljahr, Vorwahljahr" in chosen
    assert 'value="midterm" >' in chosen or 'value="midterm"  >' in chosen  # nicht angehakt
    assert "&amp;zyklus=wahl&amp;zyklus=vorwahl" in chosen  # Links und nachgeladene Karten
    bad = client.get(base + "&zyklus=schaltjahr").text
    assert "Unbekannte Phase im Wahlzyklus" in bad
    every = client.get(
        "/saison/alle?von=01.03.&bis=31.05.&jahr_von=2012&jahr_bis=2023&zyklus=wahl"
    )
    assert every.status_code == 200 and "&amp;zyklus=wahl" in every.text


# ---------------------------------------------------------------------- Saison-Strategie


def test_field_roundtrip_and_tag():
    phases = frozenset({"vorwahl", "midterm"})
    assert seasonal_cycle.to_field(phases) == "midterm,vorwahl"
    assert seasonal_cycle.from_field("midterm,vorwahl") == phases
    assert seasonal_cycle.from_field("") is None and seasonal_cycle.to_field(None) == ""
    assert seasonal_cycle.tag(phases) == "nur Midterm/Vorwahl"


def test_strategy_leg_only_trades_in_selected_years():
    from seasonator import seasonal_strategy as strat

    bars = _bars()
    leg = strat.Leg("A", (3, 1), (5, 31), 1.0, cycle=frozenset({"wahl"}))
    res = strat.simulate({"A": bars}, [leg], 2012, 2023, capital=1000)
    assert sorted(t.year for t in res.trades) == [2012, 2016, 2020]
    s = res.legs[0]
    assert s.trades == 3 and s.years_total == 3 and not s.missing_years
    assert s.mean == pytest.approx(-10.0)
    # Übrige Jahre: Anteil bleibt Geld, Konto ändert sich nicht
    assert res.yearly[2013] == pytest.approx(0.0, abs=1e-9)
    assert res.metrics.end_value == pytest.approx(1000 * 0.9**3)
    every = strat.simulate({"A": bars}, [strat.Leg("A", (3, 1), (5, 31), 1.0)], 2012, 2023)
    assert len(every.trades) == 12


def test_upcoming_skips_years_outside_cycle():
    from seasonator import seasonal_strategy as strat
    from seasonator.seasonal_upcoming import Plan, holdings, upcoming

    leg = strat.Leg("A", (12, 1), (12, 20), 1.0, cycle=frozenset({"wahl"}))
    plan = Plan("P", [], [leg])
    # 2026 ist Midterm-Jahr: kein Kauf im Dezember; 2028 (Wahljahr) schon
    assert upcoming(plan, date(2026, 11, 25), horizon_days=30) == []
    assert holdings(plan, date(2026, 12, 10)) == []
    assert [e.action for e in upcoming(plan, date(2028, 11, 25), horizon_days=30)] == [
        "Kauf", "Verkauf",
    ]  # fmt: skip


def test_parse_plan_reads_cycle_field():
    from starlette.datastructures import QueryParams

    from seasonator.web.strategy_plan import exit_tags, exit_text, parse_plan

    q = "k=p&n=&p=&w=SXR8&v=01.03.&b=31.05.&a=100&c=vorwahl,midterm"
    rows, _groups, legs, errors = parse_plan(QueryParams(q))
    assert not errors and legs[0].cycle == {"midterm", "vorwahl"}
    assert rows[0]["c"] == "midterm,vorwahl"
    assert "nur Midterm/Vorwahl" in exit_tags(legs[0])
    assert exit_text(legs[0]) == "nur Midterm-Jahr, Vorwahljahr"
    _rows, _g, _l, bad = parse_plan(QueryParams("k=p&w=SXR8&v=01.03.&b=31.05.&a=100&c=x"))
    assert bad and "Wahlzyklus" in bad[0]


def test_round_trip_takes_cycle_into_strategy(client):
    import html
    import re
    from urllib.parse import parse_qs, urlsplit

    q = "k=p&n=&p=&w=SXR8&v=01.03.&b=31.05.&a=100&c=wahl&vergleich=&jahr_von=2012"
    page = client.get(f"/saison/strategie?{q}")
    assert page.status_code == 200 and "nur Wahl" in page.text
    # Editor: nur „Wahl“ angehakt
    after = page.text.split('<input type="hidden" name="c" value="wahl">')[1]
    pick = after.split('class="chip-group cycle-pick"')[1].split("</fieldset>")[0]
    assert pick.count("checked") == 1 and 'value="wahl" aria-label="Wahljahr" checked' in pick
    link = html.unescape(re.search(r'<a class="plan-box plan-p" href="([^"]+)"', page.text)[1])
    assert "zyklus=wahl" in link and "zurueck=" in link
    seasonal_page = client.get("/" + link + "&zyklus=vorwahl")
    assert "Wahlzyklus: Wahljahr, Vorwahljahr" in seasonal_page.text
    take = re.search(r'href="(saison/uebernehmen\?[^"]+)"', seasonal_page.text)[1]
    back = client.get("/" + html.unescape(take), follow_redirects=False)
    assert back.status_code == 303
    location = back.headers["location"]
    sent = parse_qs(urlsplit(location).query, keep_blank_values=True)
    assert sent["c"] == ["wahl,vorwahl"]
    assert "nur Wahljahr, Vorwahljahr" in sent["uebernommen"][0]
    result = client.get(location)
    assert result.status_code == 200 and "nur Wahl/Vorwahl" in result.text
