"""Stellt Seasonator zum Weitergeben zusammen: Programm, Startskripte und Vorbelegung als Zip.

    python scripts/build.py                              → dist/Seasonator.zip
    python scripts/build.py --db pfad/seasonator.db --mit-strategien

Inhalt: das Paket `seasonator`, Startskripte für Windows/macOS/Linux und eine Vorbelegung
(`vorbelegung.json`) mit den eigenen Werten der Merkliste aus `--db` (Standard
data/seasonator.db, falls vorhanden). Gespeicherte Strategien nur mit `--mit-strategien` – sie
sind persönlich. Einzelne Strategien zusätzlich als Link der Seite „Strategie planen“ (mit
`gespeichert=<Name>`), je Zeile einer, in `--links` (Standard data/saison_strategien.txt, lokal,
nie im Repository); sie gelten als verfolgt. Kurse werden nicht mitgegeben; das Programm lädt
sie beim ersten Start selbst.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sqlite3
import stat
import zipfile
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit

ROOT = Path(__file__).resolve().parent.parent
PACKAGE = ROOT / "src" / "seasonator"
EXTRAS = ROOT / "standalone"
NAME = "Seasonator"

REQUIREMENTS = """\
fastapi>=0.110
uvicorn>=0.29
Jinja2>=3.1
pandas>=2.2
pyarrow>=16
requests>=2.31
SQLAlchemy>=2.0
python-dotenv>=1.0
"""
# Startdatei → (Name im Paket, Zeilenende, ausführbar)
LAUNCHERS = {
    "Seasonator starten.bat": ("Seasonator starten.bat", "\r\n", False),
    "starten.sh": ("starten.sh", "\n", True),
    "starten.command": ("Seasonator starten.command", "\n", True),
    "LIESMICH.txt": ("LIESMICH.txt", "\r\n", False),
}
EXECUTABLE = 0o755
NOT_PLAN = ("gespeichert", "uebernommen", "vorlage", "aus_link")  # wie seasonal_link.NOT_PLAN
LOCAL_ONLY = (".venv", "daten")  # entstehen erst beim Start, nie ins Zip


def read_seed(db: Path | None, with_strategies: bool) -> dict:
    """Eigene Werte (und auf Wunsch gespeicherte Strategien) aus einer Seasonator-Datenbank."""
    seed: dict = {"werte": [], "strategien": []}
    if db is None or not db.is_file():
        return seed
    con = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
    try:
        tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "seasonal_watch" in tables:
            seed["werte"] = [
                {"symbol": s, "name": n, "currency": c}
                for s, n, c in con.execute(
                    "SELECT symbol, name, currency FROM seasonal_watch ORDER BY symbol"
                )
            ]
        if with_strategies and "seasonal_strategy" in tables:
            seed["strategien"] = [
                {"name": n, "query": q, "verfolgt": bool(t)}
                for n, q, t in con.execute(
                    "SELECT name, query, tracked FROM seasonal_strategy ORDER BY name"
                )
            ]
    finally:
        con.close()
    return seed


def strategy_from_link(link: str) -> dict:
    """Link der Seite „Strategie planen“ → Eintrag der Vorbelegung (Name aus `gespeichert`)."""
    pairs = parse_qsl(urlsplit(link.strip()).query, keep_blank_values=True)
    name = next((v for k, v in pairs if k in ("gespeichert", "vorlage") and v), None)
    if not name:
        raise SystemExit(f"Link ohne Strategienamen (gespeichert=…): {link[:80]}…")
    query = urlencode([(k, v) for k, v in pairs if k not in NOT_PLAN])
    return {"name": name, "query": query, "verfolgt": True}


def read_links(path: Path | None) -> list[dict]:
    if path is None or not path.is_file():
        return []
    lines = path.read_text("utf-8").splitlines()
    return [strategy_from_link(line) for line in lines if line.strip() and "?" in line]


def _launcher_source(name: str) -> Path:
    # Die .command-Datei für macOS ist dasselbe Skript wie starten.sh
    return EXTRAS / ("starten.sh" if name == "starten.command" else name)


def build(out: Path, seed: dict, version: str | None = None) -> Path:
    """Programm in `out` (neu) anlegen; liefert den Pfad des Pakets (`out/app/seasonator`).

    Ersetzt nur `app/` und die Startdateien – `.venv` und `daten` eines Probelaufs bleiben.
    """
    if (out / "app").exists():
        shutil.rmtree(out / "app")
    package = out / "app" / "seasonator"
    shutil.copytree(PACKAGE, package, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    (out / "app" / "requirements.txt").write_text(REQUIREMENTS, "utf-8", newline="\n")
    version = version or datetime.now().strftime("%Y.%m.%d.%H%M")
    (out / "app" / "VERSION").write_text(version + "\n", "utf-8")
    (out / "app" / "vorbelegung.json").write_text(
        json.dumps(seed, ensure_ascii=False, indent=2), "utf-8"
    )
    for source, (name, newline, executable) in LAUNCHERS.items():
        text = _launcher_source(source).read_text("utf-8").replace("\r\n", "\n")
        target = out / name
        target.write_text(text.replace("\n", newline), "utf-8", newline="")
        if executable:
            target.chmod(target.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return package


def zip_dir(folder: Path, archive: Path) -> None:
    """Zip mit Ordner als Wurzel; Startskripte für macOS/Linux als ausführbar markiert."""
    executables = {name for name, _nl, x in LAUNCHERS.values() if x}
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(folder.rglob("*")):
            rel = path.relative_to(folder)
            if path.is_dir() or "__pycache__" in rel.parts or rel.parts[0] in LOCAL_ONLY:
                continue
            info = zipfile.ZipInfo.from_file(path, f"{folder.name}/{rel.as_posix()}")
            mode = EXECUTABLE if path.name in executables else 0o644
            info.external_attr = (stat.S_IFREG | mode) << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, path.read_bytes())


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--db",
        type=Path,
        default=ROOT / "data" / "seasonator.db",
        help="Seasonator-Datenbank mit den eigenen Werten der Merkliste",
    )
    parser.add_argument(
        "--mit-strategien", action="store_true", help="gespeicherte Strategien mitgeben"
    )
    parser.add_argument(
        "--links",
        type=Path,
        default=ROOT / "data" / "saison_strategien.txt",
        help="Strategie-Links (je Zeile einer) für die Vorbelegung",
    )
    parser.add_argument("--ziel", type=Path, default=ROOT / "dist")
    args = parser.parse_args()
    seed = read_seed(args.db, args.mit_strategien)
    linked = read_links(args.links)
    names = {item["name"] for item in linked}
    seed["strategien"] = [s for s in seed["strategien"] if s["name"] not in names] + linked
    folder = args.ziel / NAME
    build(folder, seed)
    archive = args.ziel / f"{NAME}.zip"
    zip_dir(folder, archive)
    version = (folder / "app" / "VERSION").read_text("utf-8").strip()
    print(f"{archive}  ({archive.stat().st_size / 1024:.0f} KB), Version {version}")
    print(f"Vorbelegung: {len(seed['werte'])} eigene Werte, {len(seed['strategien'])} Strategien")
    for item in seed["strategien"]:
        print(f"  Strategie „{item['name']}“{' (verfolgt)' if item['verfolgt'] else ''}")


if __name__ == "__main__":
    main()
