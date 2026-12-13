"""Formular-Parameter der Seite Saisonalität: Ausstiegsregeln und Wahlzyklus aus dem Query-String.

Ausgelagert aus `web/seasonal.py`; dort sind die Namen weiter erreichbar.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from seasonator import seasonal_compare
from seasonator.seasonal_cycle import PHASES, parse_phases
from seasonator.seasonal_exits import ExitRule

HISTORY = {"nachbildung": "mit Nachbildung vor Auflage", "echt": "nur echte Kurse"}
CURVE_PARAMS = ("vgl", "vgl2", "vgl3")  # Vergleichswerte im saisonalen Verlauf
CYCLE_PARAM = "zyklus"  # wiederholbar: wahl, nachwahl, midterm, vorwahl


@dataclass(frozen=True)
class ExitOption:
    """Eine Ausstiegsregel im Formular: Query-Parameter, Feld der Regel, Beschriftung."""

    key: str
    field: str
    label: str
    hint: str
    unit: str = "%"  # „%“ oder „Tage“ (Handelstage)
    high: float = 50  # größter erlaubter Wert bei Angaben in %
    in_strategy: bool = True  # lässt sich in die Saison-Strategie übernehmen

    @property
    def levels(self) -> tuple[int, ...]:
        return seasonal_compare.LEVELS[self.field]


EXIT_OPTIONS = (
    ExitOption("stop", "stop_pct", "Stop Loss", "fester Abstand zum Einstiegskurs"),
    ExitOption("tp", "take_profit_pct", "Take-Profit", "Gewinnziel ab Einstiegskurs"),
    ExitOption("trailing", "trailing_pct", "Trailing Stop", "Abstand zum Hoch seit Einstieg"),
    ExitOption("breakeven", "breakeven_pct", "Break-even-Stop", "ab diesem Gewinn auf Einstand"),
    ExitOption("zeit", "time_stop_days", "Zeit-Stop", "Verkauf, wenn dann nicht im Plus", "Tage"),
    ExitOption(
        "trend",
        "trend_days",
        "Trendbruch",
        "Verkauf beim Schluss unter dem Durchschnitt so vieler Tage",
        "Tage",
        in_strategy=False,
    ),
    ExitOption(
        "saisonziel",
        "season_target_pct",
        "Saisonziel",
        "Gewinnziel als Anteil am Median der Vorjahre",
        high=300,
        in_strategy=False,
    ),
    ExitOption(
        "teil",
        "partial_pct",
        "Teilverkauf",
        "bei diesem Gewinn die Hälfte verkaufen",
        in_strategy=False,
    ),
)


EXIT_LABELS = {
    "stop": "Stop",
    "take_profit": "Ziel erreicht",
    "trailing": "Trailing Stop",
    "breakeven": "Break-even",
    "time": "Zeit-Stop",
    "trend": "Trendbruch",
    "season": "Saisonziel",
    "guard": "Crash-Schutz",
}


def parse_pct(text: str | None, label: str = "Stop Loss", high: float = 50) -> float | None:
    """„8“, „8 %“, „7,5“ → 8.0 / 7.5; leer → Regel aus. Erlaubt 0,5 % bis `high`."""
    raw = (text or "").replace("%", "").replace(",", ".").strip()
    if not raw:
        return None
    value = float(raw)
    if not 0.5 <= value <= high:
        raise ValueError(f"{label} zwischen 0,5 und {high:g} %")
    return value


def parse_stop(text: str | None) -> float | None:
    return parse_pct(text, "Stop Loss")


def parse_days(text: str | None, label: str = "Zeit-Stop") -> int | None:
    """„10“, „10 Tage“ → 10; leer → Regel aus. Erlaubt 1–250 Handelstage."""
    raw = (text or "").replace("Tage", "").strip()
    if not raw:
        return None
    if not raw.isdigit() or not 1 <= int(raw) <= 250:
        raise ValueError(f"{label} zwischen 1 und 250 Handelstagen")
    return int(raw)


def parse_rule(values: dict[str, str | None]) -> ExitRule:
    """Query-Parameter (Schlüssel der `EXIT_OPTIONS`, z. B. `stop`, `tp`) → Ausstiegsregel."""
    return ExitRule(**{o.field: _parse_option(o, values.get(o.key)) for o in EXIT_OPTIONS})


def _parse_option(option: ExitOption, text: str | None) -> float | None:
    if option.unit == "%":
        return parse_pct(text, option.label, option.high)
    return parse_days(text, option.label)


def curve_symbols(values: Iterable[str | None], main: str) -> list[str]:
    """Gewählte Vergleichswerte ohne leere, doppelte und den analysierten Wert selbst."""
    picked = ((v or "").strip() for v in values)
    return list(dict.fromkeys(v for v in picked if v and v != main))


def cycle_values(values: Iterable[str]) -> list[str]:
    """Gewählte Phasen in fester Reihenfolge für Formular und Links (leer = alle)."""
    chosen = parse_phases(values)
    return [] if chosen is None else [p.key for p in PHASES if p.key in chosen]


def cycle_query(keys: list[str]) -> list[tuple[str, str]]:
    """Query-Paare der Auswahl, z. B. für `urlencode(…, doseq)` oder angehängte Links."""
    return [(CYCLE_PARAM, k) for k in keys]
