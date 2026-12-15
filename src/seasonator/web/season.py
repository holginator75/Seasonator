"""Bereich „Saison“: Reiter Anstehend und Gespeicherte Strategien (Werte analysieren und
Strategie planen liegen in `web/seasonal.py` bzw. `web/strategy.py`), dazu „Strategie aus Link
öffnen“.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from urllib.parse import parse_qs, urlencode

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker
from starlette.datastructures import QueryParams

from seasonator import seasonal
from seasonator.config import Config
from seasonator.db.models import SeasonalStrategy
from seasonator.seasonal_data import MAX_AGE_DAYS, guard_statuses
from seasonator.seasonal_link import parse_link
from seasonator.seasonal_strategy import Leg
from seasonator.seasonal_upcoming import (
    HORIZON_DAYS,
    GuardAction,
    Plan,
    guard_actions,
    holdings_all,
    upcoming_all,
)
from seasonator.seasonal_watchlist import all_watches
from seasonator.storage.history_store import HistoryStore
from seasonator.web.strategy_plan import cycle_params, exit_params, exit_text, parse_plan


def to_plan(
    item: SeasonalStrategy, watches: tuple[seasonal.Watch, ...] = seasonal.WATCHLIST
) -> tuple[Plan, list[str]]:
    _, groups, legs, errors = parse_plan(QueryParams(item.query), watches)
    return Plan(item.name, groups, legs), errors


def tracked_plans(sessions: sessionmaker[Session]) -> list[Plan]:
    """Verfolgte Strategien; fehlerhafte (z. B. nach Änderungen am Format) fallen heraus."""
    with sessions() as s:
        watches = all_watches(s)
        items = s.scalars(select(SeasonalStrategy).where(SeasonalStrategy.tracked.is_(True)))
        plans = [to_plan(item, watches) for item in items]
    return [plan for plan, errors in plans if not errors]


def current_guard_actions(
    sessions: sessionmaker[Session],
    store: HistoryStore,
    plans: list[Plan],
    day: date,
    max_age_days: float = MAX_AGE_DAYS,
) -> list[GuardAction]:
    """Handlungen laut Crash-Schutz der verfolgten Strategien (noch ohne Anzeige)."""
    legs = [e.leg for e in upcoming_all(plans, day)] + [h.leg for h in holdings_all(plans, day)]
    if not any(leg.guard for leg in legs):
        return []
    with sessions() as s:
        watches = all_watches(s)
    statuses = guard_statuses(store, legs, watches, max_age_days=max_age_days)
    return guard_actions(plans, day, statuses)


def seasonal_href(leg: Leg) -> str:
    params = {"symbol": leg.symbol, "von": seasonal.format_day(leg.start),
              "bis": seasonal.format_day(leg.end), "richtung": "long",
              **exit_params(leg)}  # fmt: skip
    return "saison?" + urlencode([*params.items(), *cycle_params(leg)])


def register_season(
    app: FastAPI,
    config: Config,
    render: Callable[..., HTMLResponse],
    sessions: sessionmaker[Session],
) -> None:
    store = HistoryStore(config.data_dir / "history")

    def saved() -> list[SeasonalStrategy]:
        with sessions() as s:
            return list(s.scalars(select(SeasonalStrategy).order_by(SeasonalStrategy.name)))

    @app.get("/saison/anstehend", response_class=HTMLResponse)
    def upcoming_page(request: Request):
        day = date.today()
        plans = tracked_plans(sessions)
        events, held = upcoming_all(plans, day), holdings_all(plans, day)
        with sessions() as s:
            watches = all_watches(s)
        legs = [e.leg for e in events if e.action == "Kauf"] + [h.leg for h in held]
        guards = guard_statuses(store, legs, watches)
        return render(
            request, "saison_anstehend.html", active="saison-anstehend",
            plans=plans, saved_count=len(saved()), events=events, held=held, today=day,
            horizon=HORIZON_DAYS, href=seasonal_href, exits=exit_text,
            guards=guards,
        )  # fmt: skip

    def saved_page_response(request: Request, link: str = "", link_error: str | None = None):
        rows = []
        with sessions() as s:
            watches = all_watches(s)
        for item in saved():
            plan, errors = to_plan(item, watches)
            rows.append({"item": item, "legs": len(plan.legs), "errors": errors})
        return render(
            request, "saison_gespeichert.html", active="saison-gespeichert",
            rows=rows, link=link, link_error=link_error,
        )  # fmt: skip

    @app.get("/saison/gespeichert", response_class=HTMLResponse)
    def saved_page(request: Request):
        return saved_page_response(request)

    @app.post("/saison/strategie/aus-link", response_class=HTMLResponse)
    async def open_link(request: Request):
        """Eingefügten Link prüfen und die Strategie (noch ungespeichert) öffnen."""
        form = parse_qs((await request.body()).decode("utf-8"), keep_blank_values=True)
        text = form.get("link", [""])[-1]
        try:
            linked = parse_link(text)
        except ValueError as exc:
            return saved_page_response(request, text, str(exc))
        hints = [("aus_link", "1")] + ([("vorlage", linked.name)] if linked.name else [])
        prefix = getattr(request.state, "ingress", "")
        return RedirectResponse(
            f"{prefix}/saison/strategie?{linked.query}&{urlencode(hints)}", 303
        )

    @app.post("/saison/strategie/{item_id}/verfolgen")
    async def track(request: Request, item_id: int):
        form = parse_qs((await request.body()).decode("utf-8"))
        on = form.get("an", ["nein"])[-1] == "ja"
        with sessions.begin() as s:
            item = s.get(SeasonalStrategy, item_id)
            if item is not None:
                item.tracked = on
        prefix = getattr(request.state, "ingress", "")
        return RedirectResponse(f"{prefix}/saison/gespeichert", 303)
