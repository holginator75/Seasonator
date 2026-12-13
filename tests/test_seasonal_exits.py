"""Ausstiegsregeln der Saison-Auswertung: Take-Profit, Trailing Stop, Break-even-Stop."""

from datetime import date

import numpy as np
import pandas as pd
import pytest

from seasonator import seasonal
from seasonator import seasonal_strategy as strat
from seasonator.seasonal_compare import (
    LEVELS,
    exit_comparison,
    exit_date_comparison,
    shift_day,
)
from seasonator.seasonal_exits import (
    BREAKEVEN,
    PLAN,
    SEASON,
    STOP,
    TAKE_PROFIT,
    TIME,
    TRAILING,
    TREND,
    Exit,
    ExitRule,
    find_exit,
)


def _bars(*rows: tuple[float, float, float, float]) -> np.ndarray:
    return np.array(rows, dtype=float)


FLAT = (100, 100, 100, 100)


def test_no_rule_keeps_planned_exit():
    bars = _bars(FLAT, (100, 130, 70, 104))
    assert find_exit(bars, 1, ExitRule()) == Exit(1, 104.0, PLAN)
    assert not ExitRule().active and ExitRule(take_profit_pct=5).active


def test_take_profit_at_target_and_at_open_after_gap():
    bars = _bars(FLAT, (101, 104, 100, 103), (104, 111, 103, 108), (108, 120, 107, 119))
    assert find_exit(bars, 1, ExitRule(take_profit_pct=10)) == Exit(
        2, pytest.approx(110.0), TAKE_PROFIT
    )
    gap = _bars(FLAT, (112, 115, 111, 114), (114, 116, 113, 115))
    assert find_exit(gap, 1, ExitRule(take_profit_pct=10)) == Exit(1, 112.0, TAKE_PROFIT)
    assert find_exit(bars, 1, ExitRule(take_profit_pct=25)).reason == PLAN


def test_take_profit_short_mirrored():
    bars = _bars(FLAT, (99, 100, 94, 95), (95, 96, 88, 90))
    assert find_exit(bars, -1, ExitRule(take_profit_pct=10)) == Exit(
        2, pytest.approx(90.0), TAKE_PROFIT
    )


def test_stop_and_take_profit_same_day_assumes_stop():
    bars = _bars(FLAT, (100, 112, 94, 105), (105, 106, 104, 105))
    found = find_exit(bars, 1, ExitRule(stop_pct=5, take_profit_pct=10))
    assert found == Exit(1, pytest.approx(95.0), STOP, ambiguous=True)
    # Eröffnung schon über dem Ziel: Verkauf zur Eröffnung, nichts angenommen
    gap = _bars(FLAT, (111, 112, 94, 105))
    assert find_exit(gap, 1, ExitRule(stop_pct=5, take_profit_pct=10)) == Exit(
        1, 111.0, TAKE_PROFIT
    )


def test_trailing_stop_follows_high_from_next_day():
    bars = _bars(
        FLAT,
        (100, 120, 100, 118),  # Hoch 120 → Stop ab morgen 108; heute noch 90
        (118, 119, 109, 110),  # Tief 109 hält
        (110, 111, 105, 106),  # Tief 105 unter 108 → Verkauf zu 108
        (106, 130, 106, 130),
    )
    assert find_exit(bars, 1, ExitRule(trailing_pct=10)) == Exit(3, pytest.approx(108.0), TRAILING)
    # Am Tag des Hochs gilt noch der Stop vom Vortag (90), obwohl das Tief unter 108 liegt
    same_day = _bars(FLAT, (100, 120, 95, 118), (118, 119, 117, 118))
    assert find_exit(same_day, 1, ExitRule(trailing_pct=10)).reason == PLAN
    short = _bars(FLAT, (100, 100, 80, 82), (82, 89, 81, 88))
    assert find_exit(short, -1, ExitRule(trailing_pct=10)) == Exit(2, pytest.approx(88.0), TRAILING)


def test_breakeven_stop_only_after_gain_reached():
    bars = _bars(FLAT, (100, 106, 100, 105), (105, 105, 98, 99), (99, 99, 90, 91))
    assert find_exit(bars, 1, ExitRule(breakeven_pct=5)) == Exit(2, pytest.approx(100.0), BREAKEVEN)
    assert find_exit(bars, 1, ExitRule(breakeven_pct=8)) == Exit(3, 91.0, PLAN)
    # Fester Stop und Break-even zusammen: es gilt der engere
    both = find_exit(bars, 1, ExitRule(stop_pct=3, breakeven_pct=5))
    assert both.reason == BREAKEVEN
    early = _bars(FLAT, (100, 101, 96, 97), (97, 110, 97, 109))
    assert find_exit(early, 1, ExitRule(stop_pct=3, breakeven_pct=5)) == Exit(
        1, pytest.approx(97.0), STOP
    )


