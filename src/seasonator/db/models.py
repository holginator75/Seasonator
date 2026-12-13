"""SQLAlchemy-Modelle: gespeicherte Strategien und eigene Werte der Merkliste."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class SeasonalStrategy(Base):
    """Gespeicherte saisonale Strategie: Positionen und Einstellungen als Query-String der Seite
    `/saison/strategie` (gleiches Format wie der Link, damit Speichern und Teilen übereinstimmen).
    """

    __tablename__ = "seasonal_strategy"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True)
    query: Mapped[str] = mapped_column(Text)
    updated: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # Käufe und Verkäufe unter „Anstehend“ ankündigen
    tracked: Mapped[bool | None] = mapped_column(Boolean, nullable=True)


class SeasonalWatch(Base):
    """Eigener Wert der Saison-Merkliste (zusätzlich zur festen Liste `seasonal.WATCHLIST`)."""

    __tablename__ = "seasonal_watch"

    id: Mapped[int] = mapped_column(primary_key=True)
    symbol: Mapped[str] = mapped_column(String(32), unique=True)  # Yahoo-Ticker
    name: Mapped[str] = mapped_column(String(120))
    currency: Mapped[str | None] = mapped_column(String(8))  # laut Yahoo; None = unbekannt
    added: Mapped[datetime] = mapped_column(DateTime(timezone=True))
