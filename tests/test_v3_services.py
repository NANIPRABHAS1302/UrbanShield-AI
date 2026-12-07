"""Verification suite for UrbanShield-National v3 services, telemetry, and visual assets."""

from __future__ import annotations

import json
import shutil
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend import app as app_module
from backend.data_store import JsonDataStore
from backend.services.fleet_router import FLEET_PROFILES, FleetRouterService
from backend.services.guardian_circle import GuardianCircleService

REPO_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = REPO_ROOT / "data"
SVG_DIR = REPO_ROOT / "assets" / "svg"
RESULTS_DIR = REPO_ROOT / "assets" / "results"


@pytest.fixture()
def isolated_v3_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    """Provide a FastAPI TestClient with isolated data/ and offline weather cache."""
    data_copy = tmp_path / "data"
    shutil.copytree(DATA_DIR, data_copy, ignore=shutil.ignore_patterns("raw", "cache"))
    store = JsonDataStore(data_dir=data_copy)
    store.seed()

    circle_svc = GuardianCircleService(store)
    monkeypatch.setattr(app_module, "circle_service", circle_svc)
    monkeypatch.setattr(app_module.architecture_telemetry, "circle_service", circle_svc)
    monkeypatch.setattr(app_module.india_service.weather_service, "base_url", "")
    monkeypatch.setattr(
        app_module.india_service.weather_service,
        "cache_path",
        tmp_path / "weather_cache.json",
    )
    fleet_svc = FleetRouterService(
        store=store,
        weather_service=app_module.india_service.weather_service,
    )
    monkeypatch.setattr(app_module, "fleet_router", fleet_svc)

    return TestClient(app_module.app)


def test_guardian_circle_consent_cap_and_ttl_purge(isolated_v3_client: TestClient) -> None:
    # 1. Explicit opt-in consent is mandatory
    rejected = isolated_v3_client.post(
        "/api/circle/members",
        json={
            "name": "Unconsented User",
            "relationship": "Friend",
            "phone": "+91 90000 00000",
            "consent_granted": False,
            "share_ttl": "4h",
        },
    )
    assert rejected.status_code == 400
    assert "consent" in rejected.json()["detail"].lower()

    # 2. Add 5 consented members up to the 5-member cap
    member_ids: list[str] = []
    ttls = ["1h", "4h", "8h", "1h", "4h"]
    for idx in range(5):
        resp = isolated_v3_client.post(
            "/api/circle/members",
            json={
                "name": f"Circle Member {idx + 1}",
                "relationship": "Family",
                "phone": f"+91 98765 0000{idx}",
                "consent_granted": True,
                "share_ttl": ttls[idx],
            },
        )
        assert resp.status_code == 200
        member_ids.append(resp.json()["member"]["id"])

    # 3. 6th member must be rejected
    overflow = isolated_v3_client.post(
        "/api/circle/members",
        json={
            "name": "Sixth Member",
            "relationship": "Colleague",
            "phone": "+91 98765 00099",
            "consent_granted": True,
            "share_ttl": "1h",
        },
    )
    assert overflow.status_code == 400
    assert "5" in overflow.json()["detail"]

    # 4. Record an active ping via API
    ping_resp = isolated_v3_client.post(
        "/api/circle/ping",
        json={
            "member_id": member_ids[0],
            "lat": 12.9716,
            "lng": 77.5946,
            "share_ttl": "1h",
            "accuracy_m": 15.0,
        },
    )
    assert ping_resp.status_code == 200
    assert ping_resp.json()["active_pings_count"] == 1

    # 5. Inject an expired ping and verify DELETE /api/circle/purge-expired removes only expired pings
    svc = app_module.circle_service
    past = datetime.now(timezone.utc) - timedelta(hours=3)
    svc.record_ping(member_id=member_ids[1], lat=12.975, lng=77.601, share_ttl="1h", now=past)

    purge_resp = isolated_v3_client.delete("/api/circle/purge-expired")
    assert purge_resp.status_code == 200
    purge_data = purge_resp.json()
    assert purge_data["purged_count"] == 1
    assert purge_data["remaining_active"] == 1

    listing = isolated_v3_client.get("/api/circle/members")
    assert listing.status_code == 200
    assert listing.json()["count"] == 5
    assert len(listing.json()["active_pings"]) == 1


