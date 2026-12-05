"""
SQLAlchemy-Modell für die Zeitreihen-Tabelle `ts_db` (analog LUKB Article-Editor).
"""

from __future__ import annotations

from datetime import date
from sqlalchemy import Date, Float, Unicode
from sqlalchemy.orm import Mapped, mapped_column

from database.connection import Base


class TimeSeriesModel(Base):
    """
    Zeitreihen-Tabelle `ts_db` im Long-Format (ticker, date, name, value).
    `ticker` nimmt dabei auch ISIN-IDs auf (z. B. CH0126881561).
    Unterstützt DATE- und DATETIME-Spalten in MS SQL Server sowie SQLite für lokale Tests.
    """

    __tablename__ = "ts_db"

    ticker: Mapped[str] = mapped_column(Unicode(100), primary_key=True, index=True)
    date: Mapped[date] = mapped_column(Date, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(Unicode(255), nullable=False, default="")
    value: Mapped[float] = mapped_column(Float, nullable=True)
