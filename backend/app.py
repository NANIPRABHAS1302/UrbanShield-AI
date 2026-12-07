"""FastAPI entry point for UrbanShield AI."""

from __future__ import annotations

import logging
import os
from datetime import datetime
from pathlib import Path
from typing import Literal, Optional

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

from .safety_engine import SafetyEngine
from .profile_manager import ProfileManager
from .guardian_manager import GuardianManager
from .checkin_system import SafetyCommandCenter
from .core.config import settings
from .core.providers import get_provider_status
from .core.india_service import IndiaPlaceService
from .services import (
    ArchitectureTelemetryService,
    FleetRouterService,
    GuardianCircleService,
)

# Structured Logging Setup
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[logging.StreamHandler()]
)
logger = logging.getLogger("urbanshield")

PROJECT_ROOT = Path(__file__).resolve().parents[1]
FRONTEND_DIR = PROJECT_ROOT / "frontend"
ASSETS_DIR = PROJECT_ROOT / "assets"

ALLOWED_CORS_ORIGINS = list(settings.cors_origins)
ALLOW_CREDENTIALS = settings.allow_credentials

app = FastAPI(
    title="UrbanShield AI",
    version="2.0.0-alpha",
    description="All-India Environmental Safety Risk Index & Urban Mobility Intelligence Platform.",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_CORS_ORIGINS,
    allow_credentials=ALLOW_CREDENTIALS,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization", "Accept"],
)

@app.middleware("http")
async def log_and_handle_errors(request: Request, call_next):
    logger.info(f"Incoming: {request.method} {request.url.path}")
    try:
        response = await call_next(request)
        logger.info(f"Outgoing status: {response.status_code}")
        return response
    except Exception as exc:
        logger.error(f"Error handling request: {exc}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content={"detail": "An internal safety engine error occurred."}
        )

engine = SafetyEngine()
profile_mgr = ProfileManager(engine.store)
guardian_mgr = GuardianManager(engine.store)
command_center = SafetyCommandCenter(engine.store)
india_service = IndiaPlaceService()
circle_service = GuardianCircleService(engine.store)
fleet_router = FleetRouterService(
    store=engine.store,
    graph_analyzer=engine.gnn,
    time_analyzer=engine.time_analyzer,
    weather_service=india_service.weather_service,
)
architecture_telemetry = ArchitectureTelemetryService(
    engine=engine,
    india_service=india_service,
    circle_service=circle_service,
    assets_dir=ASSETS_DIR,
)


class RouteAnalysisRequest(BaseModel):
    start_zone: str = Field(default="central_station", min_length=1, max_length=64)
    end_zone: str = Field(default="tech_park", min_length=1, max_length=64)
    departure_time: Optional[datetime] = None
    women_mode: bool = False
    route_preference: Literal["safest", "balanced", "fastest"] = "safest"
    user_lat: Optional[float] = Field(default=None, ge=-90.0, le=90.0)
    user_lng: Optional[float] = Field(default=None, ge=-180.0, le=180.0)


