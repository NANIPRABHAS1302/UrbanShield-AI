"""Baseline verification suite for UrbanShield AI (Stage 1 / upgrade/v2)."""

from __future__ import annotations

import json
import math
import re
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend import app as app_module
from backend.checkin_system import SafetyCommandCenter
from backend.data_store import JsonDataStore
from backend.guardian_manager import GuardianManager
from backend.heatmap_generator import HeatmapGenerator
from backend.profile_manager import ProfileManager
from backend.safety_engine import SafetyEngine


REPO_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = REPO_ROOT / "data"
FRONTEND_DIR = REPO_ROOT / "frontend"


@pytest.fixture()
def isolated_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    """Provide a FastAPI TestClient backed by an isolated copy of data/."""
    data_copy = tmp_path / "data"
    shutil.copytree(DATA_DIR, data_copy, ignore=shutil.ignore_patterns("raw", "cache"))

    store = JsonDataStore(data_dir=data_copy)
    store.seed()

    engine = SafetyEngine()
    engine.store = store
    engine.danger_detector.store = store
    engine.heatmap_generator.store = store
    engine.time_analyzer.store = store
    engine.cnn.store = store
    engine.gnn.store = store
    engine.marl.store = store
    engine.women_mode.store = store
    engine.route_optimizer.store = store
    engine.incidents.store = store
    engine.sos.store = store

    monkeypatch.setattr(app_module, "engine", engine)
    monkeypatch.setattr(app_module, "profile_mgr", ProfileManager(store))
    monkeypatch.setattr(app_module, "guardian_mgr", GuardianManager(store))
    monkeypatch.setattr(app_module, "command_center", SafetyCommandCenter(store))

    return TestClient(app_module.app)


def test_health_and_read_endpoints(isolated_client: TestClient) -> None:
    health = isolated_client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"

    zones = isolated_client.get("/api/zones")
    assert zones.status_code == 200
    payload = zones.json()
    assert len(payload["zones"]) >= 20
    assert len(payload["options"]) == len(payload["zones"])

    dashboard = isolated_client.get("/api/dashboard")
    assert dashboard.status_code == 200
    dash = dashboard.json()
    assert dash["zones_count"] == len(payload["zones"])
    assert "heatmap" in dash and "danger_zones" in dash

    for endpoint in ["/api/danger-zones", "/api/routes", "/api/safety-trends", "/api/mobility", "/api/emergency-services", "/api/profile"]:
        resp = isolated_client.get(endpoint)
        assert resp.status_code == 200, f"Endpoint failed: {endpoint}"


def test_analyze_route_contract_and_time_of_day(isolated_client: TestClient) -> None:
    day_resp = isolated_client.post(
        "/api/analyze-route",
        json={
            "start_zone": "central_station",
            "end_zone": "tech_park",
            "departure_time": "2026-12-07T14:00:00+05:30",
            "women_mode": False,
            "route_preference": "safest",
        },
    )
    assert day_resp.status_code == 200
    day_data = day_resp.json()
    rec = day_data["recommended_route"]
    assert rec["risk"]["level"] in {"LOW", "MODERATE", "HIGH", "CRITICAL"}
    assert len(rec["coordinates"]) == len(rec["zone_ids"])
    assert day_data["time_context"]["period"] == "afternoon"

    night_resp = isolated_client.post(
        "/api/analyze-route",
        json={
            "start_zone": "central_station",
            "end_zone": "tech_park",
            "departure_time": "2026-12-07T23:30:00+05:30",
            "women_mode": True,
            "route_preference": "safest",
        },
    )
    assert night_resp.status_code == 200
    night_data = night_resp.json()
    assert night_data["time_context"]["period"] == "night"
    assert night_data["time_context"]["risk_score"] > day_data["time_context"]["risk_score"]
    assert night_data["recommended_route"]["risk"]["score"] > rec["risk"]["score"]


def test_command_center_syncs_with_incidents_json(isolated_client: TestClient) -> None:
    before = isolated_client.get("/api/command-center").json()["status"]["total_incidents"]
    existing = isolated_client.get("/api/incidents").json()["incidents"]
    assert before == len(existing)

    create = isolated_client.post(
        "/api/incidents",
        json={
            "zone_id": "market_street",
            "incident_type": "unsafe_infrastructure",
            "description": "Streetlights out near north exit.",
            "severity": "high",
        },
    )
    assert create.status_code == 200
    assert create.json()["incident"]["id"].startswith("INC-")

    after = isolated_client.get("/api/command-center").json()["status"]["total_incidents"]
    assert after == before + 1


