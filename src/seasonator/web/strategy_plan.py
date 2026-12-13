"""Strategie als Query-String: zerlegen in Stränge und Positionen, Editor-Baum, einzelne Position
ändern (für die Seite „Strategie planen“ und Saison › Anstehend).

Die ganze Strategie steht im Query-String (Link = Strategie). Jeder Baustein (Strang oder
Position) ist eine Zeile aus gleich langen Listen in Baumreihenfolge:
    k = g (Strang) | p (Position), n = Name des Strangs, p = übergeordneter Strang,
    w = Wert, v/b = Beginn/Ende (TT.MM.), a = Anteil am übergeordneten Strang in %,
    s = Stop Loss in % unter dem Einstieg (nur Positionen, leer = ohne),
    t = Take-Profit in %, r = Trailing Stop in %, e = Break-even-Stop in %,
    z = Zeit-Stop in Handelstagen (alle nur Positionen, leer = ohne; siehe `LEG_EXITS`),
    h = Crash-Schutz (`trend`, `markt`, leer = ohne; siehe `seasonal_guard`),
    c = Wahlzyklus als Liste, z. B. `midterm,vorwahl` (leer = alle Jahre; siehe `seasonal_cycle`).
Ältere Links ohne `k` (nur w, v, b, a) bleiben gültig: Positionen direkt im Konto.
Gespeichert wird genau dieser Query-String unter einem Namen (Tabelle `seasonal_strategy`).
"""

from __future__ import annotations

import math
import re
from collections.abc import Sequence
from dataclasses import dataclass
from urllib.parse import urlencode

from starlette.datastructures import QueryParams

from seasonator import seasonal, seasonal_cycle, seasonal_guard
from seasonator import seasonal_strategy as strat
from seasonator.web.seasonal import parse_days, parse_pct


@dataclass(frozen=True)
class LegExit:
    """Eine Ausstiegsregel der Position: Feld im Query-String der Strategie, Attribut von
    `Leg`, Query-Parameter der Seite Saisonalität, Beschriftungen."""

    field: str
    attr: str
    param: str
    label: str
    short: str  # im Text („Stop 5 %“)
    tag: str  # im Jahresplan („SL 5 %“)
    unit: str = "%"


LEG_EXITS = (
    LegExit("s", "stop", "stop", "Stop Loss", "Stop", "SL"),
    LegExit("t", "take_profit", "tp", "Take-Profit", "Ziel", "TP"),
    LegExit("r", "trailing", "trailing", "Trailing Stop", "Trailing", "TS"),
    LegExit("e", "breakeven", "breakeven", "Break-even-Stop", "Break-even", "BE"),
    LegExit("z", "time_stop", "zeit", "Zeit-Stop", "Zeit-Stop", "ZS", "Tage"),
)
FIELDS = ("k", "n", "p", "w", "v", "b", "a", *(x.field for x in LEG_EXITS), "h", "c")


def _value(v: float) -> str:
    return f"{v:g}".replace(".", ",")


def parse_exits(values: dict[str, str | None], key: str = "field") -> dict[str, float | None]:
    """Texte je Regel (Schlüssel: `field` oder `param`) → Attribute von `Leg`."""
    return {
        x.attr: (parse_pct if x.unit == "%" else parse_days)(values.get(getattr(x, key)), x.label)
        for x in LEG_EXITS
    }


def exit_fields(rules: dict[str, float | None]) -> dict[str, str]:
    """Attribute von `Leg` → Felder des Query-Strings der Strategie."""
    return {x.field: f"{rules[x.attr]:g}" if rules[x.attr] else "" for x in LEG_EXITS}


def exit_params(leg: strat.Leg) -> dict[str, str]:
    """Ausstiegsregeln der Position als Query-Parameter der Seite Saisonalität (`stop` immer,
    die übrigen nur, wenn gesetzt – hält die Links kurz)."""
    return {
        x.param: f"{v:g}" if v else ""
        for x in LEG_EXITS
        if (v := getattr(leg, x.attr)) or x.param == "stop"
    }


