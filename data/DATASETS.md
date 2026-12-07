# UrbanShield AI — Dataset Provenance Ledger

Every external geospatial and environmental dataset used by UrbanShield AI is documented below with its source, direct URL, licence, retrieval date, SHA-256 checksum, and deterministic processing pipeline. Raw downloads live exclusively in gitignored `data/raw/`; only compact processed outputs are committed under `data/processed/`.

---

## Verified & Ingested Datasets

### 1. Geofabrik India — Southern Zone OpenStreetMap Extract
- **Source**: OpenStreetMap contributors via Geofabrik GmbH
- **Exact URL**: `https://download.geofabrik.de/asia/india/southern-zone-latest.osm.pbf`
- **Licence**: Open Database License (ODbL) v1.0 (`https://opendatacommons.org/licenses/odbl/1.0/`)
- **Required Attribution**: `© OpenStreetMap contributors (ODbL) via Geofabrik`
- **Retrieved**: `2026-12-07` (upstream `Last-Modified: Mon, 07 Dec 2026 00:10:58 GMT`)
- **Raw File Path (gitignored)**: `data/raw/southern-zone-latest.osm.pbf` (`534.94 MB`)
- **SHA-256**: `41131adef5459e1fe7373150e891fb1c0155dad903f1a8be22eefb16636ef18f`
- **Transformation Steps** (`tools/onboard_place.py`):
  1. Two-pass local streaming parse via `osmium` (zero bulk public Overpass queries).
  2. Pass 1 indexes node coordinates inside each place's buffered bounding box (`±0.04°`) and extracts node POIs (`amenity=police|hospital|clinic|fire_station`, `highway=bus_stop|street_lamp`, `public_transport=*`, `railway=station|halt|subway_entrance`, `aeroway=aerodrome|terminal`, `harbour=yes`, `landuse=port`, `office=it`).
  3. Pass 2 extracts highway class mix (`motorway` through `footway`), road `lit=yes` tags, and polygon POI centroids.
  4. Aggregates features into H3 Resolution 8 cells (`h3>=4.0.0`) with closed `[lng, lat]` GeoJSON polygon rings and Haversine distances to nearest emergency facilities.
  5. **Uncapped Scoring vs. Display Marker Cap**: All per-cell nearest-police/hospital/fire distances (`nearest_distance_km`) and transit stop counts (`transit_stop_count`) are computed over the **full uncapped OSM feature set** inside the buffered bounding box before browser display markers are deduplicated and capped (`police: 150`, `hospitals: 200`, `fire_stations: 80`, `transit_stops: 250`, `airports_ports: 100`) to keep client Leaflet rendering fast.

### 2. WorldPop India — 1 km Population Density GeoTIFF (2020)
- **Source**: WorldPop, School of Geography and Environmental Science, University of Southampton
- **Exact URL**: `https://data.worldpop.org/GIS/Population_Density/Global_2000_2020_1km/2020/IND/ind_pd_2020_1km.tif`
- **Licence**: Creative Commons Attribution 4.0 International (CC BY 4.0)
- **Required Attribution**: `Population density: WorldPop (CC BY 4.0)`
- **Retrieved**: `2026-12-07` (upstream `Last-Modified: Mon, 29 Jun 2020 18:11:44 GMT`)
- **Raw File Path (gitignored)**: `data/raw/ind_pd_2020_1km.tif` (`17.24 MB`)
- **SHA-256**: `7854911bee96ec61cd56f8209cbc3992bcd13e2aeba7b9d852b76df390f393dc`
- **Transformation Steps** (`tools/onboard_place.py`):
  1. Read locally in EPSG:4326 via `rasterio`.
  2. Sample people-per-km² density at every H3 Resolution 8 cell centroid (filtering `nodata` / negative pixels).
  3. Tagged explicitly as `source: "modelled"`, `confidence: "high"`, and evaluated with a time-dependent risk curve (nighttime isolation risk vs. peak-hour crowd/bottleneck risk).

### 3. Open-Meteo Current Weather API
- **Source**: Open-Meteo (`https://open-meteo.com/`)
- **Exact Endpoint**: `https://api.open-meteo.com/v1/forecast`
- **Licence**: CC BY 4.0 (non-commercial / open weather data; attribution required)
- **Required UI & API Attribution**: `Weather data by Open-Meteo.com`
- **Verified**: `2026-12-07` (HTTP 200 live JSON response)
- **Caching & Transformation** (`backend/core/weather.py`):
  1. Cached locally in gitignored `data/cache/weather_cache.json` keyed by rounded `(lat, lng)` (`0.01°` grid) with a 30-minute (`1800s`) TTL.
  2. Extracts `temperature_2m`, `precipitation`, `rain`, `weather_code`, and `is_day` into the Environmental Safety Risk Index weather factor; degrades honestly to `source: "unobserved"` / `confidence: "low"` if unreachable.

### 4. All-India Administrative Navigation Index (`data/india_regions.json`)
- **Source**: ISO 3166-2:IN standard (28 States + 8 Union Territories) & Ministry of Home Affairs ERSS-112 emergency helpline metadata
- **Licence**: Public factual reference data
- **Usage**: Strictly navigation bounding boxes, Geofabrik extract mapping, coastal flags, and ERSS `112` metadata. Contains **zero** fabricated crime statistics or per-state safety scores.

---

## Skipped / Unavailable Sources (Logged Honestly)

### OpenCity Bengaluru Municipal Portal (`data.opencity.in`)
- **Attempted Endpoints**:
  - `https://data.opencity.in/api/3/action/package_search?q=streetlights&rows=5`
  - `https://data.opencity.in/dataset/bengaluru-zone-wise-streetlights`
  - `https://data.opencity.in/dataset/bmtc-bus-stops`
  - `https://data.opencity.in/dataset/karnataka-police-stations`
- **Status**: **SKIPPED (`HTTP 403 Forbidden`, HTML anti-bot/WAF challenge response)** on `2026-12-07`.
- **Handling**: No anti-bot bypass was attempted and no streetlight KML data was fabricated.
  - Police stations and BMTC/transit stops for Bengaluru are sourced from OpenStreetMap (`southern-zone-latest.osm.pbf`, ODbL) with `source: "observed"`.
  - Bengaluru street lighting uses only real observed OSM `highway=street_lamp` and `lit=yes` road tags where present (`source: "observed"`, `confidence: "medium"`), and marks cells without observed tags as `source: "unobserved"`, `confidence: "low"`.
  - Non-Bengaluru onboarded places explicitly tag missing municipal streetlight layers as `source: "unobserved"`, `confidence: "low"`.
  - `tools/onboard_place.py` supports `--streetlights-file <path.kml|path.csv>` if a verified OpenCity KML/CSV is downloaded manually in a browser and placed locally in `data/raw/`.