def _yearly_bars(first: int = 2016, last: int = 2019) -> pd.DataFrame:
    """Jedes Jahr ab März: gerade Jahre erst Hoch 112, dann Schluss 104; ungerade erst Tief 94,
    dann Schluss 108. Einstieg jeweils 100."""
    days = pd.bdate_range(f"{first}-01-01", f"{last}-12-31")
    rows = []
    for d in days:
        even = d.year % 2 == 0
        if d.month < 3 or (d.month == 3 and d.day <= 3):
            rows.append((100.0, 100.0, 100.0, 100.0))
        elif d.month == 3:
            rows.append((100.0, 112.0, 100.0, 104.0) if even else (100.0, 100.0, 94.0, 96.0))
        else:
            rows.append((104.0,) * 4 if even else (108.0,) * 4)
    return pd.DataFrame(rows, columns=["open", "high", "low", "close"], index=days)


def test_analyze_with_take_profit_counts_reasons():
    bars = _yearly_bars()
    today = date(2020, 1, 10)
    plain = seasonal.analyze(bars, (3, 1), (5, 31), today=today)
    assert plain.stats.mean == pytest.approx(6.0)
    tp = seasonal.analyze(bars, (3, 1), (5, 31), today=today, rule=ExitRule(take_profit_pct=10))
    assert tp.stats.took_profit == 2 and tp.stats.stopped == 0
    assert tp.stats.mean == pytest.approx(9.0)  # 2 × +10 %, 2 × +8 %
    hit = [r for r in tp.results if r.exit_reason == TAKE_PROFIT]
    assert [r.year for r in hit] == [2016, 2018] and not any(r.stopped for r in hit)
    assert all(r.exit_date.month == 3 for r in hit)


def test_exit_comparison_rows_against_baseline():
    bars = _yearly_bars()
    rows = {r.level: r for r in exit_comparison(bars, (3, 1), (5, 31), field="take_profit_pct")}
    assert list(rows) == [None, *LEVELS["take_profit_pct"]]
    base = rows[None]
    assert base.triggered == 0 and base.delta_mean == pytest.approx(0.0)
    # Ziel 10 %: gerade Jahre +10 statt +4 (besser), ungerade unverändert
    assert (rows[10].triggered, rows[10].better, rows[10].worse) == (2, 2, 0)
    assert rows[10].delta_mean == pytest.approx(3.0)
    # Ziel 2 %: gerade Jahre +2 statt +4 (verschenkter Gewinn); ungerade eröffnen im April
    # über dem Ziel und verkaufen zur Eröffnung 108 – gleiches Ergebnis wie ohne Ziel
    assert (rows[2].triggered, rows[2].better, rows[2].worse) == (4, 0, 2)
    assert rows[2].delta_mean == pytest.approx(-1.0)
    assert rows[15].triggered == 0 and rows[15].stats.mean == pytest.approx(base.stats.mean)


def test_exit_comparison_keeps_other_rules_fixed():
    bars = _yearly_bars()
    rows = {
        r.level: r
        for r in exit_comparison(
            bars, (3, 1), (5, 31), field="take_profit_pct", base=ExitRule(stop_pct=5)
        )
    }
    # Der Stop 5 % gilt in jeder Zeile: ungerade Jahre −5 %
    assert rows[None].stats.stopped == 2 and rows[None].stats.mean == pytest.approx(-0.5)
    assert rows[10].stats.stopped == 2 and rows[10].stats.took_profit == 2
    with pytest.raises(ValueError):
        exit_comparison(bars, (3, 1), (5, 31), field="unbekannt")


def test_time_stop_sells_at_close_when_not_in_profit():
    bars = _bars(FLAT, (100, 101, 98, 99), (99, 100, 97, 98), (98, 111, 98, 110))
    assert find_exit(bars, 1, ExitRule(time_stop_days=2)) == Exit(2, 98.0, TIME)
    assert not find_exit(bars, 1, ExitRule(time_stop_days=2)).stopped
    # Am Stichtag im Plus: Trade läuft bis zum geplanten Ausstieg
    up = _bars(FLAT, (100, 101, 98, 99), (99, 102, 99, 101), (101, 102, 95, 96))
    assert find_exit(up, 1, ExitRule(time_stop_days=2)) == Exit(3, 96.0, PLAN)
    # Stichtag am oder nach dem geplanten Ausstieg: keine Wirkung
    assert find_exit(bars, 1, ExitRule(time_stop_days=3)).reason == PLAN
    # Short: im Plus heißt unter dem Einstiegskurs
    assert find_exit(bars, -1, ExitRule(time_stop_days=2)).reason == PLAN
    assert find_exit(up, -1, ExitRule(time_stop_days=2)) == Exit(2, 101.0, TIME)


