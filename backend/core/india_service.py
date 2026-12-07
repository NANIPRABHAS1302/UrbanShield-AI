"""All-India navigation registry and onboarded H3 place grid service."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from ..ai_modules.risk_classifier import RiskClassifier, SIX_ZONE_BANDS
from .config import DATA_DIR, PLACES_DIR
from .weather import OPEN_METEO_ATTRIBUTION, WeatherCacheService


class IndiaPlaceService:
    """Serves All-India 28 States + 8 UTs index and onboarded H3 Resolution 8 place grids."""

    def __init__(
        self,
        data_dir: Path | None = None,
        places_dir: Path | None = None,
        weather_service: WeatherCacheService | None = None,
    ) -> None:
        self.data_dir = data_dir or DATA_DIR
        self.places_dir = places_dir or PLACES_DIR
        self.classifier = RiskClassifier()
        self.weather_service = weather_service or WeatherCacheService()

    def _load_json(self, path: Path, default: Any) -> Any:
        if not path.exists() or path.stat().st_size == 0:
            return default
        return json.loads(path.read_text(encoding="utf-8"))

    def list_regions(self) -> dict[str, Any]:
        regions_doc = self._load_json(self.data_dir / "india_regions.json", default={})
        places = self.list_places()["places"]
        places_by_state: dict[str, list[dict[str, Any]]] = {}
        for place in places:
            places_by_state.setdefault(place["state_iso"], []).append(
                {
                    "slug": place["slug"],
                    "name": place["name"],
                    "h3_cell_count": place["h3_cell_count"],
                }
            )

        enriched = []
        for region in regions_doc.get("regions", []):
            iso = region["iso_code"]
            onboarded = places_by_state.get(iso, [])
            enriched.append(
                {
                    **region,
                    "onboarded_places": onboarded,
                    "onboarded_count": len(onboarded),
                    "onboarding_command": (
                        f'python tools/onboard_place.py --name "<Place>" '
                        f'--state "{iso}" --bbox "<min_lat,min_lng,max_lat,max_lng>"'
                    ),
                }
            )

        states_count = sum(1 for r in enriched if r.get("type") == "state")
        uts_count = sum(1 for r in enriched if r.get("type") == "ut")

        return {
            "country": regions_doc.get("country", "India"),
            "erss_helpline": regions_doc.get("erss_helpline", {"number": "112"}),
            "disclaimer": regions_doc.get("disclaimer", ""),
            "counts": {
                "states": states_count,
                "union_territories": uts_count,
                "total": len(enriched),
            },
            "regions": enriched,
        }

    def list_places(self) -> dict[str, Any]:
        places: list[dict[str, Any]] = []
        if self.places_dir.exists():
            for file_path in sorted(self.places_dir.glob("*.json")):
                try:
                    doc = json.loads(file_path.read_text(encoding="utf-8"))
                except Exception:
                    continue
                places.append(
                    {
                        "slug": doc.get("slug", file_path.stem),
                        "name": doc.get("name", file_path.stem.title()),
                        "state_iso": doc.get("state_iso", ""),
                        "bbox": doc.get("bbox", []),
                        "center": doc.get("center", []),
                        "h3_resolution": doc.get("h3_resolution", 8),
                        "h3_cell_count": len(doc.get("cells", [])),
                        "generated_at": doc.get("generated_at"),
                        "lighting_source": doc.get("metadata", {}).get("lighting_source", "unobserved"),
                        "infrastructure_counts": {
                            key: len(val)
                            for key, val in (doc.get("infrastructure") or {}).items()
                        },
                    }
                )
        return {"count": len(places), "places": places}

    def get_place_grid(
        self,
        slug: str,
        hour: int | None = None,
        allow_live_weather: bool = True,
    ) -> dict[str, Any]:
        safe_slug = "".join(ch for ch in slug.lower() if ch.isalnum() or ch in {"-", "_"})
        path = self.places_dir / f"{safe_slug}.json"
        if not path.exists():
            raise FileNotFoundError(f"Onboarded place not found: {slug}")

        doc = json.loads(path.read_text(encoding="utf-8"))
        eval_hour = datetime.now().hour if hour is None else int(hour) % 24
        weights_cfg = self._load_json(self.data_dir / "safety_weights_config.json", default={})

        center = doc.get("center") or [12.9716, 77.5946]
        live_weather = self.weather_service.get_weather(
            center[0], center[1], allow_network=allow_live_weather
        )
        # Prefer live/cached weather if observed, otherwise fall back to onboarded cell snapshot
        place_weather = (
            live_weather
            if live_weather.get("source") in {"observed", "modelled"}
            else (doc.get("weather") or live_weather)
        )

        features: list[dict[str, Any]] = []
        zone_summary: dict[str, int] = {band["zone_code"]: 0 for band in SIX_ZONE_BANDS}

        for cell in doc.get("cells", []):
            scored = self.classifier.score_environmental_cell(
                cell=cell,
                hour=eval_hour,
                weather=place_weather,
                weights_config=weights_cfg,
            )
            zone_summary[scored["zone_code"]] = zone_summary.get(scored["zone_code"], 0) + 1
            features.append(
                {
                    "type": "Feature",
                    "id": cell["h3_index"],
                    "geometry": cell["geometry"],
                    "properties": {
                        "h3_index": cell["h3_index"],
                        "center": cell["center"],
                        "index_name": "Environmental Safety Risk Index",
                        "score": scored["score"],
                        "risk_level": scored["level"],
                        "zone_code": scored["zone_code"],
                        "zone_label": scored["zone_label"],
                        "zone_color": scored["zone_color"],
                        "confidence": scored["confidence"],
                        "hour": eval_hour,
                        "action": scored["zone_action"],
                        "factors": scored["factors"],
                    },
                }
            )

        return {
            "type": "FeatureCollection",
            "index_name": "Environmental Safety Risk Index",
            "disclaimer": (
                "Environmental Safety Risk Index reflects physical & civic infrastructure factors "
                "(lighting, emergency proximity, transit, road class, time-adjusted population density, "
                "and weather). It is not a crime prediction or per-area crime count."
            ),
            "place": {
                "slug": doc.get("slug", safe_slug),
                "name": doc.get("name"),
                "state_iso": doc.get("state_iso"),
                "bbox": doc.get("bbox"),
                "center": center,
                "h3_resolution": doc.get("h3_resolution", 8),
                "h3_cell_count": len(features),
                "generated_at": doc.get("generated_at"),
                "metadata": doc.get("metadata", {}),
            },
            "hour": eval_hour,
            "weather": place_weather,
            "six_zone_legend": list(SIX_ZONE_BANDS),
            "zone_summary": zone_summary,
            "attributions": [
                "Map & infrastructure data © OpenStreetMap contributors (ODbL) via Geofabrik",
                "Population density: WorldPop (CC BY 4.0)",
                OPEN_METEO_ATTRIBUTION,
            ],
            "infrastructure": doc.get("infrastructure", {}),
            "features": features,
        }
