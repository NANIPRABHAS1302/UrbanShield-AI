"""Live System Architecture & Health Telemetry Service."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.routing import APIRoute

from ..core.config import PROJECT_ROOT
from ..core.india_service import IndiaPlaceService
from ..core.providers import get_provider_status
from ..safety_engine import SafetyEngine
from ..utils import now_utc_iso
from .fleet_router import FLEET_PROFILES
from .guardian_circle import GuardianCircleService


class ArchitectureTelemetryService:
    """Introspects live providers, spatial grids, services, and registered FastAPI routes."""

    def __init__(
        self,
        engine: SafetyEngine,
        india_service: IndiaPlaceService,
        circle_service: GuardianCircleService,
        assets_dir: Path | None = None,
    ) -> None:
        self.engine = engine
        self.india_service = india_service
        self.circle_service = circle_service
        self.assets_dir = assets_dir or (PROJECT_ROOT / "assets")

    def _collect_endpoints(self, app: FastAPI) -> list[dict[str, Any]]:
        endpoints: list[dict[str, Any]] = []
        for route in app.routes:
            if not isinstance(route, APIRoute):
                continue
            if not route.path.startswith("/api"):
                continue
            methods = sorted(m for m in (route.methods or set()) if m not in {"HEAD", "OPTIONS"})
            endpoints.append(
                {
                    "path": route.path,
                    "methods": methods,
                    "name": route.name,
                }
            )
        endpoints.sort(key=lambda item: (item["path"], ",".join(item["methods"])))
        return endpoints

    def snapshot(self, app: FastAPI) -> dict[str, Any]:
        """Return live node/layer telemetry for GET /api/system/architecture."""
        checked_at = now_utc_iso()
        provider_status = get_provider_status()
        providers = provider_status["providers"]

        regions_payload = self.india_service.list_regions()
        places_payload = self.india_service.list_places()
        places = places_payload.get("places", [])
        total_h3_cells = sum(int(place.get("h3_cell_count", 0)) for place in places)

        circle_summary = self.circle_service.list_members()
        legacy_zones_count = len(self.engine.zones())
        endpoints = self._collect_endpoints(app)

        svg_dir = self.assets_dir / "svg"
        svg_assets = (
            sorted(p.name for p in svg_dir.glob("*.svg")) if svg_dir.exists() else []
        )

        active_services = [
            {
                "name": "SafetyEngine",
                "module": "backend.safety_engine",
                "status": "operational",
                "detail": f"{legacy_zones_count} corridor zones loaded",
            },
            {
                "name": "IndiaPlaceService",
                "module": "backend.core.india_service",
                "status": "operational",
                "detail": f"{len(places)} onboarded places · {total_h3_cells} H3 Res-8 cells",
            },
            {
                "name": "WeatherCacheService",
                "module": "backend.core.weather",
                "status": "operational",
                "detail": f"Open-Meteo ({providers['weather']['mode']}, TTL {providers['weather']['cache_ttl_sec']}s)",
            },
            {
                "name": "GuardianCircleService",
                "module": "backend.services.guardian_circle",
                "status": "operational",
                "detail": f"{circle_summary['count']}/{circle_summary['max_members']} members · {len(circle_summary['active_pings'])} active pings",
            },
            {
                "name": "FleetRouterService",
                "module": "backend.services.fleet_router",
                "status": "operational",
                "detail": f"{len(FLEET_PROFILES)} vehicle profiles · P50/P90 probabilistic ETA",
            },
            {
                "name": "ArchitectureTelemetryService",
                "module": "backend.services.architecture_telemetry",
                "status": "operational",
                "detail": f"{len(endpoints)} registered API routes",
            },
        ]

        layers = [
            {
                "id": "client_ui",
                "name": "Client & Leaflet Geospatial UI",
                "status": "operational",
                "mode": providers["maps_and_geocoding"]["mode"],
                "summary": "All-India switcher, 6-zone H3 polygons, WCAG AA light/dark theme, opt-in GPS",
                "metrics": {
                    "map_provider": providers["maps_and_geocoding"]["provider"],
                    "svg_diagrams": len(svg_assets),
                },
            },
            {
                "id": "api_gateway",
                "name": "FastAPI Gateway & Provider Registry",
                "status": "operational",
                "mode": "live_api",
                "summary": "CORS-hardened REST API, Pydantic v2 validation, zero-secret provider registry",
                "metrics": {
                    "registered_endpoints": len(endpoints),
                    "providers_tracked": len(providers),
                },
            },
            {
                "id": "spatial_risk_engine",
                "name": "All-India H3 Grid & 6-Zone Environmental Index",
                "status": "operational",
                "mode": providers["osm_geospatial"]["mode"],
                "summary": "Contiguous Safe→Critical risk scoring with explicit observed/modelled/unobserved provenance",
                "metrics": {
                    "regions_indexed": regions_payload["counts"]["total"],
                    "onboarded_places": len(places),
                    "total_h3_cells": total_h3_cells,
                    "h3_resolution": 8,
                },
            },
            {
                "id": "mobility_guardian_services",
                "name": "Guardian Circle & Probabilistic Fleet Routing",
                "status": "operational",
                "mode": providers["sos_dispatch"]["mode"],
                "summary": "5-member consent-gated TTL pings, Haversine deviation alerts, and 5-profile P50/P90 ETAs",
                "metrics": {
                    "circle_members": circle_summary["count"],
                    "circle_capacity": circle_summary["max_members"],
                    "active_pings": len(circle_summary["active_pings"]),
                    "fleet_profiles": len(FLEET_PROFILES),
                },
            },
            {
                "id": "data_persistence",
                "name": "Open Datasets & JSON Persistence",
                "status": "operational",
                "mode": providers["weather"]["mode"],
                "summary": "OSM Geofabrik (ODbL), WorldPop 1km (CC BY 4.0), Open-Meteo TTL cache, atomic JSON store",
                "metrics": {
                    "corridor_zones": legacy_zones_count,
                    "weather_ttl_sec": providers["weather"]["cache_ttl_sec"],
                },
            },
        ]

        return {
            "service": "UrbanShield-National",
            "version": app.version,
            "status": "healthy",
            "checked_at": checked_at,
            "providers": providers,
            "spatial_coverage": {
                "regions": regions_payload["counts"],
                "onboarded_places_count": len(places),
                "total_h3_cells": total_h3_cells,
                "h3_resolution": 8,
                "places": [
                    {
                        "slug": p["slug"],
                        "name": p["name"],
                        "state_iso": p["state_iso"],
                        "h3_cell_count": p["h3_cell_count"],
                        "lighting_source": p["lighting_source"],
                    }
                    for p in places
                ],
            },
            "layers": layers,
            "active_services": active_services,
            "registered_endpoints_count": len(endpoints),
            "endpoints": endpoints,
            "svg_assets": svg_assets,
        }
