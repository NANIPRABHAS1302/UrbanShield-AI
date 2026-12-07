"""Central configuration loader for UrbanShield AI.

Loads optional environment variables from a local `.env` file (gitignored)
and process environment without ever exposing raw secret values in API outputs.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover
    load_dotenv = None

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = PROJECT_ROOT / "data"
RAW_DATA_DIR = DATA_DIR / "raw"
CACHE_DATA_DIR = DATA_DIR / "cache"
PROCESSED_DATA_DIR = DATA_DIR / "processed"
PLACES_DIR = PROCESSED_DATA_DIR / "places"

if load_dotenv is not None:
    env_path = PROJECT_ROOT / ".env"
    if env_path.exists():
        load_dotenv(dotenv_path=env_path, override=False)


def _clean_env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


@dataclass(frozen=True)
class Settings:
    """Immutable application settings resolved from environment variables."""

    cors_origins: tuple[str, ...]
    allow_credentials: bool
    host: str
    port: int
    log_level: str

    # Optional provider keys / URLs (never returned by APIs)
    mappls_api_key: str
    gemini_api_key: str
    twilio_account_sid: str
    twilio_auth_token: str
    overpass_url: str
    open_meteo_url: str
    weather_cache_ttl_sec: int


def load_settings() -> Settings:
    raw_origins = _clean_env(
        "URBANSHIELD_CORS_ORIGINS",
        "http://127.0.0.1:8000,http://localhost:8000",
    )
    origins = tuple(origin.strip() for origin in raw_origins.split(",") if origin.strip())
    allow_credentials = "*" not in origins

    return Settings(
        cors_origins=origins,
        allow_credentials=allow_credentials,
        host=_clean_env("URBANSHIELD_HOST", "127.0.0.1"),
        port=int(_clean_env("URBANSHIELD_PORT", "8000") or "8000"),
        log_level=_clean_env("URBANSHIELD_LOG_LEVEL", "INFO"),
        mappls_api_key=_clean_env("MAPPLS_API_KEY"),
        gemini_api_key=_clean_env("GEMINI_API_KEY"),
        twilio_account_sid=_clean_env("TWILIO_ACCOUNT_SID"),
        twilio_auth_token=_clean_env("TWILIO_AUTH_TOKEN"),
        overpass_url=_clean_env("OVERPASS_URL"),
        open_meteo_url=_clean_env(
            "OPEN_METEO_URL", "https://api.open-meteo.com/v1/forecast"
        ),
        weather_cache_ttl_sec=int(_clean_env("WEATHER_CACHE_TTL_SEC", "1800") or "1800"),
    )


settings = load_settings()
