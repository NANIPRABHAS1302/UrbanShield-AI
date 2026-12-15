# UrbanShield-AI (UrbanShield-National)

**Transparent, open-data environmental safety risk indexing and probabilistic safe-routing across Indian cities — built on Uber H3 (Res-8), NetworkX, FastAPI, and Leaflet with zero fabricated crime statistics.**

[![CI](https://github.com/NANIPRABHAS1302/UrbanShield-AI/actions/workflows/ci.yml/badge.svg)](https://github.com/NANIPRABHAS1302/UrbanShield-AI/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/NANIPRABHAS1302/UrbanShield-AI?color=E11D48&label=release)](https://github.com/NANIPRABHAS1302/UrbanShield-AI/releases/tag/v1.0.0)
[![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)](requirements.txt)
[![Spatial Index](https://img.shields.io/badge/Spatial-Uber%20H3%20Res%208-0f766e)](#verified-coverage--benchmarks)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

---

## Live Application Preview

*High-DPI Playwright capture of the FastAPI + Leaflet Safety Operations Dashboard showing the Bengaluru Uber H3 Res-8 six-zone environmental risk overlay (dark mode).*

![UrbanShield-AI Bengaluru H3 Res-8 Six-Zone Safety Overlay](assets/results/01_dashboard_dark.png)

<details>
<summary><strong>More Automated Playwright Captures (Hyderabad Light Mode, Probabilistic P50/P90 Routing, Live Telemetry, Guardian Circle SOS)</strong></summary>

<br />

| View | Capture |
| :--- | :---: |
| **All-India Switcher (Hyderabad H3 Res-8, Light Mode)** | ![Hyderabad H3 Overlay](assets/results/02_dashboard_light.png) |
| **Route Analysis &amp; Probabilistic P50 / P90 Fleet Breakdown** | ![Route Analysis Fleet](assets/results/03_route_analysis_fleet.png) |
| **Live System Architecture &amp; Provider Health Telemetry** | ![Live System Architecture](assets/results/04_live_architecture.png) |
| **Guardian Circle (Opt-In TTL) &amp; SOS Control Hub** | ![Guardian Circle SOS](assets/results/05_guardian_sos.png) |

</details>

---

## Architecture

![UrbanShield-National System Architecture](assets/svg/system-architecture.svg)

<details>
<summary><strong>Six-Zone Risk Index &amp; Guardian Circle / Fleet Routing Pipelines</strong></summary>

<br />

![Six-Zone Environmental Safety Risk Index Pipeline](assets/svg/six-zone-pipeline.svg)
![Guardian Circle and Probabilistic Fleet Routing Flow](assets/svg/fleet-guardian-flow.svg)

See [ARCHITECTURE.md](ARCHITECTURE.md) for full topology, data pipelines, and module contracts.

</details>

---

## Results &amp; Benchmarks

All metrics below are verified from onboarded OpenStreetMap + WorldPop H3 Res-8 datasets (`data/`), FastAPI route registration (`backend/app.py`), and CI execution (`pytest -v` + SVG/PNG integrity + Docker build).

### Onboarded City Coverage (Real Open Data — 1,397 Total H3 Res-8 Cells)

| City (`ISO 3166-2:IN`) | H3 Res-8 Cells | Police | Hospitals | Fire | Transit | Hubs / Ports | Lighting Provenance |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| **Bengaluru (`IN-KA`)** | `543` | `110` | `200` | `15` | `250` | `100` | `observed_osm_partial` |
| **Hyderabad (`IN-TG`)** | `435` | `62` | `200` | `6` | `250` | `84` | `unobserved` *(honestly tagged)* |
| **Kochi (`IN-KL`)** | `291` | `34` | `200` | `6` | `250` | `68` | `unobserved` *(honestly tagged)* |
| **Anantapur (`IN-AP`)** | `128` | `2` | `200` | `0` | `7` | `0` | `unobserved` *(honestly tagged)* |

### Engineering Verification Summary

| Check | Verified Outcome | Source |
| :--- | :--- | :--- |
| **Automated Pytest Suite** | **`37 passed`** in `1.26s` (`0` failed) | `python -m pytest -v` (CI) |
| **All-India Administrative Index** | **`28 States + 8 UTs`** mapped with ISO codes &amp; ERSS `112` | `data/india_regions.json` |
| **Six-Zone Environmental Risk Bands** | Contiguous `[0.00, 1.00]` (`SAFE` to `CRITICAL`) + per-factor provenance | `backend/ai_modules/risk_classifier.py` |
| **Probabilistic Fleet Routing** | **`5` vehicle profiles** (`commuter`, `ambulance`, `school_bus`, `delivery_2w`, `patrol`) with `eta_p90_min >= eta_p50_min` invariant | `backend/services/fleet_router.py` |
| **REST API Surface** | **`33` FastAPI endpoints** (`/api/health`, `/api/india/*`, `/api/routes/*`, `/api/circle/*`, `/api/system/architecture`) | `backend/app.py` |
| **Asset &amp; Container Gate** | XML-valid SVGs (`>=3`), verified PNG headers (`>=5`), slim Docker build passing | `.github/workflows/ci.yml` |

---

## Quick Start (3 Commands)

```bash
# 1. Create virtual environment & install slim production dependencies
python -m venv .venv && .venv/bin/pip install -r requirements.txt  # Windows: .venv\Scripts\pip install -r requirements.txt

# 2. Launch the FastAPI + Leaflet server (no API keys required out of the box)
uvicorn backend.app:app --host 127.0.0.1 --port 8000

# 3. Run the 37-test verification suite (or launch via Docker Compose: docker compose up --build)
pip install -r requirements-dev.txt && python -m pytest -v
```

Open **`http://127.0.0.1:8000`** for the dashboard, **`http://127.0.0.1:8000/pages/live_architecture.html`** for live telemetry, and **`http://127.0.0.1:8000/docs`** for OpenAPI.

<details>
<summary><strong>Offline ETL City Onboarding &amp; API Endpoint Reference (33 Endpoints)</strong></summary>

<br />

Onboard any new Indian city from Geofabrik `.osm.pbf` + WorldPop GeoTIFF (see [data/DATASETS.md](data/DATASETS.md) for URLs &amp; SHA-256 checksums):

```bash
pip install -r requirements-etl.txt
python tools/onboard_place.py --name "Mysuru" --state "IN-KA" --bbox "12.24,76.57,12.36,76.72" --pbf data/raw/southern-zone-latest.osm.pbf --worldpop data/raw/ind_pd_2020_1km.tif
```

Key endpoint groups:
- **System:** `GET /api/health`, `/api/system/providers`, `/api/system/architecture`
- **All-India Spatial Grids:** `GET /api/india/regions`, `/api/india/places`, `/api/india/places/{slug}/grid?hour=0..23`
- **Routing &amp; Fleet:** `POST /api/analyze-route`, `POST /api/routes/fleet-analyze`, `GET /api/zones`, `/api/routes`, `/api/danger-zones`
- **Guardian Circle (Opt-In TTL):** `GET/POST /api/circle/members`, `POST /api/circle/ping`, `POST /api/circle/deviation-check`, `DELETE /api/circle/purge-expired`
- **Operations &amp; SOS:** `GET /api/dashboard`, `/api/command-center`, `/api/safety-trends`, `GET/POST /api/incidents`, `GET/POST /api/sos`

</details>

---

## Design Decisions &amp; Trade-offs

- **Uber H3 Resolution 8 Hexagonal Indexing vs. Administrative Wards:** Hexagons provide uniform neighbor geometry (~0.74 km² cells) and distortion-free spatial aggregation across cities without relying on inconsistent municipal ward shapefiles. *Trade-off:* Requires offline PBF/GeoTIFF ETL onboarding per city rather than zero-setup national raster serving.
- **Explicit Factor Provenance (`observed` | `modelled` | `unobserved`) Over Synthetic Imputation:** Where municipal streetlight feeds are unavailable (e.g., Hyderabad, Kochi, Anantapur, or WAF-blocked `data.opencity.in`), the risk classifier explicitly tags lighting as `unobserved` / `low` confidence instead of inventing crime or lighting scores. *Trade-off:* Lower apparent data completeness in non-Bengaluru cities in exchange for scientific honesty.
- **FastAPI + NetworkX Weighted Dijkstra vs. Heavy PostGIS/OSRM Stack:** Keeping routing in-process over NetworkX graphs with slim runtime dependencies (`requirements.txt` separated from `requirements-etl.txt`) yields sub-second startup and a lightweight Render/Docker image. *Trade-off:* City-scale corridor graphs rather than full-country turn-by-turn street routing.
- **Opt-In Guardian Circle with Automatic TTL Purge (`1h` / `4h` / `8h`):** Location pings require explicit `consent_granted=true` and auto-expire to minimize privacy liability. *Trade-off:* No long-term historical movement trail for post-trip analytics.

---

## Limitations &amp; Future Work

- **Not a Crime-Prediction Model:** Evaluates physical and civic infrastructure signals (lighting, emergency proximity, transit, road class, time-dependent population density, cached weather) — never per-area crime rates.
- **OpenCity Bengaluru Access:** `data.opencity.in` returned HTTP 403 WAF responses during ingestion; no bypass was attempted and street-lighting remains partial OSM coverage (`observed_osm_partial`).
- **Roadmap:** Onboard additional Tier-1/Tier-2 Indian cities (Chennai, Mumbai, Delhi NCR, Pune) via `tools/onboard_place.py`, integrate GTFS transit frequency feeds where open licenses exist, and add persistent PostGIS storage for multi-instance horizontal scaling.

---

## Data Attributions &amp; License

- **Map &amp; Infrastructure Data:** © [OpenStreetMap](https://www.openstreetmap.org/copyright) contributors (**ODbL v1.0**, via Geofabrik) · **Population Density:** [WorldPop](https://www.worldpop.org/) India 1 km (**CC BY 4.0**) · **Weather:** Open-Meteo.com (30-minute local cache). See [data/DATASETS.md](data/DATASETS.md).
- **License:** Released under the [MIT License](LICENSE).
