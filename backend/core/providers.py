"""Provider capability & active-mode registry for UrbanShield AI.

Reports whether each external capability is operating in `live_api`,
`open_fallback`, or `dry_run` mode without ever leaking raw secrets.
"""

from __future__ import annotations

from typing import Any, Literal

from .config import Settings, load_settings

ProviderMode = Literal["live_api", "open_fallback", "dry_run"]


def get_provider_status(cfg: Settings | None = None) -> dict[str, Any]:
    """Return non-secret active mode metadata for every configured provider."""
    active = cfg or load_settings()

    maps_mode: ProviderMode = "live_api" if active.mappls_api_key else "open_fallback"
    ai_mode: ProviderMode = "live_api" if active.gemini_api_key else "dry_run"
    sms_mode: ProviderMode = (
        "live_api"
        if (active.twilio_account_sid and active.twilio_auth_token)
        else "dry_run"
    )
    osm_mode: ProviderMode = "live_api" if active.overpass_url else "open_fallback"
    weather_mode: ProviderMode = "live_api" if active.open_meteo_url else "dry_run"

    providers: dict[str, dict[str, Any]] = {
        "maps_and_geocoding": {
            "provider": "Mappls" if maps_mode == "live_api" else "OpenStreetMap / Leaflet",
            "mode": maps_mode,
            "configured": bool(active.mappls_api_key),
            "attribution": "Map data © OpenStreetMap contributors",
        },
        "osm_geospatial": {
            "provider": "Custom Overpass" if osm_mode == "live_api" else "Geofabrik Local PBF Extract",
            "mode": osm_mode,
            "configured": bool(active.overpass_url),
            "attribution": "Geofabrik / OpenStreetMap contributors (ODbL)",
        },
        "weather": {
            "provider": "Open-Meteo",
            "mode": weather_mode,
            "configured": bool(active.open_meteo_url),
            "cache_ttl_sec": active.weather_cache_ttl_sec,
            "attribution": "Weather data by Open-Meteo.com",
        },
        "ai_assistant": {
            "provider": "Google Gemini" if ai_mode == "live_api" else "Deterministic Local Engine",
            "mode": ai_mode,
            "configured": bool(active.gemini_api_key),
        },
        "sos_dispatch": {
            "provider": "Twilio SMS" if sms_mode == "live_api" else "Simulated Local Dispatch",
            "mode": sms_mode,
            "configured": bool(active.twilio_account_sid and active.twilio_auth_token),
        },
    }

    return {
        "service": "UrbanShield AI",
        "providers": providers,
    }