def test_time_stop_and_price_stop_order():
    bars = _bars(FLAT, (100, 101, 98, 99), (99, 100, 94, 98), (98, 111, 98, 110))
    # Stop am Stichtag selbst geht vor (Tagesverlauf vor Schlusskurs)
    both = find_exit(bars, 1, ExitRule(stop_pct=5, time_stop_days=2))
    assert both == Exit(2, pytest.approx(95.0), STOP)
    # Zeit-Stop vor einem späteren Stop
    assert find_exit(bars, 1, ExitRule(stop_pct=5, time_stop_days=1)) == Exit(1, 99.0, TIME)


def test_analyze_counts_time_stops():
    bars = _yearly_bars()
    rule = ExitRule(time_stop_days=5)
    res = seasonal.analyze(bars, (3, 1), (5, 31), today=date(2020, 1, 10), rule=rule)
    # Ungerade Jahre stehen nach 5 Tagen bei 96 → Verkauf (−4 %), gerade laufen weiter (+4 %)
    assert res.stats.time_stopped == 2 and res.stats.stopped == 0
    assert res.stats.mean == pytest.approx(0.0)
    assert [r.year for r in res.results if r.exit_reason == TIME] == [2017, 2019]
    rows = {r.level: r for r in exit_comparison(bars, (3, 1), (5, 31), field="time_stop_days")}
    assert list(rows) == [None, *LEVELS["time_stop_days"]]
    assert (rows[5].triggered, rows[5].better, rows[5].worse) == (2, 0, 2)


def test_shift_day_wraps_over_year_end():
    assert shift_day((12, 28), 5) == (1, 2)
    assert shift_day((1, 3), -5) == (12, 29)
    assert shift_day((5, 31), 0) == (5, 31)


def test_exit_date_comparison_against_chosen_day():
    bars = _yearly_bars()
    rows = {
        r.offset: r for r in exit_date_comparison(bars, (3, 1), (4, 10), offsets=(-15, -5, 0, 5))
    }
    assert list(rows) == [-15, -5, 0, 5]
    assert rows[0].end == (4, 10) and rows[-15].end == (3, 26) and rows[5].end == (4, 15)
    assert rows[0].stats.mean == pytest.approx(6.0) and rows[0].delta_mean == pytest.approx(0.0)
    # 15 Tage früher: ungerade Jahre stehen noch bei 96 statt 108, gerade unverändert bei 104
    assert (rows[-15].better, rows[-15].worse) == (0, 2)
    assert rows[-15].delta_mean == pytest.approx(-6.0)
    assert rows[5].delta_mean == pytest.approx(0.0) and rows[5].stats.years == 4


def test_exit_date_comparison_drops_impossible_shifts_and_uses_common_years():
    bars = _yearly_bars()
    # Zeitraum von 3 Tagen: 5 Tage früher läge vor dem Einstieg
    rows = exit_date_comparison(bars, (3, 1), (3, 4), offsets=(-5, 0, 5))
    assert [r.offset for r in rows] == [0, 5]
    # Ausstieg Ende Dezember: +5 Tage reicht 2019 über das Datenende → 2019 zählt nirgends
    late = exit_date_comparison(bars, (3, 1), (12, 30), offsets=(0, 5))
    assert [r.stats.years for r in late] == [3, 3]


def _simulate(leg: strat.Leg) -> strat.Result:
    bars = _yearly_bars()
    return strat.simulate({"A": bars["close"]}, [leg], 2016, 2019, capital=1000.0, bars={"A": bars})


def test_strategy_take_profit_sells_early_at_target():
    res = _simulate(strat.Leg("A", (3, 1), (5, 31), 1.0, take_profit=10))
    # Gerade Jahre: Ziel +10 % im März erreicht; ungerade: bis Ende Mai gehalten (+8 %)
    assert res.metrics.end_value == pytest.approx(1000 * 1.10 * 1.08 * 1.10 * 1.08)
    hit = [t for t in res.trades if t.exit_reason == TAKE_PROFIT]
    assert [t.year for t in hit] == [2016, 2018]
    assert all(t.exit_date.month == 3 and not t.stopped for t in hit)
    assert all(t.return_pct == pytest.approx(10.0) for t in hit)
    assert res.legs[0].early == 2 and res.legs[0].stopped == 0


