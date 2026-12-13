"""Templates, Zahlenfilter und `render`."""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

HERE = Path(__file__).parent

Render = Callable[..., HTMLResponse]


def de(value: object, digits: int = 2) -> str:
    """Zahl im deutschen Format (1.234,56); leere Werte als „–“."""
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return "–"
    if isinstance(value, int | float):
        return f"{value:,.{digits}f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return str(value)


def signed(value: object, digits: int = 2) -> str:
    """Wie `de`, aber mit Vorzeichen bei positiven Werten (Gewinne nie nur über die Farbe)."""
    text = de(value, digits)
    if isinstance(value, int | float) and not math.isnan(value) and round(value, digits) > 0:
        return "+" + text
    return text


def setup_templates(app: FastAPI, **globals_: object) -> Jinja2Templates:
    """Statische Dateien einbinden, Templates mit Filtern und globalen Werten anlegen."""
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
    templates = Jinja2Templates(directory=HERE / "templates")
    templates.env.filters["de"] = de
    templates.env.filters["signed"] = signed
    # Cache-Busting: Browser laden CSS/JS neu, sobald sich eine Datei ändert
    templates.env.globals["static_version"] = str(
        max(int(p.stat().st_mtime) for p in (HERE / "static").iterdir())
    )
    templates.env.globals.update(globals_)
    return templates


def make_render(templates: Jinja2Templates, **base: object) -> Render:
    """`render(request, name, **context)` mit Ingress-Präfix (`root`) und festen Werten."""

    def render(request: Request, name: str, **context) -> HTMLResponse:
        root = getattr(request.state, "ingress", "")
        return templates.TemplateResponse(request, name, {**base, "root": root, **context})

    return render
