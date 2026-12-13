"""Konfiguration: nur der Datenordner (Kurse, Datenbank, Sicherungen) und das Log-Level.

Seasonator braucht keine Schlüssel: Kurse kommen von Yahoo, der Wechselkurs von FRED.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

DB_NAME = "seasonator.db"


@dataclass(frozen=True)
class Config:
    data_dir: Path
    log_level: str = "INFO"

    @property
    def db_path(self) -> Path:
        return self.data_dir / DB_NAME

    @property
    def database_url(self) -> str:
        return f"sqlite:///{self.db_path.as_posix()}"


def load_config() -> Config:
    """Aus Umgebungsvariablen bzw. `.env` (DATA_DIR, LOG_LEVEL)."""
    load_dotenv()
    return Config(
        data_dir=Path(os.getenv("DATA_DIR", "data")),
        log_level=os.getenv("LOG_LEVEL", "INFO").upper(),
    )
