"""Open-Meteo weather client with local 30-minute TTL JSON cache."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import httpx

from .config import CACHE_DATA_DIR, load_settings

OPEN_METEO_ATTRIBUTION = "Weather data by Open-Meteo.com"


class WeatherCacheService:
    """Fetches and caches Open-Meteo current weather keyed by rounded lat/lng."""

    def __init__(self, cache_path: Path | None = None, ttl_sec: int | None = None) -> None:
        cfg = load_settings()
        self.cache_path = cache_path or (CACHE_DATA_DIR / "weather_cache.json")
        self.ttl_sec = ttl_sec if ttl_sec is not None else cfg.weather_cache_ttl_sec
        self.base_url = cfg.open_meteo_url

    def _key(self, lat: float, lng: float) -> str:
        return f"{round(float(lat), 2):.2f},{round(float(lng), 2):.2f}"

    def _read_cache(self) -> dict[str, Any]:
        if not self.cache_path.exists() or self.cache_path.stat().st_size == 0:
            return {}
        try:
            return json.loads(self.cache_path.read_text(encoding="utf-8"))
        except Exception:
            return {}

    def _write_cache(self, payload: dict[str, Any]) -> None:
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.cache_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        tmp.replace(self.cache_path)

    def get_weather(self, lat: float, lng: float, allow_network: bool = True) -> dict[str, Any]:
        """Return cached or freshly fetched Open-Meteo conditions with attribution."""
        key = self._key(lat, lng)
        now = time.time()
        cache = self._read_cache()
        entry = cache.get(key)

        if entry and (now - float(entry.get("fetched_at", 0))) < self.ttl_sec:
            return {
                **entry["data"],
                "cached": True,
                "attribution": OPEN_METEO_ATTRIBUTION,
            }

        if allow_network and self.base_url:
            try:
                with httpx.Client(timeout=10.0) as client:
                    resp = client.get(
                        self.base_url,
                        params={
                            "latitude": round(float(lat), 4),
                            "longitude": round(float(lng), 4),
                            "current": "temperature_2m,precipitation,rain,weather_code,is_day",
                        },
                    )
                    resp.raise_for_status()
                    current = resp.json().get("current", {})
                    data = {
                        "temperature_c": current.get("temperature_2m"),
                        "precipitation_mm": float(current.get("precipitation", 0.0) or 0.0),
                        "rain_mm": float(current.get("rain", 0.0) or 0.0),
                        "weather_code": int(current.get("weather_code", 0) or 0),
                        "is_day": bool(current.get("is_day", 1)),
                        "observed_time": current.get("time"),
                        "source": "observed",
                        "confidence": "high",
                    }
                    cache[key] = {"fetched_at": now, "data": data}
                    self._write_cache(cache)
                    return {
                        **data,
                        "cached": False,
                        "attribution": OPEN_METEO_ATTRIBUTION,
                    }
            except Exception:
                pass

        # Fallback to stale cache if present, else explicitly mark unobserved
        if entry and entry.get("data"):
            return {
                **entry["data"],
                "cached": True,
                "stale": True,
                "confidence": "medium",
                "attribution": OPEN_METEO_ATTRIBUTION,
            }

        return {
            "temperature_c": None,
            "precipitation_mm": 0.0,
            "rain_mm": 0.0,
            "weather_code": 0,
            "is_day": True,
            "source": "unobserved",
            "confidence": "low",
            "cached": False,
            "attribution": OPEN_METEO_ATTRIBUTION,
        }