def exit_text(rules: strat.Leg | dict[str, float | None]) -> str:
    """„Stop 5 %, Ziel 10 %“; leer ohne Regeln."""
    get = rules.get if isinstance(rules, dict) else lambda attr: getattr(rules, attr)
    parts = [f"{x.short} {_value(v)} {x.unit}" for x in LEG_EXITS if (v := get(x.attr))]
    if guard := get("guard"):
        parts.append(seasonal_guard.SHORT[guard])
    if cycle := get("cycle"):
        parts.append(f"nur {seasonal_cycle.describe(cycle)}")
    return ", ".join(parts)


def exit_tags(leg: strat.Leg) -> list[str]:
    """Kurzform für den Jahresplan: „SL 5 %“, „TP 10 %“, „ZS 10 T“."""
    tags = [
        f"{x.tag} {_value(v)} {'T' if x.unit == 'Tage' else '%'}"
        for x in LEG_EXITS
        if (v := getattr(leg, x.attr))
    ]
    tags += [seasonal_guard.TAGS[leg.guard]] if leg.guard else []
    return tags + ([seasonal_cycle.tag(leg.cycle)] if leg.cycle else [])


def cycle_params(leg: strat.Leg) -> list[tuple[str, str]]:
    """Wahlzyklus der Position als Query-Paare der Seite Saisonalität (leer bei allen Jahren)."""
    return [("zyklus", k) for k in seasonal_cycle.keys(leg.cycle)]


NOT_PLAN = ("gespeichert", "uebernommen", "vorlage")  # Hinweise, nicht Teil der Strategie
# Farben für die Werte im Jahresplan (Serien-Tokens, hell und dunkel abgestimmt)
PALETTE = tuple(f"var(--series-{i})" for i in range(1, 13))  # Tokens in style.css
YEAR_DAYS = 365


def num(v: float | None, digits: int = 2) -> float | None:
    return None if v is None or not math.isfinite(v) else round(float(v), digits)


def number(text: str | None, default: float) -> float:
    """Zahl in deutscher oder englischer Schreibweise („10.000“, „0,5“, „0.5“)."""
    if text is None or not text.strip():
        return default
    raw = text.strip().replace(" ", "")
    if "," in raw:
        raw = raw.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"\d{1,3}(\.\d{3})+", raw):
        raw = raw.replace(".", "")
    return float(raw)


def _rows(params) -> list[dict]:
    """Query → Zeilen (eine je Baustein, alle Felder vorhanden)."""
    lists = {f: params.getlist(f) for f in FIELDS}
    count = max(len(v) for v in lists.values())
    legacy = not lists["k"]
    rows = []
    for i in range(count):
        row = {f: (lists[f][i] if i < len(lists[f]) else "").strip() for f in FIELDS}
        if legacy:
            row["k"] = "p"
        if row["k"] == "g" and not (row["n"] or row["a"] or row["v"] or row["b"]):
            continue
        if row["k"] != "g" and not (row["w"] or row["v"] or row["b"] or row["a"]):
            continue
        rows.append(row)
    return rows


def parse_plan(
    params, watches: Sequence[seasonal.Watch] = seasonal.WATCHLIST
) -> tuple[list[dict], list[strat.Group], list[strat.Leg], list[str]]:
    """Formularzeilen → (Zeilen für das Template, Stränge, Positionen, Fehler).

    `watches`: Merkliste, nach der die Währung eines Werts bestimmt wird.
    """
    rows = _rows(params)
    groups, legs, errors = [], [], []
    position_no = 0
    for row in rows:
        try:
            weight = number(row["a"], 100.0) / 100
            if not 0 < weight <= 1:
                raise ValueError("Anteil zwischen 1 und 100 %")
            if row["k"] == "g":
                if not row["n"]:
                    raise ValueError("Name fehlt")
                start = seasonal.parse_day(row["v"]) if row["v"] else None
                end = seasonal.parse_day(row["b"]) if row["b"] else None
                if (start is None) != (end is None):
                    raise ValueError("Beginn und Ende angeben oder beide leer lassen")
                if start:
                    row |= {"v": seasonal.format_day(start), "b": seasonal.format_day(end)}
                groups.append(strat.Group(row["n"], weight, row["p"], start, end))
                continue
            position_no += 1
            start, end = seasonal.parse_day(row["v"]), seasonal.parse_day(row["b"])
            if start == end:
                raise ValueError("Ein- und Ausstieg am selben Tag")
            if not row["w"]:
                raise ValueError("Wert fehlt")
            if seasonal.watch_for(row["w"], watches).currency is None:
                raise ValueError(f"Währung von „{row['w']}“ unbekannt")
            rules = parse_exits(row)
            guard = seasonal_guard.parse_mode(row["h"])
            cycle = seasonal_cycle.from_field(row["c"])
        except ValueError as exc:
            what = f"Strang „{row['n']}“" if row["k"] == "g" else f"Position {position_no}"
            errors.append(f"{what}: {exc}")
            continue
        row |= {"v": seasonal.format_day(start), "b": seasonal.format_day(end)}
        row["c"] = seasonal_cycle.to_field(cycle)
        legs.append(
            strat.Leg(row["w"], start, end, weight, row["p"], **rules, guard=guard, cycle=cycle)
        )
    if not errors:
        errors = strat.validate(groups, legs)
    return rows, groups, legs, errors