def test_guardian_circle_haversine_deviation_and_geofence(isolated_v3_client: TestClient) -> None:
    route_points = [
        {"lat": 12.9716, "lng": 77.5946},
        {"lat": 12.9762, "lng": 77.6021},
        {"lat": 12.9851, "lng": 77.6463},
    ]

    # Point on corridor -> no alert
    on_route = isolated_v3_client.post(
        "/api/circle/deviation-check",
        json={
            "lat": 12.9762,
            "lng": 77.6021,
            "route_points": route_points,
            "threshold_m": 300.0,
            "geofence_center": {"lat": 12.9762, "lng": 77.6021},
            "geofence_radius_m": 1000.0,
        },
    )
    assert on_route.status_code == 200
    body_ok = on_route.json()
    assert body_ok["deviation_detected"] is False
    assert body_ok["geofence_breached"] is False
    assert body_ok["alert_triggered"] is False
    assert body_ok["severity"] == "NONE"

    # Point >1 km off corridor and outside geofence -> CRITICAL alert
    off_route = isolated_v3_client.post(
        "/api/circle/deviation-check",
        json={
            "lat": 13.0100,
            "lng": 77.6100,
            "route_points": route_points,
            "threshold_m": 300.0,
            "geofence_center": {"lat": 12.9762, "lng": 77.6021},
            "geofence_radius_m": 1000.0,
        },
    )
    assert off_route.status_code == 200
    body_alert = off_route.json()
    assert body_alert["deviation_detected"] is True
    assert body_alert["geofence_breached"] is True
    assert body_alert["alert_triggered"] is True
    assert body_alert["min_distance_to_route_m"] > 300.0
    assert body_alert["severity"] == "CRITICAL"


@pytest.mark.parametrize("vehicle_profile", list(FLEET_PROFILES.keys()))
def test_fleet_router_p90_gte_p50_across_all_profiles(
    isolated_v3_client: TestClient,
    vehicle_profile: str,
) -> None:
    resp = isolated_v3_client.post(
        "/api/routes/fleet-analyze",
        json={
            "start_zone": "central_station",
            "end_zone": "tech_park",
            "vehicle_profile": vehicle_profile,
            "departure_time": "2026-12-07T18:30:00+05:30",
            "women_mode": False,
        },
    )
    assert resp.status_code == 200
    data = resp.json()

    assert data["query"]["vehicle_profile"] == vehicle_profile
    assert data["eta_p50_min"] > 0
    assert data["eta_p90_min"] >= data["eta_p50_min"]
    assert data["uncertainty_band"]["spread_min"] >= 0
    assert data["route"]["speed_advisory_kmh"] >= 15
    assert len(data["route"]["coordinates"]) == len(data["route"]["zone_ids"])
    assert len(data["profile_comparison"]) == 5

    for row in data["profile_comparison"]:
        assert row["eta_p50_min"] > 0
        assert row["eta_p90_min"] >= row["eta_p50_min"]


def test_live_system_architecture_endpoint_schema(isolated_v3_client: TestClient) -> None:
    resp = isolated_v3_client.get("/api/system/architecture")
    assert resp.status_code == 200
    payload = resp.json()

    assert payload["status"] == "healthy"
    assert payload["checked_at"]
    assert payload["spatial_coverage"]["onboarded_places_count"] >= 4
    assert payload["spatial_coverage"]["total_h3_cells"] > 1000
    assert payload["spatial_coverage"]["h3_resolution"] == 8
    assert len(payload["layers"]) >= 5
    assert len(payload["active_services"]) >= 6
    assert payload["registered_endpoints_count"] >= 30

    for provider in payload["providers"].values():
        assert provider["mode"] in {"live_api", "open_fallback", "dry_run"}

    endpoint_paths = {ep["path"] for ep in payload["endpoints"]}
    for required in {
        "/api/health",
        "/api/system/architecture",
        "/api/circle/members",
        "/api/circle/ping",
        "/api/circle/deviation-check",
        "/api/circle/purge-expired",
        "/api/routes/fleet-analyze",
    }:
        assert required in endpoint_paths

    # Ensure live architecture HTML page is served cleanly
    page_resp = isolated_v3_client.get("/pages/live_architecture.html")
    assert page_resp.status_code == 200
    assert "/api/system/architecture" in page_resp.text


def test_custom_svg_assets_are_valid_xml() -> None:
    expected_svgs = [
        "system-architecture.svg",
        "six-zone-pipeline.svg",
        "fleet-guardian-flow.svg",
    ]
    for name in expected_svgs:
        path = SVG_DIR / name
        assert path.exists(), f"Missing SVG asset: {path}"
        assert path.stat().st_size > 1_000, f"SVG file unexpectedly small: {path}"
        root = ET.fromstring(path.read_text(encoding="utf-8"))
        assert root.tag.endswith("svg"), f"Root tag is not <svg> in {path}: {root.tag}"


def test_captured_result_pngs_are_valid_and_non_empty() -> None:
    expected_pngs = [
        "01_dashboard_dark.png",
        "02_dashboard_light.png",
        "03_route_analysis_fleet.png",
        "04_live_architecture.png",
        "05_guardian_sos.png",
    ]
    for name in expected_pngs:
        path = RESULTS_DIR / name
        assert path.exists(), f"Missing captured screenshot: {path}"
        size = path.stat().st_size
        assert size > 20_000, f"Captured screenshot too small ({size} bytes): {path}"
        assert path.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n", f"Invalid PNG magic bytes in {path}"
