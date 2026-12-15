"""Stellt das lokale Home-Assistant-Add-on zusammen (docs/home-assistant.md).

    python scripts/build_addon.py                                   → dist/ha-addon/seasonator
    python scripts/build_addon.py --ziel \\\\homeassistant.fritz.box\\addons   (Samba-Freigabe)

Inhalt: Dateien aus homeassistant/seasonator, eine Kopie von src/ und pyproject.toml, `VERSION`
und `vorbelegung.json` (Merkliste und gespeicherte Strategien aus `--db`, dazu Strategie-Links
aus `--links`, wie beim Zip in scripts/build.py). Die Vorbelegung gilt nur beim ersten Start mit
leerer Datenbank; sie ist persönlich und liegt nur lokal und im Add-on, nie im Repository.

Mit --ziel bekommt das Add-on nur bei geändertem Inhalt eine neue Version (Datum/Uhrzeit), damit
Home Assistant das Update erkennt; unverändert behält es seine Version und wird nicht kopiert.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import re
import shutil
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ADDON = ROOT / "homeassistant" / "seasonator"
NAME = "seasonator"
IGNORE = shutil.ignore_patterns("__pycache__", "*.pyc", "*.egg-info")
VERSION_RE = re.compile(r'^version: "(.*)"$', re.M)


def _package_build():
    """Vorbelegung wie beim Zip: `read_seed`, `read_links` aus scripts/build.py."""
    spec = importlib.util.spec_from_file_location("seasonator_build", ROOT / "scripts" / "build.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def make_seed(db: Path | None, links: Path | None) -> dict:
    """Merkliste und alle gespeicherten Strategien aus `db`, Links aus `links` (verfolgt)."""
    package = _package_build()
    seed = package.read_seed(db, True)
    linked = package.read_links(links)
    names = {item["name"] for item in linked}
    seed["strategien"] = [s for s in seed["strategien"] if s["name"] not in names] + linked
    return seed


def build(out: Path, version: str, seed: dict) -> None:
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(ADDON, out, ignore=IGNORE)
    shutil.copytree(ROOT / "src", out / "src", ignore=IGNORE)
    shutil.copy2(ROOT / "pyproject.toml", out / "pyproject.toml")
    (out / "VERSION").write_text(version + "\n", "utf-8", newline="\n")
    (out / "vorbelegung.json").write_text(
        json.dumps(seed, ensure_ascii=False, indent=2), "utf-8", newline="\n"
    )
    config = out / "config.yaml"
    text = VERSION_RE.sub(f'version: "{version}"', config.read_text("utf-8"))
    config.write_text(text, "utf-8", newline="\n")


def _retry(action, attempts: int = 5) -> None:
    """Samba meldet gelegentlich kurz „Pfad nicht gefunden“; dann kurz warten und neu versuchen."""
    for attempt in range(attempts):
        try:
            action()
            return
        except OSError:
            if attempt == attempts - 1:
                raise
            time.sleep(1 + attempt)


def copy_to_share(out: Path, target: Path) -> None:
    """Abgleich Datei für Datei statt Ordner löschen und neu anlegen (verträgt Samba besser)."""
    wanted = {p.relative_to(out) for p in out.rglob("*") if p.is_file()}
    for rel in sorted(wanted):
        dest = target / rel
        _retry(lambda dest=dest: dest.parent.mkdir(parents=True, exist_ok=True))
        _retry(lambda rel=rel, dest=dest: shutil.copy2(out / rel, dest))
    if target.exists():
        for stale in [p for p in target.rglob("*") if p.is_file()]:
            if stale.relative_to(target) not in wanted:
                _retry(stale.unlink)
    copied = sum(1 for p in target.rglob("*") if p.is_file())
    if copied != len(wanted):
        raise SystemExit(f"{target}: {copied} statt {len(wanted)} Dateien – erneut ausführen.")
    print(f"Kopiert nach {target} ({copied} Dateien)")


def installed_version(target: Path) -> str | None:
    """Version des Add-ons im Zielordner (None, wenn es dort noch fehlt)."""
    config = target / "config.yaml"
    if not config.is_file():
        return None
    match = VERSION_RE.search(config.read_text("utf-8"))
    return match.group(1) if match else None


def same_content(out: Path, target: Path) -> bool:
    """Gleiche Dateien mit gleichem Inhalt in beiden Ordnern?"""
    if not target.is_dir():
        return False
    ours = {p.relative_to(out) for p in out.rglob("*") if p.is_file()}
    theirs = {p.relative_to(target) for p in target.rglob("*") if p.is_file()}
    if ours != theirs:
        return False
    return all((out / rel).read_bytes() == (target / rel).read_bytes() for rel in ours)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--ziel", type=Path, help="addons-Ordner von Home Assistant (Samba)")
    parser.add_argument(
        "--db",
        type=Path,
        default=ROOT / "data" / "seasonator.db",
        help="Seasonator-Datenbank mit Merkliste und Strategien für die Vorbelegung",
    )
    parser.add_argument(
        "--links",
        type=Path,
        default=ROOT / "data" / "saison_strategien.txt",
        help="Strategie-Links (je Zeile einer) für die Vorbelegung",
    )
    args = parser.parse_args()
    if args.ziel and not args.ziel.is_dir():
        # z. B. „\homeassistant.fritz.box\addons“ (ein Backslash von der Shell verschluckt) wäre
        # sonst ein Ordner auf dem lokalen Laufwerk
        raise SystemExit(f"Zielordner {args.ziel} nicht erreichbar – Samba-Freigabe prüfen.")
    seed = make_seed(args.db, args.links)
    out = ROOT / "dist" / "ha-addon" / NAME
    target = args.ziel / NAME if args.ziel else None
    if target and (current := installed_version(target)):
        # Unverändert: Version behalten, damit Home Assistant kein Update anbietet
        build(out, current, seed)
        if same_content(out, target):
            print(f"Add-on {NAME} unverändert, bleibt bei Version {current}")
            return
    version = datetime.now().strftime("%Y.%m.%d.%H%M")
    build(out, version, seed)
    print(f"Add-on {NAME} {version} zusammengestellt: {out}")
    print(f"Vorbelegung: {len(seed['werte'])} eigene Werte, {len(seed['strategien'])} Strategien")
    if target:
        copy_to_share(out, target)


if __name__ == "__main__":
    main()
