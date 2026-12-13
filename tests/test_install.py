"""Installation: Version, Datenordner, Sicherung, Übernahme alter Daten."""

import sqlite3
from datetime import datetime

from seasonator import install as inst


def _db(path, value: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as con:
        con.execute("CREATE TABLE IF NOT EXISTS t (v TEXT)")
        con.execute("INSERT INTO t VALUES (?)", (value,))
    con.close()


def _values(path) -> list[str]:
    con = sqlite3.connect(path)
    try:
        return [r[0] for r in con.execute("SELECT v FROM t")]
    finally:
        con.close()


def test_read_version(tmp_path):
    assert inst.read_version(tmp_path) == inst.DEV_VERSION
    (tmp_path / "VERSION").write_text("2026.12.01.1000\n")
    assert inst.read_version(tmp_path) == "2026.12.01.1000"


def test_default_data_dir_prefers_documents(tmp_path):
    assert inst.default_data_dir(tmp_path) == tmp_path / "Seasonator"
    (tmp_path / "Documents").mkdir()
    assert inst.default_data_dir(tmp_path) == tmp_path / "Documents" / "Seasonator"


def test_backup_only_when_version_changes(tmp_path):
    data = tmp_path / "daten"
    assert inst.backup_on_update(data, "1") is None  # erster Start ohne Datenbank
    _db(data / inst.DB_NAME, "Strategie A")
    assert inst.backup_on_update(data, "1") is None  # gleiche Version
    backup = inst.backup_on_update(data, "2", now=datetime(2026, 12, 1, 9, 30))
    assert backup.name == "seasonator_2026-12-01_0930_vor_2.db"
    assert _values(backup) == ["Strategie A"]
    assert (data / inst.LAST_VERSION).read_text() == "2"
    for day in range(2, 9):  # nur die letzten fünf Sicherungen bleiben
        inst.backup_on_update(data, f"v{day}", now=datetime(2026, 12, day))
    assert len(list((data / inst.BACKUPS).glob("*.db"))) == inst.KEEP_BACKUPS


def _old_db(path, strategies: list[str], extra_table: bool = True) -> None:
    """Datenbank wie im Tradinator: Saison-Tabellen plus fremde Tabellen."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as con:
        con.execute(
            "CREATE TABLE seasonal_strategy (id INTEGER PRIMARY KEY, name VARCHAR(120) UNIQUE, "
            "query TEXT, updated DATETIME, tracked BOOLEAN)"
        )
        con.executemany(
            "INSERT INTO seasonal_strategy (name, query, updated, tracked) VALUES (?, 'w=X', "
            "'2026-11-01 10:00:00', 1)",
            [(n,) for n in strategies],
        )
        if extra_table:
            con.execute("CREATE TABLE journal_trade (id INTEGER PRIMARY KEY)")
    con.close()


def test_default_old_data_dir(tmp_path):
    (tmp_path / "Documents").mkdir()
    assert inst.old_data_dir(tmp_path) == tmp_path / "Documents" / "Tradinator Saison"


def test_adopt_old_data_copies_only_season(tmp_path):
    old, new = tmp_path / "Tradinator Saison", tmp_path / "Seasonator"
    assert not inst.adopt_old_data(old, new)  # nichts da
    assert not inst.adopt_old_data(None, new)
    _old_db(old / inst.OLD_DB_NAME, ["Winter", "Gold"])
    for sub in ("yahoo", "fred", "earnings"):
        (old / "history" / sub).mkdir(parents=True)
        (old / "history" / sub / "X.parquet").write_bytes(b"x")
    assert inst.adopt_old_data(old, new)
    con = sqlite3.connect(new / inst.DB_NAME)
    try:
        tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        names = [r[0] for r in con.execute("SELECT name FROM seasonal_strategy ORDER BY name")]
    finally:
        con.close()
    assert tables == {"seasonal_strategy"} and names == ["Gold", "Winter"]
    assert (new / "history" / "yahoo" / "X.parquet").exists()
    assert (new / "history" / "fred" / "X.parquet").exists()
    assert not (new / "history" / "earnings").exists()
    assert (old / inst.OLD_DB_NAME).exists()  # alter Ordner bleibt unverändert
    # Hat Seasonator schon eine Datenbank, wird nichts überschrieben
    _old_db(tmp_path / "zweiter" / inst.OLD_DB_NAME, ["Anders"])
    assert not inst.adopt_old_data(tmp_path / "zweiter", new)


def test_adopted_database_opens_in_app(tmp_path):
    from seasonator.config import Config
    from seasonator.db import create_db_engine, session_factory
    from seasonator.db.models import SeasonalStrategy, SeasonalWatch

    old, new = tmp_path / "alt", tmp_path / "neu"
    _old_db(old / inst.OLD_DB_NAME, ["Winter"])
    assert inst.adopt_old_data(old, new)
    with session_factory(create_db_engine(Config(new)))() as s:
        assert [x.name for x in s.query(SeasonalStrategy)] == ["Winter"]
        assert s.query(SeasonalWatch).count() == 0  # fehlende Tabelle neu angelegt
