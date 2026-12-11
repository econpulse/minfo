"""
Zentrale Konfiguration für LUKB-Morgeninfo.
Orientiert an den Pfad- und Typst-Konventionen von LUKB Article-Editor,
ohne Datenbank-Abhängigkeit (reine JSON-Persistenz in Phase 1).
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from urllib.parse import quote_plus
from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.getenv("MORGENINFO_DATA_DIR", str(BASE_DIR / "data"))).resolve()
IMPORTS_DIR = DATA_DIR / "imports"
ASSETS_DIR = Path(os.getenv("MORGENINFO_ASSETS_DIR", str(BASE_DIR / "assets"))).resolve()
LOGOS_DIR = ASSETS_DIR / "logos"
TEMPLATES_DIR = BASE_DIR / "templates"
WWW_DIR = BASE_DIR / "www"
FONTS_DIR = WWW_DIR / "fonts"


def _resolve_typst_cache_dir() -> Path:
    env_dir = os.getenv("TYPST_CACHE_DIR")
    if env_dir:
        return Path(env_dir).resolve()
    return (Path(tempfile.gettempdir()) / "lukb_morgeninfo_typst_cache").resolve()


TYPST_CACHE_DIR = _resolve_typst_cache_dir()
TIMESERIES_PARQUET_PATH = Path(
    os.getenv("MORGENINFO_TIMESERIES_PARQUET", str(BASE_DIR / "Zeitreihen.parquet"))
).resolve()
TIMESERIES_DIR = DATA_DIR / "timeseries"
UPLOADED_TIMESERIES_PARQUET_PATH = TIMESERIES_DIR / "Zeitreihen.parquet"
UPLOADED_TIMESERIES_META_PATH = TIMESERIES_DIR / "metadata.json"

for _dir in (
    DATA_DIR,
    IMPORTS_DIR,
    TIMESERIES_DIR,
    ASSETS_DIR,
    LOGOS_DIR,
    TEMPLATES_DIR,
    WWW_DIR,
    FONTS_DIR,
    TYPST_CACHE_DIR,
):
    _dir.mkdir(parents=True, exist_ok=True)


def build_database_url() -> tuple[str, str]:
    """
    Erzeugt die SQLAlchemy Connection-URL für die Zeitreihen-Datenbank (`ts_db`),
    analog zu LUKB Article-Editor:
      1. Explizite DATABASE_URL Umgebungsvariable
      2. MSSQL_* Umgebungsvariablen (Posit Connect Standard für MS SQL Server)
      3. Lokaler SQLite-Entwicklungs-Fallback (falls keine MSSQL-Konfiguration gesetzt ist)
    """
    explicit_url = os.getenv("DATABASE_URL", "").strip()
    if explicit_url:
        backend = "MSSQL (DATABASE_URL)" if "mssql" in explicit_url.lower() else "Custom DB"
        return explicit_url, backend

    mssql_server = os.getenv("MSSQL_SERVER", "").strip()
    if mssql_server:
        mssql_port = os.getenv("MSSQL_PORT", "1433").strip()
        mssql_db = os.getenv("MSSQL_DATABASE", "InvestmentOfficeCMS").strip()
        mssql_user = os.getenv("MSSQL_USER", "").strip()
        mssql_password = os.getenv("MSSQL_PASSWORD", "").strip()
        mssql_driver = os.getenv("MSSQL_DRIVER", "ODBC Driver 18 for SQL Server").strip()
        trust_cert = os.getenv("MSSQL_TRUST_SERVER_CERTIFICATE", "yes").strip()
        mssql_encrypt = os.getenv("MSSQL_ENCRYPT", "").strip()
        trusted_conn = os.getenv("MSSQL_TRUSTED_CONNECTION", "no").strip().lower() in (
            "yes",
            "true",
            "1",
        )

        host_part = f"{mssql_server}:{mssql_port}" if mssql_port else mssql_server
        query_params = [
            f"driver={quote_plus(mssql_driver)}",
            f"TrustServerCertificate={quote_plus(trust_cert)}",
        ]
        if mssql_encrypt:
            query_params.append(f"Encrypt={quote_plus(mssql_encrypt)}")

        if trusted_conn or not mssql_user:
            query_params.append("Trusted_Connection=yes")
            auth_part = ""
        else:
            auth_part = f"{quote_plus(mssql_user)}:{quote_plus(mssql_password)}@"

        query_str = "&".join(query_params)
        url = f"mssql+pyodbc://{auth_part}{host_part}/{quote_plus(mssql_db)}?{query_str}"
        return url, f"MS SQL Server ({mssql_server}/{mssql_db})"

    sqlite_rel = os.getenv("LOCAL_FALLBACK_SQLITE_PATH", "")
    if sqlite_rel.strip():
        sqlite_path = Path(sqlite_rel.strip())
        if not sqlite_path.is_absolute():
            sqlite_path = (BASE_DIR / sqlite_path).resolve()
    else:
        sqlite_path = (DATA_DIR / "local_timeseries.db").resolve()
    sqlite_path.parent.mkdir(parents=True, exist_ok=True)
    return f"sqlite:///{sqlite_path.as_posix()}", "SQLite (Dev-Fallback — MSSQL bereit)"


DATABASE_URL, DATABASE_BACKEND_LABEL = build_database_url()


def is_mssql_configured() -> bool:
    """Prüft, ob ein echter MS SQL Server konfiguriert ist (Produktion)."""
    explicit = os.getenv("DATABASE_URL", "").lower()
    if explicit:
        return "mssql" in explicit
    return bool(os.getenv("MSSQL_SERVER", "").strip())


def get_analyst_dashboard_password() -> str:
    """Passwort für den geschützten Tab «Analysten-Evaluation» (per Env-Var überschreibbar)."""
    return os.getenv("ANALYST_DASHBOARD_PASSWORD", "lukb-teamlead").strip()