def test_sos_notifies_both_emergency_contacts_and_guardians(isolated_client: TestClient) -> None:
    add_guardian = isolated_client.post(
        "/api/guardians",
        json={
            "name": "Priya Test Guardian",
            "relationship": "Sibling",
            "phone": "+91 98765 43210",
        },
    )
    assert add_guardian.status_code == 200

    sos_resp = isolated_client.post(
        "/api/sos",
        json={
            "zone_id": "old_mill_road",
            "user_name": "Demo Commuter",
            "message": "Need assistance urgently.",
            "lat": 12.992,
            "lng": 77.6251,
            "risk_level": "CRITICAL",
            "women_mode": True,
            "sos_category": "harassment",
        },
    )
    assert sos_resp.status_code == 200
    notified = sos_resp.json()["sos_event"]["notified_contacts"]
    notified_types = {c["type"] for c in notified}
    notified_names = {c["name"] for c in notified}

    assert "police" in notified_types
    assert "emergency" in notified_types
    assert "guardian" in notified_types
    assert "Priya Test Guardian" in notified_names


def test_heatmap_weights_sum_to_one_and_scores_bounded() -> None:
    total_weight = sum(HeatmapGenerator.WEIGHTS.values())
    assert math.isclose(total_weight, 1.0, rel_tol=1e-9, abs_tol=1e-9)

    engine = SafetyEngine()
    heatmap = engine.heatmap_generator.generate()
    assert len(heatmap) > 0
    for item in heatmap:
        assert 0.0 <= item["risk_score"] <= 1.0


def test_input_validation_bounds(isolated_client: TestClient) -> None:
    too_long_incident = isolated_client.post(
        "/api/incidents",
        json={
            "zone_id": "market_street",
            "description": "x" * 1001,
            "severity": "medium",
        },
    )
    assert too_long_incident.status_code == 422

    bad_lat_sos = isolated_client.post(
        "/api/sos",
        json={
            "zone_id": "old_mill_road",
            "lat": 123.45,
            "lng": 77.6,
            "risk_level": "HIGH",
        },
    )
    assert bad_lat_sos.status_code == 422

    bad_risk_sos = isolated_client.post(
        "/api/sos",
        json={
            "zone_id": "old_mill_road",
            "risk_level": "NOT_A_REAL_BAND",
        },
    )
    assert bad_risk_sos.status_code == 422


def test_cors_hardening_no_wildcard_with_credentials() -> None:
    assert not ("*" in app_module.ALLOWED_CORS_ORIGINS and app_module.ALLOW_CREDENTIALS)


def test_zero_pii_in_default_profile_and_example_exists() -> None:
    profile_path = DATA_DIR / "user_profiles.json"
    example_path = DATA_DIR / "user_profiles.example.json"
    assert profile_path.exists()
    assert example_path.exists()

    profile = json.loads(profile_path.read_text(encoding="utf-8"))
    raw_text = profile_path.read_text(encoding="utf-8").lower()
    assert "gmail.com" not in raw_text
    assert "jyothika" not in raw_text
    assert "9347011437" not in raw_text
    assert profile["email"].endswith(".example")


def test_no_broken_legacy_links_and_cleaned_junk() -> None:
    deleted_paths = [
        DATA_DIR / "emergenct_contacts.json",
        DATA_DIR / "checkin_history.json",
        DATA_DIR / "sample_images" / "street1.jpg",
        FRONTEND_DIR / "pages" / "guardian.html",
        FRONTEND_DIR / "pages" / "incident_report.html",
        FRONTEND_DIR / "pages" / "home.html",
    ]
    for path in deleted_paths:
        assert not path.exists(), f"Junk file still exists: {path}"

    html_files = list(FRONTEND_DIR.glob("*.html")) + list((FRONTEND_DIR / "pages").glob("*.html"))
    for html_file in html_files:
        text = html_file.read_text(encoding="utf-8")
        assert "guardian.html" not in text
        assert "incident_report.html" not in text
        assert "home.html" not in text


def test_css_has_no_hardcoded_colours_outside_token_blocks() -> None:
    css = (FRONTEND_DIR / "style.css").read_text(encoding="utf-8")
    # Remove everything before the `* {` reset rule (where token blocks end)
    reset_idx = css.index("* {")
    rules_body = css[reset_idx:]
    hex_matches = re.findall(r"#[0-9a-fA-F]{3,8}\b", rules_body)
    rgba_matches = re.findall(r"\brgba?\(", rules_body)
    assert hex_matches == [], f"Hardcoded hex colours found in CSS rules: {hex_matches}"
    assert rgba_matches == [], f"Hardcoded rgb/rgba colours found in CSS rules: {rgba_matches}"
