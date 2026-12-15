"""Installation: Version, Datenordner, Übernahme alter Daten und Sicherung bei Updates.

- **Version:** im Add-on aus `SEASONATOR_VERSION`, im Zip aus `app/VERSION` (schreibt
  `scripts/build.py`); sonst „Entwicklung“.
- **Datenordner:** fest im Benutzerordner (`Dokumente/Seasonator`), unabhängig davon, wohin eine
  neue Version entpackt wird.
- **Übernahme:** Ist der Datenordner noch leer, werden Merkliste, Strategien und Kurse aus einem
  früheren Datenordner kopiert – der eigenständigen Version „Tradinator Saison“
  (`Dokumente/Tradinator Saison`) oder eines Tradinator (`--uebernehmen <ordner>`). Aus deren
  Datenbank kommen nur die beiden Saison-Tabellen; der alte Ordner bleibt unverändert.
- **Sicherung:** Startet eine andere Version als beim letzten Mal, wird die Datenbank vorher nach
  `sicherungen/` kopiert (die letzten `KEEP_BACKUPS` bleiben).
"""

from __future__ import annotations

import logging
import os
import shutil
import sqlite3
from datetime import datetime
from pathlib import Path

from seasonator.config import DB_NAME

log = logging.getLogger(__name__)

APP_DIR = Path(__file__).resolve().parent.parent  # im Paket: <ordner>/app
VERSION_FILE = "VERSION"
DEV_VERSION = "Entwicklung"
DATA_NAME = "Seasonator"
LAST_VERSION = "version.txt"  # im Datenordner: Version des letzten Starts
BACKUPS = "sicherungen"
KEEP_BACKUPS = 5

# Frühere Datenordner: eigenständige Saison-Version bzw. Tradinator
OLD_DATA_NAME = "Tradinator Saison"
OLD_DB_NAME = "tradinator.db"
TABLES = ("seasonal_strategy", "seasonal_watch")
PRICE_DIRS = ("yahoo", "fred")  # unter history/; mehr braucht Seasonator nicht


def read_version(app_dir: Path = APP_DIR) -> str:
    """`SEASONATOR_VERSION` (Add-on), sonst `app/VERSION` (Zip), sonst „Entwicklung“."""
    if env := os.getenv("SEASONATOR_VERSION"):
        return env.strip()
    path = app_dir / VERSION_FILE
    return path.read_text("utf-8").strip() if path.is_file() else DEV_VERSION


def documents(home: Path | None = None) -> Path:
    """Dokumente-Ordner; gibt es keinen, der Benutzerordner selbst."""
    home = home or Path.home()
    return home / "Documents" if (home / "Documents").is_dir() else home


def default_data_dir(home: Path | None = None) -> Path:
    return documents(home) / DATA_NAME


def old_data_dir(home: Path | None = None) -> Path:
    """Datenordner der eigenständigen Version „Tradinator Saison“."""
    return documents(home) / OLD_DATA_NAME


def adopt_old_data(old: Path | None, new: Path) -> bool:
    """Merkliste, Strategien und Kurse aus einem früheren Datenordner kopieren.

    Nur wenn `new` noch keine Datenbank hat und `old` eine `tradinator.db` enthält. Der alte
    Ordner bleibt unverändert. Übernommen werden Schema und Zeilen der Saison-Tabellen; fehlende
    Tabellen und Spalten ergänzt danach `create_db_engine`.
    """
    if old is None or not (old / OLD_DB_NAME).is_file() or old.resolve() == new.resolve():
        return False
    if (new / DB_NAME).exists():
        return False
    new.mkdir(parents=True, exist_ok=True)
    copied = _copy_tables(old / OLD_DB_NAME, new / DB_NAME)
    for name in PRICE_DIRS:
        source = old / "history" / name
        if source.is_dir():
            shutil.copytree(source, new / "history" / name, dirs_exist_ok=True)
    log.info("Daten aus %s übernommen: %s", old, ", ".join(f"{t} {n}" for t, n in copied.items()))
    return True


def _copy_tables(source: Path, target: Path) -> dict[str, int]:
    """Saison-Tabellen 1:1 (Schema und Zeilen) in eine neue Datenbank kopieren."""
    src = sqlite3.connect(f"file:{source.as_posix()}?mode=ro", uri=True)
    dst = sqlite3.connect(target)
    copied = {}
    try:
        for table in TABLES:
            row = src.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table,)
            ).fetchone()
            if row is None:
                continue
            dst.execute(row[0])
            rows = src.execute(f"SELECT * FROM {table}").fetchall()
            if rows:
                marks = ",".join("?" * len(rows[0]))
                dst.executemany(f"INSERT INTO {table} VALUES ({marks})", rows)
            copied[table] = len(rows)
        dst.commit()
    finally:
        dst.close()
        src.close()
    return copied


def backup_on_update(data_dir: Path, version: str, now: datetime | None = None) -> Path | None:
    """Vor dem ersten Start einer anderen Version die Datenbank sichern; liefert die Sicherung."""
    marker = data_dir / LAST_VERSION
    previous = marker.read_text("utf-8").strip() if marker.is_file() else None
    db = data_dir / DB_NAME
    backup = None
    if previous != version and db.is_file():
        stamp = (now or datetime.now()).strftime("%Y-%m-%d_%H%M")
        folder = data_dir / BACKUPS
        folder.mkdir(parents=True, exist_ok=True)
        backup = folder / f"seasonator_{stamp}_vor_{_safe(version)}.db"
        _copy_db(db, backup)
        for old in sorted(folder.glob("seasonator_*.db"))[:-KEEP_BACKUPS]:
            old.unlink()
        log.info("Datenbank gesichert: %s (vorher Version %s)", backup, previous or "unbekannt")
    data_dir.mkdir(parents=True, exist_ok=True)
    marker.write_text(version, "utf-8")
    return backup


def _copy_db(source: Path, target: Path) -> None:
    """Konsistente Kopie über die SQLite-Sicherung (auch mit offenem SQLite-Journal)."""
    src, dst = sqlite3.connect(source), sqlite3.connect(target)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()


def _safe(text: str) -> str:
    return "".join(c if c.isalnum() or c in ".-" else "_" for c in text)
