"""Strategie aus einem eingefügten Link lesen.

Eine Strategie steht vollständig im Query-String der Seite „Strategie planen“
(`…/saison/strategie?k=p&w=SXR8&v=1.11.&b=30.4.&a=100&…`). Angenommen werden Links aus dem
Seasonator, dem Tradinator (auch hinter dem Home-Assistant-Ingress) und der früheren
„Tradinator Saison“ – Host und Pfad davor spielen keine Rolle –, außerdem nur der Teil ab „?“.
Hinweis-Parameter (`NOT_PLAN`) gehören nicht zur Strategie; der Name aus `gespeichert` bzw.
`vorlage` wird als Vorschlag zum Speichern weitergegeben.
"""

from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import parse_qsl, urlencode

# Hinweise auf der Seite „Strategie planen“, nicht Teil der Strategie
NOT_PLAN = ("gespeichert", "uebernommen", "vorlage", "aus_link")
NAME_PARAMS = ("gespeichert", "vorlage")
STRATEGY_PATH = "saison/strategie"


@dataclass(frozen=True)
class LinkedStrategy:
    query: str  # Query-String der Strategie ohne Hinweise
    name: str | None  # Name aus dem Link, falls vorhanden


def parse_link(text: str) -> LinkedStrategy:
    """Link (oder nur dessen Query-String) → Strategie; `ValueError` mit Hinweis für den User."""
    text = text.strip().replace("&amp;", "&").split("#", 1)[0]
    if not text:
        raise ValueError("Bitte einen Link einfügen.")
    if "?" in text:
        path, query = text.split("?", 1)
        _check_path(path.rstrip("/"))
    elif "=" in text and "/" not in text:
        query = text  # nur der Teil nach dem „?“
    else:
        raise ValueError(
            "Im Link fehlt der Teil nach dem „?“ – dort steht die Strategie. "
            "Bitte den vollständigen Link kopieren."
        )
    pairs = parse_qsl(query, keep_blank_values=True)
    if not any(k == "w" and v.strip() for k, v in pairs):
        raise ValueError(
            "Der Link enthält keine Positionen. Strategie-Links sind sehr lang – bitte den "
            "vollständigen Link kopieren."
        )
    name = next((v.strip() for k, v in pairs if k in NAME_PARAMS and v.strip()), None)
    return LinkedStrategy(urlencode([(k, v) for k, v in pairs if k not in NOT_PLAN]), name)


def _check_path(path: str) -> None:
    if not path or path.endswith(STRATEGY_PATH):
        return
    if path.endswith("saison"):
        raise ValueError(
            "Das ist ein Link auf „Werte analysieren“, nicht auf eine Strategie. Von dort führt "
            "„Strategie zusammenstellen“ zur Strategie."
        )
    raise ValueError("Der Link führt nicht zu einer Strategie (erwartet: …/saison/strategie?…).")