def tree(rows: list[dict]) -> list[dict]:
    """Zeilen → verschachtelte Knoten für den Editor (Kinder in Eingabereihenfolge)."""
    nodes = [dict(row, children=[]) for row in rows]
    by_name = {n["n"]: n for n in nodes if n["k"] == "g" and n["n"]}
    roots = []
    for n in nodes:
        parent = by_name.get(n["p"])
        (parent["children"] if parent is not None and parent is not n else roots).append(n)
    return roots


# ---------------------------------------------------------------------------- Jahresplan


def apply_position(query: str, position: int, values: dict[str, str]) -> str:
    """Strategie-Query mit geänderten Feldern der `position`-ten Position (gezählt wie in
    `parse_plan`: nur nicht leere Positionszeilen)."""
    params = QueryParams(query)
    lists = {f: params.getlist(f) for f in FIELDS}
    count = max(len(v) for v in lists.values())
    for f in FIELDS:
        lists[f] += [""] * (count - len(lists[f]))
    legacy = not params.getlist("k")
    seen = -1
    for i in range(count):
        row = {f: lists[f][i].strip() for f in FIELDS}
        kind = "p" if legacy else row["k"]
        if kind == "g" or not (row["w"] or row["v"] or row["b"] or row["a"]):
            continue
        seen += 1
        if seen == position:
            for f, value in values.items():
                lists[f][i] = value
            break
    else:
        raise ValueError(f"Position {position + 1} nicht gefunden")
    if legacy:
        lists["k"] = ["p"] * count
    pairs = [(f, lists[f][i]) for i in range(count) for f in FIELDS]
    pairs += [(k, v) for k, v in params.multi_items() if k not in FIELDS and k not in NOT_PLAN]
    return urlencode(pairs)


def _intervals(start: tuple[int, int] | None, end: tuple[int, int] | None) -> list[tuple[int, int]]:
    """Tage 0–364 im Referenzjahr 2001 als Intervalle [von, bis), Jahreswechsel geteilt."""
    if start is None or end is None:
        return [(0, YEAR_DAYS)]
    s = seasonal.on_year(start, 2001).timetuple().tm_yday - 1
    e = seasonal.on_year(end, 2001).timetuple().tm_yday
    return [(0, e), (s, YEAR_DAYS)] if end < start else [(s, e)]


def _fits(lane: list[tuple[int, int]], spans: list[tuple[int, int]]) -> bool:
    return all(b <= c or d <= a for a, b in spans for c, d in lane)


POS_H, HEAD_H, PAD, GAP = 44, 22, 6, 4


