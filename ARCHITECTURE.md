# UrbanShield AI — System Architecture (`v2.0`)

This document describes the `v2.0` production architecture on branch `upgrade/v2` (the original hackathon submission remains tagged at `v1.0-submission` on `main`).

---

## 1. High-Level System Topology

UrbanShield AI separates **offline geospatial ETL** (`requirements-etl.txt`) from a **slim runtime web container** (`requirements.txt`). Raw OSM PBF and WorldPop GeoTIFF files stay strictly in gitignored `data/raw/` and are never packaged into production Docker images.

```mermaid
flowchart TD
    subgraph OfflineETL["Offline Place Onboarding (tools/onboard_place.py)"]
        OSM["Geofabrik OSM PBF (ODbL)"]
        WP["WorldPop India 1 km GeoTIFF (CC BY 4.0)"]
        SL["Optional Municipal Streetlights KML/CSV"]
        OSM --> ONB["pyosmium v4 KeyFilter + rasterio + H3 Res 8"]
        WP --> ONB
        SL --> ONB
        ONB --> PROC["data/processed/places/<slug>.json"]
    end

    subgraph Runtime["Slim FastAPI Runtime Container (python:3.12-slim)"]
        UI["Static Frontend (HTML/CSS/JS + Leaflet)"] -->|REST JSON| API["backend/app.py (FastAPI + Pydantic v2)"]
        API --> IND["backend/core/india_service.py"]
        API --> SE["backend/safety_engine.py (Legacy Route & SOS APIs)"]
        API --> PROV["backend/core/providers.py"]
        IND --> RC["backend/ai_modules/risk_classifier.py (6-Zone + 4-Band)"]
        IND --> WX["backend/core/weather.py (Open-Meteo 30m TTL Cache)"]
        IND --> PROC
        IND --> REG["data/india_regions.json (28 States + 8 UTs)"]
        SE --> DS["backend/data_store.py (Atomic JSON Runtime Stores)"]
    end
```

---

## 2. Backend Module Design

### Core Infrastructure (`backend/core/`)
- **`config.py`**: Loads `.env` (gitignored) and process environment variables into an immutable `Settings` dataclass (`URBANSHIELD_CORS_ORIGINS`, `MAPPLS_API_KEY`, `GEMINI_API_KEY`, `TWILIO_*`, `OVERPASS_URL`, `OPEN_METEO_URL`, `WEATHER_CACHE_TTL_SEC`). Enforces strict CORS (`allow_credentials=False` whenever wildcard `*` is ever set).
- **`providers.py`**: Exposes `GET /api/system/providers`, reporting each capability's active mode (`live_api` | `open_fallback` | `dry_run`) and attribution without ever leaking secret values.
- **`weather.py`**: Queries Open-Meteo current conditions (`temperature_2m`, `precipitation`, `rain`, `weather_code`, `is_day`) with a 30-minute local JSON TTL cache (`data/cache/weather_cache.json`) keyed by rounded `(lat, lng)`. Falls back cleanly to stale cache or `source: "unobserved"` / `confidence: "low"` offline.
- **`india_service.py`**: Combines `data/india_regions.json` (28 States + 8 UTs, ERSS `112` metadata) with onboarded H3 place files in `data/processed/places/*.json` to serve valid GeoJSON `FeatureCollection` payloads and toggleable infrastructure layers (`police`, `hospitals`, `fire_stations`, `transit_stops`, `airports_ports`).

### Environmental Safety Risk Index (`backend/ai_modules/risk_classifier.py`)
- Extends the existing `RiskClassifier` in place (no duplicate `backend/ai/` package).
- Preserves legacy 4-band `level` (`LOW`, `MODERATE`, `HIGH`, `CRITICAL`) while adding contiguous 6-zone fields (`zone_code`, `zone_label`, `zone_color`, `index_name: "Environmental Safety Risk Index"`):
  - `SAFE [0.00, 0.17)` `#16A34A`
  - `LOW [0.17, 0.34)` `#84CC16`
  - `MODERATE [0.34, 0.51)` `#EAB308`
  - `ELEVATED [0.51, 0.68)` `#F97316`
  - `HIGH [0.68, 0.85)` `#EF4444`
  - `CRITICAL [0.85, 1.00]` `#991B1B`
- Weights live in `data/safety_weights_config.json` (`environmental_index`: `lighting: 0.22`, `emergency_proximity: 0.24`, `transit_access: 0.14`, `road_environment: 0.14`, `population_density_time: 0.16`, `weather: 0.10`; sum = `1.00`).
- **Time-Dependent Population Density**: Night hours (`21:00–05:59`) penalize low density as isolation risk; peak commute hours (`08:00–10:59`, `17:00–20:59`) penalize high density as crowd/bottleneck risk; midday hours use a balanced baseline.
- Every factor carries explicit `source` (`observed` | `modelled` | `unobserved` | `simulated`) and `confidence` (`high` | `medium` | `low`).

