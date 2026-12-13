from datetime import date

import pytest

from seasonator.seasonal_strategy import Group, Leg
from seasonator.seasonal_upcoming import Plan, holdings, upcoming

# Strang „USA“ mit 50 % des Kontos; darin S&P 500 im Winter (über den Jahreswechsel) zu 80 %
GROUPS = [Group("USA", 0.5)]
WINTER = Leg("SXR8", (11, 1), (4, 30), 0.8, "USA")
GOLD = Leg("XGDU", (12, 12), (2, 27), 0.25)  # 12.12.2026 ist ein Samstag
PLAN = Plan("Basis", GROUPS, [WINTER, GOLD])


def test_upcoming_buys_and_sells_on_workdays_with_account_weight():
    events = upcoming(PLAN, date(2026, 11, 9), horizon_days=60)
    assert [(e.day, e.action, e.symbol) for e in events] == [(date(2026, 12, 14), "Kauf", "XGDU")]
    assert events[0].weight == pytest.approx(0.25)
    # Kauf am 01.11.2026 (Sonntag) → Montag 02.11.
    events = upcoming(PLAN, date(2026, 10, 25), horizon_days=10)
    assert [(e.day, e.action, e.path) for e in events] == [
        (date(2026, 11, 2), "Kauf", "USA › SXR8")
    ]
    assert events[0].weight == pytest.approx(0.4)
    # Verkauf am 30.04.2027 (Freitag) gehört zum Durchlauf ab November 2026
    events = upcoming(PLAN, date(2027, 4, 20), horizon_days=15)
    assert [(e.day, e.action) for e in events] == [(date(2027, 4, 30), "Verkauf")]


def test_holdings_over_year_end():
    held = holdings(PLAN, date(2027, 1, 15))
    assert [(h.symbol, h.since, h.until) for h in held] == [
        ("XGDU", date(2026, 12, 14), date(2027, 2, 26)),
        ("SXR8", date(2026, 11, 2), date(2027, 4, 30)),
    ]
    assert holdings(PLAN, date(2026, 7, 1)) == []