def plan_layout(groups: list[strat.Group], legs: list[strat.Leg], result) -> dict:
    """Kästen des Jahresplans: Stränge umschließen ihre Positionen, Ø-Rendite je Kasten.

    Kinder eines Strangs werden in Bahnen gelegt; was sich zeitlich nicht überschneidet, teilt
    sich eine Bahn (wie SDAX und Silber in einem Unterstrang).
    """
    eff = {g.name: g for g in strat.effective(groups)}
    colors: dict[str, str] = {}
    for leg in legs:
        colors.setdefault(leg.symbol, PALETTE[len(colors) % len(PALETTE)])
    leg_mean = {k: s.mean for k, s in enumerate(result.legs)}
    first_year = result.metrics.start.year
    # Jahre ohne Kurse: aufgefüllt (Ø angenommen) oder als Geld liegen gelassen
    leg_note = {
        k: strat.coverage_note(
            s.years_total, [y for y in s.missing_years if y not in s.filled_years], first_year
        )
        for k, s in enumerate(result.legs)
    }
    leg_filled = {k: strat.filled_note(s.filled_years) for k, s in enumerate(result.legs)}
    account_share = {strat.REST: 1.0}
    for name in sorted(eff, key=lambda n: strat.depth(eff, n)):
        g = eff[name]
        account_share[name] = account_share[g.parent] * g.weight

    def children(parent: str):
        out = [("g", g) for g in groups if g.parent == parent]
        out += [("p", (k, leg)) for k, leg in enumerate(legs) if leg.parent == parent]
        return out

    def spans(kind, obj):
        if kind == "g":
            g = eff[obj.name]
            return _intervals(g.start, g.end)
        return _intervals(obj[1].start, obj[1].end)

    def build(parent: str) -> tuple[int, list[dict]]:
        """Höhe und Elemente (Top relativ) der Kinder von `parent`."""
        kids = sorted(children(parent), key=lambda c: spans(*c)[-1][0] if c[0] == "p" else -1)
        lanes: list[dict] = []  # {"spans": [...], "items": [(kind, obj, height, items)]}
        for kind, obj in kids:
            if kind == "g":
                inner_h, inner = build(obj.name)
                h = HEAD_H + max(inner_h, POS_H) + 2 * PAD
                content = inner
            else:
                h, content = POS_H, []
            sp = spans(kind, obj)
            lane = next((ln for ln in lanes if _fits(ln["spans"], sp)), None)
            if lane is None:
                lane = {"spans": [], "items": []}
                lanes.append(lane)
            lane["spans"] += sp
            lane["items"].append((kind, obj, h, content))
        items, top = [], 0
        for lane in lanes:
            lane_h = max(h for _, _, h, _ in lane["items"])
            for kind, obj, _h, content in lane["items"]:
                for a, b in spans(kind, obj):
                    left, width = a / YEAR_DAYS * 100, (b - a) / YEAR_DAYS * 100
                    if kind == "p":
                        k, leg = obj
                        of_account = account_share[leg.parent] * leg.weight * 100
                        items.append({
                            "kind": "p", "k": k, "top": top, "height": POS_H - GAP, "left": left,
                            "width": width, "label": leg.symbol, "mean": num(leg_mean[k]),
                            "exits": exit_tags(leg),
                            "share": leg.weight * 100, "color": colors[leg.symbol],
                            "note": leg_note[k], "filled": leg_filled[k],
                            "title": f"{strat.label(eff, leg)}: {leg.weight * 100:.1f} % des "
                            f"übergeordneten Strangs, {of_account:.1f} % des Kontos"
                            + (f"; Ø-Rendite aus Jahren mit Kursen: {leg_mean[k]:.2f} %"
                               if leg_filled[k] else ""),
                        })  # fmt: skip
                    else:
                        g = eff[obj.name]
                        s = result.groups[g.name]
                        items.append({
                            "kind": "g", "top": top, "height": _h - GAP, "left": left,
                            "width": width, "label": g.name, "mean": num(s.mean),
                            "share": account_share[g.name] * 100,
                            "note": strat.coverage_note(s.total, s.missing_years, first_year),
                            "filled": strat.filled_note(s.filled_years),
                            "title": f"Strang {g.name}: {g.weight * 100:.1f} % des übergeordneten "
                            f"Strangs, {account_share[g.name] * 100:.1f} % des Kontos",
                        })  # fmt: skip
                if kind == "g":
                    for it in content:
                        items.append(it | {"top": it["top"] + top + HEAD_H + PAD})
            top += lane_h
        return top, items

    height, items = build(strat.REST)
    months = ["Jan", "Feb", "Mär", "Apr", "Mai", "Jun", "Jul", "Aug", "Sep", "Okt", "Nov", "Dez"]
    month_starts = [
        (seasonal.on_year((m, 1), 2001).timetuple().tm_yday - 1) / YEAR_DAYS * 100
        for m in range(1, 13)
    ]
    return {
        "height": height,
        "items": items,
        "months": list(zip(months, month_starts, strict=True)),
        "total_mean": num(result.groups[strat.REST].mean),
        "total_note": strat.coverage_note(
            result.groups[strat.REST].total, result.groups[strat.REST].missing_years, first_year
        ),
        "total_filled": strat.filled_note(result.groups[strat.REST].filled_years),
    }
