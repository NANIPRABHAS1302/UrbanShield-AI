"""Phase 1 verification suite: All-India navigation, H3 Res-8 grids, 6-zone index, and providers."""

from __future__ import annotations

import json
from pathlib import Path

import h3
import pytest
from fastapi.testclient import TestClient

from backend import app as app_module
from backend.ai_modules.risk_classifier import RiskClassifier
from backend.core.config import Settings
from backend.core.india_service import IndiaPlaceService
from backend.core.providers import get_provider_status

REPO_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = REPO_ROOT / "data"
PLACES_DIR = DATA_DIR / "processed" / "places"


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setattr(app_module.india_service.weather_service, "base_url", "")
    monkeypatch.setattr(
        app_module.india_service.weather_service,
        "cache_path",
        tmp_path / "weather_cache.json",
    )
    return TestClient(app_module.app)


def test_india_regions_has_exactly_28_states_and_8_uts(client: TestClient) -> None:
    raw = json.loads((DATA_DIR / "india_regions.json").read_text(encoding="utf-8"))
    regions = raw["regions"]
    states = [r for r in regions if r["type"] == "state"]
    uts = [r for r in regions if r["type"] == "ut"]

    assert len(states) == 28
    assert len(uts) == 8
    assert len(regions) == 36
    assert len({r["iso_code"] for r in regions}) == 36

    for r in regions:
        assert r["erss_number"] == "112"
        assert "crime_index" not in r
        assert "safety_score" not in r

    resp = client.get("/api/india/regions")
    assert resp.status_code == 200
    body = resp.json()
    assert body["counts"] == {"states": 28, "union_territories": 8, "total": 36}


@pytest.mark.parametrize(
    ("score", "expected_code", "expected_color"),
    [
        (0.0, "SAFE", "#16A34A"),
        (0.1699, "SAFE", "#16A34A"),
        (0.17, "LOW", "#84CC16"),
        (0.3399, "LOW", "#84CC16"),
        (0.34, "MODERATE", "#EAB308"),
        (0.5099, "MODERATE", "#EAB308"),
        (0.51, "ELEVATED", "#F97316"),
        (0.6799, "ELEVATED", "#F97316"),
        (0.68, "HIGH", "#EF4444"),
        (0.8499, "HIGH", "#EF4444"),
        (0.85, "CRITICAL", "#991B1B"),
        (1.0, "CRITICAL", "#991B1B"),
    ],
)
def test_six_zone_boundary_edges_zero_gaps(
    score: float, expected_code: str, expected_color: str
) -> None:
    classifier = RiskClassifier()
    result = classifier.classify(score)
    assert result["zone_code"] == expected_code
    assert result["zone_color"] == expected_color
    assert result["index_name"] == "Environmental Safety Risk Index"
    # Legacy 4-band level remains intact
    assert result["level"] in {"LOW", "MODERATE", "HIGH", "CRITICAL"}


def test_onboarded_places_exist_and_valid_h3_geojson(client: TestClient) -> None:
    places_resp = client.get("/api/india/places")
    assert places_resp.status_code == 200
    places = places_resp.json()["places"]
    slugs = {p["slug"] for p in places}

    assert "bengaluru" in slugs
    assert len(places) >= 3, f"Expected Bengaluru + >=2 South India places, found {slugs}"

    for place in places:
        grid_resp = client.get(f"/api/india/places/{place['slug']}/grid", params={"hour": 20})
        assert grid_resp.status_code == 200
        grid = grid_resp.json()
        assert grid["type"] == "FeatureCollection"
        assert grid["index_name"] == "Environmental Safety Risk Index"
        assert "Weather data by Open-Meteo.com" in grid["attributions"]
        assert len(grid["features"]) > 0

        for feature in grid["features"]:
            assert feature["type"] == "Feature"
            h3_idx = feature["properties"]["h3_index"]
            assert h3.get_resolution(h3_idx) == 8

            geom = feature["geometry"]
            assert geom["type"] == "Polygon"
            ring = geom["coordinates"][0]
            # Closed GeoJSON polygon ring
            assert len(ring) >= 7
            assert ring[0] == ring[-1]

            # Valid [lng, lat] ordering inside India bounds (lng 68..98, lat 6..38)
            for lng, lat in ring:
                assert 68.0 <= lng <= 98.0, f"Invalid India longitude (swapped lat/lng?): {lng}"
                assert 6.0 <= lat <= 38.0, f"Invalid India latitude (swapped lat/lng?): {lat}"

            props = feature["properties"]
            assert props["zone_code"] in {"SAFE", "LOW", "MODERATE", "ELEVATED", "HIGH", "CRITICAL"}
            assert props["risk_level"] in {"LOW", "MODERATE", "HIGH", "CRITICAL"}