def test_strategy_time_stop_and_trailing_stop():
    timed = _simulate(strat.Leg("A", (3, 1), (5, 31), 1.0, time_stop=5))
    # Ungerade Jahre stehen nach 5 Tagen bei 96 → Verkauf (−4 %), gerade laufen weiter (+4 %)
    assert timed.metrics.end_value == pytest.approx(1000 * 1.04 * 0.96 * 1.04 * 0.96)
    assert [t.year for t in timed.trades if t.exit_reason == TIME] == [2017, 2019]
    assert timed.legs[0].early == 2 and timed.legs[0].stopped == 0
    trailing = _simulate(strat.Leg("A", (3, 1), (5, 31), 1.0, trailing=5))
    # Ungerade Jahre: Tief 94 unter 95 → −5 %. Gerade: Stop zieht auf 106,4 nach (Hoch 112),
    # die nächste Eröffnung bei 100 liegt darunter → Verkauf zur Eröffnung, ±0 %
    assert all(t.exit_reason == TRAILING and t.stopped for t in trailing.trades)
    assert trailing.metrics.end_value == pytest.approx(1000 * 0.95 * 0.95)
    assert trailing.legs[0].stopped == 4


def test_leg_rule_combines_all_exits():
    leg = strat.Leg("A", (3, 1), (5, 31), 1.0, "", 5, 10, 6, 3, 8)
    assert leg.rule == ExitRule(5, 10, 6, 3, 8)
    assert not strat.Leg("A", (3, 1), (5, 31), 1.0).rule.active


def test_trend_break_needs_close_above_average_first():
    history = np.full(4, 100.0)
    bars = _bars(FLAT, (100, 105, 100, 104), (104, 104, 98, 99), (99, 120, 99, 118))
    # Tag 1 schließt über dem 5-Tage-Durchschnitt, Tag 2 darunter → Verkauf zum Schluss
    assert find_exit(bars, 1, ExitRule(trend_days=5), history) == Exit(2, 99.0, TREND)
    assert not find_exit(bars, 1, ExitRule(trend_days=5), history).stopped
    # Einstieg schon unter dem Durchschnitt und nie darüber geschlossen: kein Trendbruch
    weak = _bars(FLAT, (100, 100, 97, 98), (98, 98, 95, 96), (96, 97, 96, 97))
    assert find_exit(weak, 1, ExitRule(trend_days=5), np.full(4, 110.0)).reason == PLAN
    # Ohne genug Schlusskurse gibt es keinen Durchschnitt
    assert find_exit(bars, 1, ExitRule(trend_days=5)).reason == PLAN
    # Short: Trendbruch ist ein Schluss über dem Durchschnitt
    short = _bars(FLAT, (100, 100, 95, 96), (96, 102, 96, 101), (101, 101, 90, 91))
    assert find_exit(short, -1, ExitRule(trend_days=5), history) == Exit(2, 101.0, TREND)
    # Ein Stop im Tagesverlauf desselben Tages geht vor
    both = find_exit(bars, 1, ExitRule(stop_pct=1.5, trend_days=5), history)
    assert both == Exit(2, pytest.approx(98.5), STOP)


def test_season_target_uses_given_median_and_nearer_target():
    bars = _bars(FLAT, (101, 104, 100, 103), (104, 111, 103, 108))
    rule = ExitRule(season_target_pct=100)
    assert find_exit(bars, 1, rule, season_median=4.0) == Exit(1, pytest.approx(104.0), SEASON)
    half = find_exit(bars, 1, ExitRule(season_target_pct=50), season_median=4.0)
    assert half == Exit(1, pytest.approx(102.0), SEASON)
    # Ohne Median oder mit negativem Median: kein Ziel
    assert find_exit(bars, 1, rule).reason == PLAN
    assert find_exit(bars, 1, rule, season_median=-2.0).reason == PLAN
    # Fester Take-Profit näher als das Saisonziel
    near = find_exit(bars, 1, ExitRule(take_profit_pct=3, season_target_pct=100), None, 4.0)
    assert near == Exit(1, pytest.approx(103.0), TAKE_PROFIT)