class IncidentRequest(BaseModel):
    zone_id: str = Field(..., min_length=1, max_length=64)
    incident_type: str = Field(default="suspicious_activity", min_length=1, max_length=64)
    description: str = Field(default="", max_length=1000)
    severity: Literal["low", "medium", "high", "critical"] = "medium"

    @field_validator("zone_id", "incident_type", "description", mode="before")
    @classmethod
    def _strip_text(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value


class SOSRequest(BaseModel):
    zone_id: str = Field(..., min_length=1, max_length=64)
    user_name: str = Field(default="UrbanShield User", min_length=1, max_length=120)
    message: str = Field(default="", max_length=1000)
    lat: Optional[float] = Field(default=None, ge=-90.0, le=90.0)
    lng: Optional[float] = Field(default=None, ge=-180.0, le=180.0)
    risk_level: Literal["LOW", "MODERATE", "HIGH", "CRITICAL", "UNKNOWN"] = "UNKNOWN"
    women_mode: bool = False
    sos_category: Optional[str] = Field(default="unsafe_area", max_length=64)

    @field_validator("lat", "lng", mode="before")
    @classmethod
    def _empty_coord_to_none(cls, value: object) -> object:
        if value == "" or value is None:
            return None
        return value

    @field_validator("risk_level", mode="before")
    @classmethod
    def _upper_risk_level(cls, value: object) -> object:
        return value.strip().upper() if isinstance(value, str) else value


class ContactRequest(BaseModel):
    id: str = Field(..., min_length=1, max_length=64)
    name: str = Field(..., min_length=1, max_length=120)
    phone: str = Field(..., min_length=3, max_length=32)
    type: str = Field(default="emergency", min_length=1, max_length=32)
    priority: int = Field(default=2, ge=1, le=5)


class ProfileRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    email: str = Field(..., min_length=3, max_length=254)
    phone: str = Field(..., min_length=7, max_length=32)
    gender: str = Field(default="prefer_not_to_say", max_length=32)
    home_location: str = Field(default="", max_length=200)
    work_location: str = Field(default="", max_length=200)
    blood_group: str = Field(default="", max_length=8)


class GuardianRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    relationship: str = Field(default="Other", max_length=64)
    phone: str = Field(..., min_length=7, max_length=32)


class CircleMemberRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    relationship: str = Field(default="Family", max_length=64)
    phone: str = Field(..., min_length=7, max_length=32)
    consent_granted: bool = False
    share_ttl: Literal["1h", "4h", "8h"] = "4h"


class CirclePingRequest(BaseModel):
    member_id: str = Field(..., min_length=1, max_length=64)
    lat: float = Field(..., ge=-90.0, le=90.0)
    lng: float = Field(..., ge=-180.0, le=180.0)
    share_ttl: Optional[Literal["1h", "4h", "8h"]] = None
    accuracy_m: Optional[float] = Field(default=None, ge=0.0, le=50000.0)


class CoordinatePoint(BaseModel):
    lat: float = Field(..., ge=-90.0, le=90.0)
    lng: float = Field(..., ge=-180.0, le=180.0)


class DeviationCheckRequest(BaseModel):
    lat: float = Field(..., ge=-90.0, le=90.0)
    lng: float = Field(..., ge=-180.0, le=180.0)
    route_points: list[CoordinatePoint] = Field(..., min_length=1, max_length=500)
    threshold_m: float = Field(default=300.0, gt=0.0, le=50000.0)
    geofence_center: Optional[CoordinatePoint] = None
    geofence_radius_m: Optional[float] = Field(default=None, gt=0.0, le=100000.0)
    member_id: Optional[str] = Field(default=None, max_length=64)


class FleetRouteRequest(BaseModel):
    start_zone: str = Field(default="central_station", min_length=1, max_length=64)
    end_zone: str = Field(default="tech_park", min_length=1, max_length=64)
    vehicle_profile: Literal[
        "commuter", "ambulance", "school_bus", "delivery_2w", "patrol"
    ] = "commuter"
    departure_time: Optional[datetime] = None
    women_mode: bool = False


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "UrbanShield AI"}


@app.get("/api/zones")
def zones() -> dict[str, object]:
    return {"zones": engine.zones(), "options": engine.zone_options()}


@app.get("/api/dashboard")
def dashboard() -> dict[str, object]:
    return engine.dashboard()


@app.get("/api/danger-zones")
def danger_zones(departure_time: Optional[datetime] = None) -> dict[str, object]:
    return {"danger_zones": engine.danger_zones(departure_time)}


