"""Reiter „Merkliste“ im Bereich Saison: feste und eigene Werte, Wert hinzufügen/entfernen.

Fachlogik in `seasonal_watchlist.py`; hier nur Formular, Weiterleitung und Anzeige.
"""

from __future__ import annotations

from collections.abc import Callable
from urllib.parse import parse_qs, urlencode

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session, sessionmaker

from seasonator import seasonal_watchlist as wl
from seasonator.config import Config
from seasonator.storage.history_store import HistoryStore


def safe_next(target: str | None) -> str | None:
    """Rücksprung nur innerhalb des Saison-Bereichs (kein Sprung auf fremde Seiten)."""
    if target and target.startswith("saison") and "//" not in target and "\\" not in target:
        return target
    return None


def register_season_watchlist(
    app: FastAPI,
    config: Config,
    render: Callable[..., HTMLResponse],
    sessions: sessionmaker[Session],
) -> None:
    store = HistoryStore(config.data_dir / "history")

    def page(request: Request, **context) -> HTMLResponse:
        with sessions() as s:
            watches = wl.all_watches(s)
        rows = [{"watch": w, "coverage": wl.coverage(store, w.data_symbol)} for w in watches]
        return render(
            request, "saison_werte.html", active="saison-werte", rows=rows,
            custom_count=sum(w.custom for w in watches), convertible=wl.CONVERTIBLE,
            **{"error": None, "ticker": "", "label": "", "added": None, "removed": None} | context,
        )  # fmt: skip

    @app.get("/saison/werte", response_class=HTMLResponse)
    def watchlist_page(request: Request, neu: str | None = None, entfernt: str | None = None):
        added = None
        if neu:
            with sessions() as s:
                added = wl.find(wl.all_watches(s), neu)
        return page(request, added=added, removed=entfernt)

    @app.post("/saison/werte", response_class=HTMLResponse)
    async def watchlist_add(request: Request):
        form = {k: v[-1] for k, v in parse_qs((await request.body()).decode("utf-8")).items()}
        ticker, name = form.get("ticker", ""), form.get("name", "")
        try:
            with sessions.begin() as s:
                result = wl.add_watch(s, store, ticker, name)
        except ValueError as exc:
            return page(request, error=str(exc), ticker=ticker, label=name)
        prefix = getattr(request.state, "ingress", "")
        target = safe_next(form.get("weiter"))
        if target:
            return RedirectResponse(f"{prefix}/{target}", 303)
        query = urlencode({"neu": result.watch.symbol})
        return RedirectResponse(f"{prefix}/saison/werte?{query}", 303)

    @app.post("/saison/werte/{symbol}/entfernen")
    def watchlist_remove(request: Request, symbol: str):
        with sessions.begin() as s:
            removed = wl.remove_watch(s, symbol)
        prefix = getattr(request.state, "ingress", "")
        query = "?" + urlencode({"entfernt": symbol}) if removed else ""
        return RedirectResponse(f"{prefix}/saison/werte{query}", 303)