def test_season_medians_only_from_earlier_years():
    bars = _yearly_bars(2010, 2019)  # gerade Jahre +4 %, ungerade +8 %
    medians = seasonal.season_medians(bars, (3, 1), (5, 31), 1)
    assert list(medians) == [2015, 2016, 2017, 2018, 2019]  # erst nach 5 Vorjahren
    assert medians[2015] == pytest.approx(4.0) and medians[2016] == pytest.approx(6.0)
    # Spätere Kurse ändern das Ziel eines Jahres nicht
    cut = seasonal.season_medians(bars[:"2016-12-31"], (3, 1), (5, 31), 1)
    assert cut[2015] == medians[2015] and cut[2016] == medians[2016]

    rule = ExitRule(season_target_pct=100)
    res = seasonal.analyze(bars, (3, 1), (5, 31), today=date(2020, 1, 10), rule=rule)
    assert [r.exit_reason for r in res.results] == [PLAN] * 5 + [SEASON] * 5
    by_year = {r.year: r for r in res.results}
    assert by_year[2016].return_pct == pytest.approx(6.0)  # Ziel 6 % statt +4 % am Ende
    assert by_year[2017].return_pct == pytest.approx(8.0)  # Eröffnung über dem Ziel
    assert res.stats.took_profit == 5 and res.stats.stopped == 0


def test_partial_sale_blends_half_and_half():
    bars = _bars(FLAT, (100, 106, 100, 105), (105, 108, 104, 107))
    found = find_exit(bars, 1, ExitRule(partial_pct=5))
    assert found == Exit(2, 107.0, PLAN, partial_index=1, partial_price=pytest.approx(105.0))
    frame = pd.DataFrame(
        bars,
        columns=["open", "high", "low", "close"],
        index=pd.bdate_range("2020-01-01", periods=3),
    )
    r = seasonal.year_result(frame, 2020, (1, 1), (1, 3), 1, rule=ExitRule(partial_pct=5))
    assert r.return_pct == pytest.approx(6.0)  # Hälfte +5 %, Hälfte +7 %
    assert r.partial_date == date(2020, 1, 2) and r.partial_price == pytest.approx(105.0)
    assert r.exit_reason == PLAN and r.exit_date == date(2020, 1, 3)


def test_partial_sale_order_against_stop_and_target():
    rule = ExitRule(stop_pct=5, partial_pct=5)
    # Stop und Teilverkauf am selben Tag, Reihenfolge unbekannt → nur der Stop
    same = find_exit(_bars(FLAT, (100, 106, 94, 95)), 1, rule)
    assert same == Exit(1, pytest.approx(95.0), STOP, ambiguous=True)
    # Eröffnung schon über dem Teilverkaufskurs: erst Teilverkauf, dann Stop
    gap = find_exit(_bars(FLAT, (106, 107, 94, 95)), 1, rule)
    assert (gap.reason, gap.partial_index, gap.partial_price) == (STOP, 1, 106.0)
    # Teilverkaufskurs erst nach dem Stop erreicht: zählt nicht
    late = find_exit(_bars(FLAT, (100, 100, 94, 95), (95, 110, 95, 109)), 1, rule)
    assert late.reason == STOP and late.partial_index is None
    day = _bars(FLAT, (100, 107, 100, 106))
    # Take-Profit der ganzen Position liegt näher als der Teilverkauf
    assert find_exit(day, 1, ExitRule(take_profit_pct=3, partial_pct=5)).partial_index is None
    far = find_exit(day, 1, ExitRule(take_profit_pct=6, partial_pct=3))
    assert (far.reason, far.partial_price) == (TAKE_PROFIT, pytest.approx(103.0))


def test_comparison_of_partial_sale_and_trend():
    bars = _yearly_bars()
    rows = {r.level: r for r in exit_comparison(bars, (3, 1), (5, 31), field="partial_pct")}
    # 10 %: gerade Jahre Hälfte zu 110, Rest endet bei 104 → +7 statt +4 %
    assert (rows[10].triggered, rows[10].better, rows[10].worse) == (2, 2, 0)
    assert rows[10].stats.partials == 2 and rows[10].delta_mean == pytest.approx(1.5)
    # 2 %: gerade Jahre +3 statt +4 %; ungerade eröffnen bei 108 → Ergebnis unverändert
    assert (rows[2].triggered, rows[2].better, rows[2].worse) == (4, 0, 2)
    trend = exit_comparison(bars, (3, 1), (5, 31), field="trend_days")
    assert [r.level for r in trend] == [None, *LEVELS["trend_days"]]
    # Ungerade Jahre fallen nach dem Einstieg unter den Durchschnitt → Verkauf bei 96
    assert trend[1].triggered == 2 and trend[1].stats.trend_stopped == 2