def test_time_dependent_density_inversion_night_vs_day() -> None:
    classifier = RiskClassifier()
    low_density_cell = {
        "h3_index": "88618925a1fffff",
        "factors": {
            "lighting": {"source": "unobserved", "confidence": "low", "street_lamp_density_per_km2": None},
            "emergency_proximity": {
                "nearest_police_km": 2.0,
                "nearest_hospital_km": 2.5,
                "nearest_fire_km": 4.0,
                "source": "observed",
                "confidence": "high",
            },
            "transit_access": {"transit_stop_count": 2, "source": "observed", "confidence": "high"},
            "road_environment": {"road_class_mix": {"residential": 8, "secondary": 2}, "source": "observed", "confidence": "high"},
            "population_density": {"density_per_km2": 120.0, "source": "modelled", "confidence": "high"},
        },
    }
    weather = {"temperature_c": 24.0, "precipitation_mm": 0.0, "weather_code": 0, "source": "observed", "confidence": "high"}

    day_score = classifier.score_environmental_cell(low_density_cell, hour=14, weather=weather)
    night_score = classifier.score_environmental_cell(low_density_cell, hour=23, weather=weather)

    assert night_score["factors"]["population_density_time"]["risk"] > day_score["factors"]["population_density_time"]["risk"]
    assert night_score["score"] > day_score["score"]


def test_non_bengaluru_places_mark_missing_streetlights_unobserved() -> None:
    service = IndiaPlaceService()
    places = service.list_places()["places"]
    non_blr = [p for p in places if p["slug"] != "bengaluru"]
    assert len(non_blr) >= 2

    for place in non_blr:
        grid = service.get_place_grid(place["slug"], hour=22, allow_live_weather=False)
        assert grid["place"]["metadata"]["lighting_source"] == "unobserved"
        for feature in grid["features"]:
            lighting = feature["properties"]["factors"]["lighting"]
            assert lighting["source"] == "unobserved"
            assert lighting["confidence"] == "low"


def test_determinism_and_zero_secret_leakage_in_providers(client: TestClient) -> None:
    fake_secret = "SUPER_SECRET_TOKEN_XYZ_999"
    cfg = Settings(
        cors_origins=("http://127.0.0.1:8000",),
        allow_credentials=True,
        host="127.0.0.1",
        port=8000,
        log_level="INFO",
        mappls_api_key=fake_secret,
        gemini_api_key=fake_secret,
        twilio_account_sid=fake_secret,
        twilio_auth_token=fake_secret,
        overpass_url="https://overpass.example.com/api/interpreter",
        open_meteo_url="https://api.open-meteo.com/v1/forecast",
        weather_cache_ttl_sec=1800,
    )
    status = get_provider_status(cfg)
    serialized = json.dumps(status)
    assert fake_secret not in serialized
    assert status["providers"]["maps_and_geocoding"]["mode"] == "live_api"
    assert status["providers"]["ai_assistant"]["mode"] == "live_api"
    assert status["providers"]["sos_dispatch"]["mode"] == "live_api"

    resp = client.get("/api/system/providers")
    assert resp.status_code == 200
    body = resp.json()
    for provider in body["providers"].values():
        assert provider["mode"] in {"live_api", "open_fallback", "dry_run"}

    # Deterministic environmental scoring for identical inputs
    service = IndiaPlaceService()
    run1 = service.get_place_grid("bengaluru", hour=21, allow_live_weather=False)
    run2 = service.get_place_grid("bengaluru", hour=21, allow_live_weather=False)
    assert [f["properties"]["score"] for f in run1["features"]] == [
        f["properties"]["score"] for f in run2["features"]
    ]
