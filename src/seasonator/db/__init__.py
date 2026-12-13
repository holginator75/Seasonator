"""Datenbankzugriff (SQLite über SQLAlchemy)."""

from __future__ import annotations

from sqlalchemy import Engine, create_engine, inspect, text
from sqlalchemy.orm import Session, sessionmaker

from seasonator.config import Config
from seasonator.db.models import Base


def create_db_engine(config: Config) -> Engine:
    """Engine für die Datenbank im Datenordner; legt Verzeichnis und fehlende Tabellen an."""
    config.data_dir.mkdir(parents=True, exist_ok=True)
    # Hintergrund-Laden und Seitenaufrufe greifen gleichzeitig zu: länger auf die
    # Sperre warten statt nach 5 s mit „database is locked“ abzubrechen.
    engine = create_engine(config.database_url, connect_args={"timeout": 30})
    Base.metadata.create_all(engine)
    add_missing_columns(engine)
    return engine


def add_missing_columns(engine: Engine) -> None:
    """Einfache Migration: neue (nullable) Spalten bestehender Tabellen per ALTER TABLE anlegen.

    `create_all` legt nur fehlende Tabellen an. Für Umbenennungen oder Typänderungen reicht das
    nicht – dann Alembic einführen.
    """
    inspector = inspect(engine)
    with engine.begin() as con:
        for table in Base.metadata.sorted_tables:
            existing = {c["name"] for c in inspector.get_columns(table.name)}
            for column in table.columns:
                if column.name not in existing:
                    kind = column.type.compile(dialect=engine.dialect)
                    con.execute(text(f'ALTER TABLE {table.name} ADD COLUMN "{column.name}" {kind}'))


def session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(engine, expire_on_commit=False)