@app.post("/api/analyze-route")
def analyze_route(payload: RouteAnalysisRequest) -> dict[str, object]:
    try:
        return engine.analyze_route(
            start_zone=payload.start_zone,
            end_zone=payload.end_zone,
            departure_time=payload.departure_time,
            women_mode=payload.women_mode,
            route_preference=payload.route_preference,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/incidents")
def incidents() -> dict[str, object]:
    return {"incidents": engine.incidents.list_incidents()}


@app.post("/api/incidents")
def report_incident(payload: IncidentRequest) -> dict[str, object]:
    try:
        return {"incident": engine.report_incident(payload.model_dump())}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/sos")
def sos_events() -> dict[str, object]:
    return {"events": engine.sos.recent_events()}


@app.post("/api/sos")
def trigger_sos(payload: SOSRequest) -> dict[str, object]:
    try:
        return {"sos_event": engine.trigger_sos(payload.model_dump())}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/guardian")
def get_guardian_status() -> dict[str, object]:
    contacts = engine.store.read_json("emergency_contacts.json", default=[])
    return {
        "guardian_sharing_enabled": True,
        "active_trip": {
            "start_zone": "central_station",
            "end_zone": "tech_park",
            "status": "active"
        },
        "emergency_contacts": contacts
    }


@app.get("/api/routes")
def get_routes() -> dict[str, object]:
    return engine.store.read_json("routes.json", default={"edges": []})


@app.post("/api/guardian/contacts")
def add_guardian_contact(payload: ContactRequest) -> dict[str, object]:
    contacts = engine.store.read_json("emergency_contacts.json", default=[])
    for c in contacts:
        if c.get("id") == payload.id:
            raise HTTPException(status_code=400, detail="Contact with this ID already exists.")
    
    new_contact = payload.model_dump()
    contacts.append(new_contact)
    engine.store.write_json("emergency_contacts.json", contacts)
    return {"status": "success", "contact": new_contact}


@app.delete("/api/guardian/contacts/{contact_id}")
def delete_guardian_contact(contact_id: str) -> dict[str, object]:
    contacts = engine.store.read_json("emergency_contacts.json", default=[])
    filtered = [c for c in contacts if c.get("id") != contact_id]
    if len(filtered) == len(contacts):
        raise HTTPException(status_code=404, detail="Contact not found.")
    
    engine.store.write_json("emergency_contacts.json", filtered)
    return {"status": "success", "message": "Contact deleted successfully."}


@app.get("/api/safety-trends")
def get_safety_trends() -> dict[str, object]:
    zones = engine.zones()
    cctv = engine.store.read_json("simulated/mock_cctv_feed.json", default={})
    time_weights = engine.store.read_json("time_risk_weights.json", default={})
    trends = []
    for zone in zones:
        zone_id = zone["id"]
        camera = cctv.get(zone_id, {})
        trends.append({
            "zone_id": zone_id,
            "zone_name": zone["name"],
            "base_risk": round(zone.get("crime_index", 0.3) * 0.6 + (1 - zone.get("lighting_score", 0.7)) * 0.4, 2),
            "cctv_coverage": zone.get("cctv_coverage", 0.5),
            "police_eta_min": zone.get("police_eta_min", 10),
            "anomaly_score": camera.get("anomaly_score", 0.2)
        })
    return {
        "trends": trends,
        "time_weights": time_weights
    }


# --- Profile Endpoints ---

@app.get("/api/profile")
def get_profile() -> dict[str, object]:
    return {"profile": profile_mgr.get_profile()}


@app.post("/api/profile")
def save_profile(payload: ProfileRequest) -> dict[str, object]:
    try:
        return {"profile": profile_mgr.save_profile(payload.model_dump())}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# --- Guardian Endpoints (new system) ---

@app.get("/api/guardians")
def list_guardians() -> dict[str, object]:
    return {"guardians": guardian_mgr.list_guardians(), "max": 5}


@app.post("/api/guardians")
def add_guardian(payload: GuardianRequest) -> dict[str, object]:
    try:
        return {"guardian": guardian_mgr.add_guardian(payload.model_dump())}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.delete("/api/guardians/{guardian_id}")
def remove_guardian(guardian_id: str) -> dict[str, object]:
    if not guardian_mgr.delete_guardian(guardian_id):
        raise HTTPException(status_code=404, detail="Guardian not found.")
    return {"status": "success", "message": "Guardian removed."}


# --- Command Center ---

@app.get("/api/command-center")
def get_command_center() -> dict[str, object]:
    return {"status": command_center.get_status()}


# --- Mobility Services ---

@app.get("/api/mobility")
def get_mobility() -> dict[str, object]:
    metro = engine.store.read_json("metro_stations.json", default={"stations": []})
    bus = engine.store.read_json("bus_stops.json", default={"stops": []})
    cab = engine.store.read_json("cab_services.json", default={"zones": {}})
    return {
        "metro_stations": metro.get("stations", []),
        "bus_stops": bus.get("stops", []),
        "cab_services": cab.get("zones", {}),
    }


# --- Emergency Services ---

@app.get("/api/emergency-services")
def get_emergency_services() -> dict[str, object]:
    police = engine.store.read_json("police_stations.json", default={"stations": []})
    hospitals = engine.store.read_json("hospitals.json", default={"hospitals": []})
    return {
        "police_stations": police.get("stations", []),
        "hospitals": hospitals.get("hospitals", []),
        "helplines": {
            "police": "100",
            "emergency": "112",
            "women_helpline": "1091",
            "ambulance": "108",
            "fire": "101",
            "child_helpline": "1098",
        },
    }


# --- System Providers & All-India Environmental Safety Endpoints ---

@app.get("/api/system/providers")
def system_providers() -> dict[str, object]:
    return get_provider_status()


@app.get("/api/system/architecture")
def system_architecture() -> dict[str, object]:
    return architecture_telemetry.snapshot(app)


# --- Guardian Circle & Consent Endpoints (v3) ---

@app.get("/api/circle/members")
def list_circle_members() -> dict[str, object]:
    return circle_service.list_members()


@app.post("/api/circle/members")
def add_circle_member(payload: CircleMemberRequest) -> dict[str, object]:
    try:
        member = circle_service.add_member(payload.model_dump())
        return {"member": member, "max_members": 5}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/circle/ping")
def record_circle_ping(payload: CirclePingRequest) -> dict[str, object]:
    try:
        return circle_service.record_ping(
            member_id=payload.member_id,
            lat=payload.lat,
            lng=payload.lng,
            share_ttl=payload.share_ttl,
            accuracy_m=payload.accuracy_m,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/circle/deviation-check")
def check_circle_deviation(payload: DeviationCheckRequest) -> dict[str, object]:
    try:
        return circle_service.check_deviation(
            lat=payload.lat,
            lng=payload.lng,
            route_points=[pt.model_dump() for pt in payload.route_points],
            threshold_m=payload.threshold_m,
            geofence_center=payload.geofence_center.model_dump()
            if payload.geofence_center is not None
            else None,
            geofence_radius_m=payload.geofence_radius_m,
            member_id=payload.member_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.delete("/api/circle/purge-expired")
def purge_circle_expired() -> dict[str, object]:
    return circle_service.purge_expired()


# --- Probabilistic Fleet Routing Endpoint (v3) ---

@app.post("/api/routes/fleet-analyze")
def fleet_analyze_route(payload: FleetRouteRequest) -> dict[str, object]:
    try:
        return fleet_router.analyze_fleet_route(
            start_zone=payload.start_zone,
            end_zone=payload.end_zone,
            vehicle_profile=payload.vehicle_profile,
            departure_time=payload.departure_time,
            women_mode=payload.women_mode,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/india/regions")
def india_regions() -> dict[str, object]:
    return india_service.list_regions()


@app.get("/api/india/places")
def india_places() -> dict[str, object]:
    return india_service.list_places()


@app.get("/api/india/places/{slug}/grid")
def india_place_grid(
    slug: str,
    hour: Optional[int] = Query(default=None, ge=0, le=23),
) -> dict[str, object]:
    try:
        return india_service.get_place_grid(slug=slug, hour=hour)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


# Static assets and frontend are mounted last so /api routes take precedence.
if ASSETS_DIR.exists():
    app.mount("/assets", StaticFiles(directory=str(ASSETS_DIR)), name="assets")
app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("backend.app:app", host="127.0.0.1", port=8000, reload=True)
