# UrbanShield-National — All-India Environmental Safety Risk Index & Mobility Intelligence Platform

[![Python 3.12](https://img.shields.io/badge/Python-3.12-blue.svg)](#)
[![FastAPI](https://img.shields.io/badge/Framework-FastAPI-009688.svg)](#)
[![H3 Spatial Index](https://img.shields.io/badge/Spatial-Uber%20H3%20Res%208-0f766e.svg)](#)
[![CI](https://img.shields.io/badge/CI-Pytest%20%2B%20Assets%20%2B%20Docker-16A34A.svg)](#)

UrbanShield-National (`UrbanShield AI`) is a transparent, open-data civic mobility and environmental safety platform built on **FastAPI**, **Uber H3 (Resolution 8)**, **NetworkX**, and **Leaflet**. It evaluates physical and civic infrastructure risk across onboarded Indian cities using real OpenStreetMap, WorldPop, and Open-Meteo data — with explicit per-factor provenance (`observed` | `modelled` | `unobserved`) and zero fabricated crime statistics.

---

## System Architecture & Pipelines

### Multi-Layer Architecture
![UrbanShield-National System Architecture](assets/svg/system-architecture.svg)

### Six-Zone Environmental Safety Risk Index Pipeline
![Six-Zone Environmental Safety Risk Index Pipeline](assets/svg/six-zone-pipeline.svg)

### Guardian Circle TTL Flow & Probabilistic Fleet Routing
![Guardian Circle and Probabilistic Fleet Routing Flow](assets/svg/fleet-guardian-flow.svg)

---

## Visual Results (Automated Playwright High-DPI Captures)

Captured directly from the live FastAPI + Leaflet application via [`tools/capture_results.py`](tools/capture_results.py):

### 1. Safety Operations Dashboard — Bengaluru H3 Res-8 Overlay (Dark Theme)
![Bengaluru H3 6-Zone Overlay Dark Mode](assets/results/01_dashboard_dark.png)

### 2. All-India Switcher — Hyderabad H3 Res-8 Overlay (Light Theme)
![All-India Switcher Hyderabad Light Mode](assets/results/02_dashboard_light.png)

### 3. Route Analysis & Probabilistic P50 / P90 Fleet Breakdown
![Route Polyline Map and Probabilistic Fleet Breakdown](assets/results/03_route_analysis_fleet.png)

### 4. Live System Architecture & Provider Health Telemetry
![Live System Architecture Page](assets/results/04_live_architecture.png)

### 5. Guardian Circle (Opt-In TTL), Haversine Deviation & SOS Control Hub
![Guardian Circle and SOS Control Hub](assets/results/05_guardian_sos.png)

---

## Core Capabilities

- **All-India Navigation Index (`28 States + 8 Union Territories`)**: Structured administrative index in `data/india_regions.json` with ISO 3166-2:IN codes, capitals, bounding boxes, Geofabrik extract mapping, coastal flags, and official Pan-India **ERSS `112`** emergency metadata. Regions without onboarded H3 grids display onboarding commands rather than fabricated scores.
- **Onboarded H3 Resolution 8 Cities (Real Open Data — 1,397 Total H3 Cells)**:
  - **Bengaluru (`IN-KA`)** — 543 H3 Res-8 cells · 110 police · 200 hospitals · 15 fire · 250 transit · 100 airports/hubs (`lighting: observed_osm_partial`)
  - **Hyderabad (`IN-TG`)** — 435 H3 Res-8 cells · 62 police · 200 hospitals · 6 fire · 250 transit · 84 airports/hubs (`lighting: unobserved`)
  - **Anantapur (`IN-AP`)** — 128 H3 Res-8 cells · 2 police · 200 hospitals · 7 transit (`lighting: unobserved`)
  - **Kochi (`IN-KL`)** — 291 H3 Res-8 cells · 34 police · 200 hospitals · 6 fire · 250 transit · 68 ports/airports/hubs (`lighting: unobserved`)
- **Six-Zone Environmental Safety Risk Index**: Contiguous `[0.00, 1.00]` index combining street lighting, uncapped emergency-facility proximity, transit stop access, OSM road-class mix, **time-dependent population density** (low density increases isolation risk at night; high density increases crowd/bottleneck risk during peak commute hours), and cached Open-Meteo weather. **Not a crime-prediction model and never fabricates per-area crime counts.**
- **Guardian Circle & Consent Service (`backend/services/guardian_circle.py`)**: Privacy-first 5-member sharing circle requiring explicit opt-in consent (`consent_granted=true`), configurable TTL (`1h`, `4h`, `8h`), automatic expiry/purge of expired location pings, and Haversine great-circle geofence / route-deviation alert checks.
- **Probabilistic Routing & Fleet Profile Service (`backend/services/fleet_router.py`)**: Extends NetworkX safe-routing across 5 vehicle profiles (`commuter`, `ambulance`, `school_bus`, `delivery_2w`, `patrol`) adjusting edge weights, speed-limit advisories, and probabilistic ETAs (`eta_p50_min`, `eta_p90_min`, `uncertainty_band`) from congestion variance, time-of-day, and cached weather.
- **Live System Architecture & Health Telemetry (`backend/services/architecture_telemetry.py` + `frontend/pages/live_architecture.html`)**: Introspects active provider modes (`live_api` | `open_fallback` | `dry_run`), onboarded H3 place and cell counts, active backend services, and registered FastAPI endpoints with interactive SVG architecture views.

---

## Six-Zone Environmental Safety Risk Index Bands

Legacy 4-band `risk_level` (`LOW`, `MODERATE`, `HIGH`, `CRITICAL`) is preserved alongside the contiguous 6-zone environmental bands in `backend/ai_modules/risk_classifier.py`:

| Zone Code | Label | Score Range | Hex Colour |
| :--- | :--- | :--- | :--- |
| `SAFE` | Safe | `[0.00, 0.17)` | `#16A34A` |
| `LOW` | Low | `[0.17, 0.34)` | `#84CC16` |
| `MODERATE` | Moderate | `[0.34, 0.51)` | `#EAB308` |
| `ELEVATED` | Elevated | `[0.51, 0.68)` | `#F97316` |
| `HIGH` | High | `[0.68, 0.85)` | `#EF4444` |
| `CRITICAL` | Critical | `[0.85, 1.00]` | `#991B1B` |

Every factor returned by `GET /api/india/places/{slug}/grid` carries explicit `source` (`observed` | `modelled` | `unobserved` | `simulated`) and `confidence` (`high` | `medium` | `low`). Non-Bengaluru places without municipal streetlight datasets honestly tag lighting as `unobserved` / `low` confidence.

---

## Quick Start

### 1. Local Runtime (Slim Production Dependencies)
```bash
python -m venv .venv
# Windows: .venv\Scripts\activate  |  Linux/macOS: source .venv/bin/activate

pip install -r requirements.txt
cp .env.example .env  # optional; defaults work out of the box
uvicorn backend.app:app --host 127.0.0.1 --port 8000
```
Open **http://127.0.0.1:8000** (Live Architecture: **http://127.0.0.1:8000/pages/live_architecture.html**, OpenAPI: **http://127.0.0.1:8000/docs**).

### 2. Run Automated Tests & Regenerate Result Screenshots
```bash
pip install -r requirements-dev.txt
python -m pytest -v

# Optional: refresh high-DPI screenshots under assets/results/
playwright install chromium
python tools/capture_results.py
```

### 3. Onboard Any New Indian Place (Offline ETL)
Install offline geospatial ETL dependencies (`osmium`, `rasterio`) and download the relevant regional Geofabrik `.osm.pbf` + WorldPop India 1 km GeoTIFF into gitignored `data/raw/` (see [`data/DATASETS.md`](data/DATASETS.md) for exact URLs and SHA-256 checksums):

```bash
pip install -r requirements-etl.txt

python tools/onboard_place.py \
  --name "Mysuru" \
  --state "IN-KA" \
  --bbox "12.24,76.57,12.36,76.72" \
  --pbf data/raw/southern-zone-latest.osm.pbf \
  --worldpop data/raw/ind_pd_2020_1km.tif
```

### 4. Slim Production Docker Image & HTTPS Deployment (Render)
```bash
docker build -t urbanshield-national:latest .
docker run -p 8000:8000 -e PORT=8000 urbanshield-national:latest
```
`render.yaml` defines a zero-config Docker web service with `healthCheckPath: /api/health` and `URBANSHIELD_CORS_ORIGINS` so browser geolocation runs securely over HTTPS.

---

## Live API Endpoints (33 Total)

| Group | Method | Endpoint | Purpose |
| :--- | :--- | :--- | :--- |
| **System** | `GET` | `/api/health` | Service health check |
| **System** | `GET` | `/api/system/providers` | Active provider modes (`live_api` / `open_fallback` / `dry_run`), zero secrets |
| **System** | `GET` | `/api/system/architecture` | Live layer status, H3 coverage, active services, and registered routes |
| **Guardian Circle** | `GET`, `POST` | `/api/circle/members` | List or enroll up to 5 opt-in Guardian Circle members (`1h` / `4h` / `8h` TTL) |
| **Guardian Circle** | `POST` | `/api/circle/ping` | Record TTL-bounded location ping with auto-purge of expired pings |
| **Guardian Circle** | `POST` | `/api/circle/deviation-check` | Haversine corridor deviation & circular geofence breach check |
| **Guardian Circle** | `DELETE` | `/api/circle/purge-expired` | Purge all expired location pings on demand |
| **Fleet Routing** | `POST` | `/api/routes/fleet-analyze` | 5-profile NetworkX routing + speed advisories + P50 / P90 probabilistic ETA |
| **All-India** | `GET` | `/api/india/regions` | All 28 States + 8 UTs with ERSS `112` & onboarded place counts |
| **All-India** | `GET` | `/api/india/places` | Catalog of onboarded H3 Res-8 places |
| **All-India** | `GET` | `/api/india/places/{slug}/grid?hour=0..23` | GeoJSON `FeatureCollection` (6-zone H3 cells + infrastructure layers + weather) |
| **Routing** | `GET` | `/api/zones`, `/api/routes`, `/api/danger-zones` | Legacy city corridor graph, zone catalog & active danger windows |
| **Routing** | `POST` | `/api/analyze-route` | Multi-preference NetworkX routing (`safest`, `balanced`, `fastest`, `women_mode`) |
| **Dashboard** | `GET` | `/api/dashboard`, `/api/command-center`, `/api/safety-trends` | Operations summary, synced incident counts & time-of-day weights |
| **Incidents** | `GET`, `POST` | `/api/incidents` | List and submit citizen safety incidents |
| **SOS** | `GET`, `POST` | `/api/sos` | Log simulated SOS dispatch notifying emergency contacts + personal guardians |
| **Guardians** | `GET`, `POST`, `DELETE` | `/api/guardian`, `/api/guardian/contacts`, `/api/guardian/contacts/{id}` | Emergency contacts registry CRUD |
| **Guardians** | `GET`, `POST`, `DELETE` | `/api/guardians`, `/api/guardians/{id}` | Personal guardians CRUD (max 5) |
| **Profile & Transit** | `GET`, `POST` | `/api/profile`, `/api/mobility`, `/api/emergency-services` | Anonymized user profile, Bengaluru transit & emergency assets |

---

## Mandatory Data Attributions & Licences

Full dataset URLs, licences, retrieval dates, SHA-256 checksums, and skipped-source logs are recorded in [data/DATASETS.md](data/DATASETS.md):

- **Map & Infrastructure Data**: © [OpenStreetMap](https://www.openstreetmap.org/copyright) contributors, licensed under **ODbL v1.0**, retrieved via [Geofabrik](https://download.geofabrik.de/asia/india/southern-zone-latest.osm.pbf).
- **Population Density Raster**: [WorldPop](https://www.worldpop.org/) India 1 km Population Density (2020), licensed under **CC BY 4.0**.
- **Weather Conditions**: **Weather data by Open-Meteo.com** (cached locally with a 30-minute TTL).
- **OpenCity Bengaluru (`data.opencity.in`)**: Currently skipped due to HTTP 403 anti-bot/WAF blocking; no bypass was attempted and no streetlight data was fabricated.

See [ARCHITECTURE.md](ARCHITECTURE.md) for system topology, data pipelines, and module contracts.
