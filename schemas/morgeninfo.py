"""
Pydantic-Datenmodelle für LUKB-Morgeninfo (Phase 1: PDF-Import & JSON-Export).
"""

from __future__ import annotations

from typing import Literal, Optional
from pydantic import BaseModel, Field


class ImportSourceMetadata(BaseModel):
    """Herkunfts- und Zeitstempel-Metadaten eines importierten Morgeninfo-PDFs."""

    filename: str = Field(..., description="Ursprünglicher Dateiname des PDFs")
    sha256: str = Field(..., description="SHA-256-Hash des PDF-Binärinhalts")
    page_count: int = Field(..., ge=1, description="Anzahl Seiten im Quell-PDF")
    publication_date: str = Field(..., description="Ausgabedatum im ISO-Format (YYYY-MM-DD)")
    pdf_created_at: str = Field(default="", description="PDF-Erstellungszeitstempel (ISO-8601)")
    imported_at: str = Field(..., description="Import-Zeitstempel (ISO-8601)")


class CompanyCommentBlock(BaseModel):
    """Einzelner Unternehmens- bzw. Anlageinstrument-Block aus Teil 2."""

    id: str = Field(..., description="Stabile Block-ID innerhalb des Dokuments")
    order: int = Field(..., ge=1, description="Reihenfolge im Dokument")
    company_name: str = Field(default="", description="Unternehmens- oder Fondsname")
    isin: str = Field(default="", description="ISIN des Instruments (auch als künftige Logo-ID)")
    rating: str = Field(default="", description="LUKB Anlagequalität (z. B. gut, favorisiert)")
    price: str = Field(default="", description="Aktueller Kurs inkl. Währung")
    headline: str = Field(default="", description="Überschrift des Kommentars")
    author: str = Field(default="", description="Autor des Kommentars (falls am Ende des Fazits in Klammern angegeben)")
    paragraphs: list[str] = Field(default_factory=list, description="Bereinigte Textabsätze")
    full_text: str = Field(default="", description="Gesamter bereinigter Kommentartext")
    logo_asset: Optional[str] = Field(
        default=None,
        description="Relativer Pfad/Dateiname eines gemappten Logos aus assets/logos/<ISIN>.*",
    )
    publication_date: str = Field(
        default="",
        description="Erscheinungsdatum des Artikels (gesetzt bei gefilterten/zusammengesetzten PDFs)",
    )
    source_doc_id: str = Field(
        default="",
        exclude=True,
        description="Optionale Quell-Dokument-ID (nur zur Laufzeit bei gefilterten Ansichten)",
    )
    source_pages: list[int] = Field(default_factory=list, description="Quellseiten (1-basiert)")


class MacroNewsBlock(BaseModel):
    """Einzelner Konjunktur- oder Politik-Kommentar aus Teil 3 (pro News-Spalte)."""

    id: str = Field(..., description="Stabile Block-ID innerhalb des Dokuments")
    order: int = Field(..., ge=1, description="Reihenfolge im Dokument")
    column: Literal["left", "right"] = Field(..., description="Spaltenposition im PDF-Layout")
    headline: str = Field(default="", description="Überschrift des News-Beitrags")
    author: str = Field(default="", description="Autor des Beitrags (falls am Ende des Fazits in Klammern angegeben)")
    paragraphs: list[str] = Field(default_factory=list, description="Bereinigte Textabsätze")
    full_text: str = Field(default="", description="Gesamter bereinigter Kommentartext")
    figure_captions: list[str] = Field(default_factory=list, description="Herausgefilterte Abbildungslegenden")
    figure_assets: list[str] = Field(
        default_factory=list,
        description="Relative Pfade extrahierter Teil-3-Charts aus assets/macro_charts/",
    )
    publication_date: str = Field(
        default="",
        description="Erscheinungsdatum des Artikels (gesetzt bei gefilterten/zusammengesetzten PDFs)",
    )
    source_doc_id: str = Field(
        default="",
        exclude=True,
        description="Optionale Quell-Dokument-ID (nur zur Laufzeit bei gefilterten Ansichten)",
    )
    source_pages: list[int] = Field(default_factory=list, description="Quellseiten (1-basiert)")


class MarketTableRow(BaseModel):
    """Einzelne Zeile einer Marktdaten-Tabelle auf Seite 1."""

    instrument: str = Field(..., description="Name des Index, Zinssatzes, Währungspaars oder Rohstoffs")
    value: str = Field(default="", description="Aktueller Stand / Schlusskurs")
    change_1d: str = Field(default="", description="Veränderung Vortag")
    change_ytd: str = Field(default="", description="Veränderung YTD")


class MarketTableBlock(BaseModel):
    """Marktdaten-Tabelle aus Teil 1 (Seite 1 des Morgeninfo-PDFs)."""

    id: str = Field(..., description="Stabile Tabellen-ID (z. B. market_01)")
    order: int = Field(..., ge=1, description="Reihenfolge auf Seite 1")
    title: str = Field(..., description="Kategorie-Überschrift (z. B. Aktienmärkte, Devisen)")
    value_label: str = Field(default="Aktuell", description="Spaltenüberschrift für den Stand/Kurs")
    change_1d_label: str = Field(default="Vortag", description="Spaltenüberschrift für 1T-Veränderung")
    change_ytd_label: str = Field(default="YTD", description="Spaltenüberschrift für YTD-Veränderung")
    rows: list[MarketTableRow] = Field(default_factory=list)


class MorgeninfoDocument(BaseModel):
    """Gesamtdokument eines importierten LUKB-Morgeninfo."""

    schema_version: str = Field(default="1.0")
    id: str = Field(..., description="Eindeutige Dokument-ID (<publication_date>_<sha256[:8]>)")
    source: ImportSourceMetadata
    part1_market_tables: list[MarketTableBlock] = Field(default_factory=list)
    part2_companies: list[CompanyCommentBlock] = Field(default_factory=list)
    part3_macro_news: list[MacroNewsBlock] = Field(default_factory=list)