### Legacy Route & Safety Modules (`backend/`)
- **`safety_engine.py`, `route_optimizer.py`, `ai_modules/gnn_module.py`**: NetworkX shortest-path routing across `safest`, `balanced`, and `fastest` preferences with `women_mode` penalties and additive `coordinates` output for Leaflet polylines.
- **`ai_modules/cnn_module.py` & `ai_modules/marl_simulation.py`**: Explicitly marked simulated MVP telemetry modules preserved for backward compatibility on `/api/analyze-route`.
- **`heatmap_generator.py`**: Normalized weights summing to exact `1.00`.
- **`checkin_system.py` & `incident_reporter.py`**: Unified on `data/incidents.json` so Command Center totals stay synchronized with submitted reports.
- **`sos_system.py` & `guardian_manager.py`**: `POST /api/sos` notifies both `data/emergency_contacts.json` and `data/guardian_contacts.json` (deduplicated by normalized phone).

---

## 3. Offline H3 Place Onboarding Pipeline (`tools/onboard_place.py`)

1. **Spatial Index**: Uses `h3>=4.0.0` (`h3.LatLngPoly` → `h3.h3shape_to_cells(..., 8)`) as a hard dependency. Converts `h3.cell_to_boundary()` `(lat, lng)` strictly to GeoJSON `[lng, lat]` with closed polygon rings (`ring[0] == ring[-1]`).
2. **Uncapped Feature Scoring**: Uses pyosmium v4's native C++ `FileProcessor.with_locations().with_filter(KeyFilter(...))` to compute nearest-police, nearest-hospital, nearest-fire distances and per-cell transit stop counts over the **full uncapped OSM feature set** inside the buffered bbox before deduplicating/capping map display markers (`police: 150`, `hospitals: 200`, `fire: 80`, `transit: 250`, `airports/ports: 100`).
3. **Raster Aggregation**: Samples WorldPop India 1 km GeoTIFF (`ind_pd_2020_1km.tif`) at each H3 centroid via `rasterio`, filtering `nodata` pixels.
4. **Honest Lighting Provenance**: Uses municipal KML/CSV if supplied via `--streetlights-file`, observed OSM `street_lamp` / `lit=yes` tags for Bengaluru reference where present, and explicitly marks missing streetlight layers as `unobserved` / `low` confidence for non-Bengaluru places.

---

## 4. Frontend Architecture (`frontend/`)

- **Zero-FOUC Theme Engine**: Inline pre-paint `<script>` in every page's `<head>` resolves `localStorage["theme"]` → `prefers-color-scheme`, setting `<html data-theme>` before CSS loads. `frontend/style.css` enforces 100% CSS custom properties (verified by pytest) with WCAG AA contrast.
- **Centralized Map Tile Registry (`UrbanShieldMaps`)**: Synchronizes CARTO Dark Matter / OpenStreetMap Standard tiles with required OSM attribution across all Leaflet maps (`#safetyMap`, `#trackingMap`, `#emergencyMap`, `#guardianMap`, `#routeMap`, `#womenRouteMap`).
- **All-India Switcher & H3 Overlay**: `initAllIndiaSwitcher()` injects `State / UT → Selected Place` into the topbar, re-centering Leaflet on onboarded places (rendering 6-zone H3 hexagons, per-factor provenance popups, hour selector, and toggleable infrastructure layers) or showing onboarding instructions for un-onboarded regions.
- **Privacy-First Geolocation**: No passive GPS calls on page load. `"Use my location"` populates transient in-memory coordinates with accuracy radius display (`±XXm`), falls back gracefully to manual dropdown or map-click selection, and transmits GPS only on explicit route analysis or SOS submission.

---

## 5. Packaging, CI/CD & Dependency Hygiene

- **Dependency Split**:
  - `requirements.txt`: slim runtime (`fastapi`, `uvicorn`, `networkx`, `python-dotenv`, `h3`, `httpx`)
  - `requirements-etl.txt`: adds `osmium`, `rasterio` for offline place onboarding
  - `requirements-dev.txt`: adds `pytest` for local/CI testing
- **Containerization**: `Dockerfile` (`python:3.12-slim`, non-root `appuser`, `.dockerignore` excluding raw GIS data, caches, tests, tools, and `.env`) + `render.yaml` (`healthCheckPath: /api/health`, HTTPS deployment).
- **CI (`.github/workflows/ci.yml`)**: Runs `pytest -v` (27 tests on Python 3.12) and `docker build -t urbanshield-ai:ci .` on every push/PR to `main` and `upgrade/v2`.
