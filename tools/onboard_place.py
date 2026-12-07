"""Reusable All-India H3 Resolution 8 Place Onboarder for UrbanShield AI.

Builds compact, deterministic per-place environmental safety datasets from real
open geospatial sources:
  1. Geofabrik OSM regional PBF extracts (ODbL) via `osmium`
  2. WorldPop India 1 km Population Density GeoTIFF (CC BY 4.0) via `rasterio`
  3. Optional municipal streetlight KML/CSV layers (e.g., OpenCity Bengaluru)
  4. Open-Meteo current weather (30-minute TTL local cache)

Usage:
  python tools/onboard_place.py --name "Bengaluru" --state "IN-KA" --bbox "12.88,77.52,13.05,77.72"
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import re
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# Hard dependency: H3 v4+ (no non-H3 fallback grid)
import h3
import osmium
import rasterio

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.core.config import PLACES_DIR, RAW_DATA_DIR
from backend.core.weather import OPEN_METEO_ATTRIBUTION, WeatherCacheService

H3_RESOLUTION = 8
# Average area of an H3 resolution 8 hexagon in km^2
H3_RES8_AREA_KM2 = 0.737327598


def slugify(name: str) -> str:
    clean = re.sub(r"[^a-z0-9]+", "_", name.strip().lower()).strip("_")
    if not clean:
        raise ValueError(f"Cannot generate valid slug from place name: {name!r}")
    return clean


def parse_bbox(raw: str) -> tuple[float, float, float, float]:
    parts = [float(p.strip()) for p in raw.split(",")]
    if len(parts) != 4:
        raise ValueError("bbox must have 4 comma-separated floats: min_lat,min_lng,max_lat,max_lng")
    min_lat, min_lng, max_lat, max_lng = parts
    if not (-90.0 <= min_lat < max_lat <= 90.0 and -180.0 <= min_lng < max_lng <= 180.0):
        raise ValueError(f"Invalid bbox bounds: {raw}")
    return min_lat, min_lng, max_lat, max_lng


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2.0) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2.0) ** 2
    return 2.0 * r * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))


def nearest_distance_km(lat: float, lng: float, points: list[dict[str, Any]]) -> float | None:
    if not points:
        return None
    best = min(haversine_km(lat, lng, pt["lat"], pt["lng"]) for pt in points)
    return round(best, 2)


def cell_to_geojson_polygon(cell_id: str) -> dict[str, Any]:
    """Convert h3.cell_to_boundary (lat, lng) strictly to GeoJSON [lng, lat] closed ring."""
    boundary_lat_lng = h3.cell_to_boundary(cell_id)
    ring = [[round(float(lng), 6), round(float(lat), 6)] for lat, lng in boundary_lat_lng]
    if ring and ring[0] != ring[-1]:
        ring.append(list(ring[0]))
    return {"type": "Polygon", "coordinates": [ring]}


def generate_h3_cells(bbox: tuple[float, float, float, float]) -> list[str]:
    min_lat, min_lng, max_lat, max_lng = bbox
    poly = h3.LatLngPoly(
        [
            (min_lat, min_lng),
            (min_lat, max_lng),
            (max_lat, max_lng),
            (max_lat, min_lng),
        ]
    )
    cells = sorted(h3.h3shape_to_cells(poly, H3_RESOLUTION))
    if not cells:
        # Ensure small bboxes still yield at least their center cell
        center_lat = (min_lat + max_lat) / 2.0
        center_lng = (min_lng + max_lng) / 2.0
        cells = [h3.latlng_to_cell(center_lat, center_lng, H3_RESOLUTION)]
    return cells


def load_municipal_streetlights(path: Path, bbox: tuple[float, float, float, float]) -> list[tuple[float, float]]:
    """Parse optional municipal streetlight KML or CSV points inside bbox."""
    min_lat, min_lng, max_lat, max_lng = bbox
    points: list[tuple[float, float]] = []
    suffix = path.suffix.lower()

    if suffix == ".csv":
        with path.open("r", encoding="utf-8", errors="ignore") as f:
            reader = csv.DictReader(f)
            for row in reader:
                lat_val = row.get("lat") or row.get("latitude") or row.get("Latitude") or row.get("Y")
                lng_val = row.get("lng") or row.get("lon") or row.get("longitude") or row.get("Longitude") or row.get("X")
                if lat_val is None or lng_val is None:
                    continue
                try:
                    lat, lng = float(lat_val), float(lng_val)
                except ValueError:
                    continue
                if min_lat <= lat <= max_lat and min_lng <= lng <= max_lng:
                    points.append((lat, lng))
    elif suffix == ".kml":
        tree = ET.parse(path)
        root = tree.getroot()
        for elem in root.iter():
            if elem.tag.endswith("coordinates") and elem.text:
                for token in elem.text.strip().split():
                    coords = token.split(",")
                    if len(coords) >= 2:
                        try:
                            lng, lat = float(coords[0]), float(coords[1])
                        except ValueError:
                            continue
                        if min_lat <= lat <= max_lat and min_lng <= lng <= max_lng:
                            points.append((lat, lng))
    else:
        raise ValueError(f"Unsupported streetlight file format: {suffix} (expected .kml or .csv)")

    return points


def _classify_poi(tags: Any) -> tuple[str, str] | None:
    amenity = tags.get("amenity")
    if amenity == "police":
        return ("police", "police_station")
    if amenity in {"hospital", "clinic"}:
        return ("hospitals", amenity)
    if amenity == "fire_station":
        return ("fire_stations", "fire_station")

    highway = tags.get("highway")
    pt = tags.get("public_transport")
    railway = tags.get("railway")
    if highway == "bus_stop" or pt in {"platform", "stop_position", "station"}:
        return ("transit_stops", "bus_stop" if highway == "bus_stop" else "transit_stop")
    if railway in {"station", "halt", "subway_entrance", "tram_stop"}:
        return ("transit_stops", railway)

    aeroway = tags.get("aeroway")
    if aeroway in {"aerodrome", "terminal"}:
        return ("airports_ports", f"airport_{aeroway}")
    if (
        tags.get("harbour") == "yes"
        or tags.get("seamark:type") in {"harbour", "port"}
        or tags.get("landuse") == "port"
        or tags.get("industrial") == "port"
    ):
        return ("airports_ports", "port")

    office = tags.get("office")
    landuse = tags.get("landuse")
    name_low = (tags.get("name") or "").lower()
    if office == "it" or (landuse == "commercial" and "tech" in name_low) or "tech park" in name_low or "it park" in name_low:
        return ("airports_ports", "tech_park")

    return None


ROAD_CLASSES = {
    "motorway",
    "trunk",
    "primary",
    "secondary",
    "tertiary",
    "residential",
    "unclassified",
    "service",
    "living_street",
    "pedestrian",
    "footway",
    "track",
    "path",
}

FILTER_KEYS = (
    "highway",
    "amenity",
    "public_transport",
    "railway",
    "aeroway",
    "harbour",
    "seamark:type",
    "landuse",
    "industrial",
    "office",
)


def _extract_osm_features(
    pbf_path: Path,
    specs: list[dict[str, Any]],
    buffer_deg: float = 0.04,
) -> tuple[
    list[dict[str, list[dict[str, Any]]]],
    list[list[tuple[float, float]]],
    list[list[tuple[float, float, str, str | None]]],
]:
    """Single-pass C++-filtered pyosmium v4 scan with native location cache."""
    buffered_boxes = [
        (
            s["bbox"][0] - buffer_deg,
            s["bbox"][1] - buffer_deg,
            s["bbox"][2] + buffer_deg,
            s["bbox"][3] + buffer_deg,
        )
        for s in specs
    ]
    u_min_lat = min(b[0] for b in buffered_boxes)
    u_min_lng = min(b[1] for b in buffered_boxes)
    u_max_lat = max(b[2] for b in buffered_boxes)
    u_max_lng = max(b[3] for b in buffered_boxes)

    pois: list[dict[str, list[dict[str, Any]]]] = [
        {
            "police": [],
            "hospitals": [],
            "fire_stations": [],
            "transit_stops": [],
            "airports_ports": [],
        }
        for _ in specs
    ]
    osm_lamps: list[list[tuple[float, float]]] = [[] for _ in specs]
    roads: list[list[tuple[float, float, str, str | None]]] = [[] for _ in specs]

    fp = (
        osmium.FileProcessor(str(pbf_path))
        .with_locations()
        .with_filter(osmium.filter.EntityFilter(osmium.osm.NODE | osmium.osm.WAY))
        .with_filter(osmium.filter.KeyFilter(*FILTER_KEYS))
    )

    for obj in fp:
        if obj.is_node():
            loc = obj.location
            if not loc.valid():
                continue
            lat, lng = loc.lat, loc.lon
            if not (u_min_lat <= lat <= u_max_lat and u_min_lng <= lng <= u_max_lng):
                continue

            is_lamp = obj.tags.get("highway") == "street_lamp"
            poi = _classify_poi(obj.tags)
            if not is_lamp and poi is None:
                continue

            for idx, (b_min_lat, b_min_lng, b_max_lat, b_max_lng) in enumerate(buffered_boxes):
                if not (b_min_lat <= lat <= b_max_lat and b_min_lng <= lng <= b_max_lng):
                    continue
                if is_lamp:
                    min_lat, min_lng, max_lat, max_lng = specs[idx]["bbox"]
                    if min_lat <= lat <= max_lat and min_lng <= lng <= max_lng:
                        osm_lamps[idx].append((lat, lng))
                if poi is not None:
                    bucket, kind = poi
                    pois[idx][bucket].append(
                        {
                            "name": obj.tags.get("name") or kind.replace("_", " ").title(),
                            "kind": kind,
                            "lat": round(lat, 6),
                            "lng": round(lng, 6),
                            "osm_id": f"node/{obj.id}",
                        }
                    )
        elif obj.is_way():
            highway = obj.tags.get("highway")
            is_road = highway in ROAD_CLASSES
            poi = _classify_poi(obj.tags)
            if not is_road and poi is None:
                continue

            # Quick check on first/middle/last valid node before computing centroid
            lat_sum = 0.0
            lng_sum = 0.0
            cnt = 0
            for nd in obj.nodes:
                if nd.location.valid():
                    lat_sum += nd.location.lat
                    lng_sum += nd.location.lon
                    cnt += 1
            if cnt == 0:
                continue
            mid_lat = lat_sum / cnt
            mid_lng = lng_sum / cnt
            if not (u_min_lat <= mid_lat <= u_max_lat and u_min_lng <= mid_lng <= u_max_lng):
                continue

            lit_tag = obj.tags.get("lit")
            for idx, (b_min_lat, b_min_lng, b_max_lat, b_max_lng) in enumerate(buffered_boxes):
                if not (b_min_lat <= mid_lat <= b_max_lat and b_min_lng <= mid_lng <= b_max_lng):
                    continue
                if is_road:
                    min_lat, min_lng, max_lat, max_lng = specs[idx]["bbox"]
                    if min_lat <= mid_lat <= max_lat and min_lng <= mid_lng <= max_lng:
                        roads[idx].append((mid_lat, mid_lng, highway, lit_tag))
                if poi is not None:
                    bucket, kind = poi
                    pois[idx][bucket].append(
                        {
                            "name": obj.tags.get("name") or kind.replace("_", " ").title(),
                            "kind": kind,
                            "lat": round(mid_lat, 6),
                            "lng": round(mid_lng, 6),
                            "osm_id": f"way/{obj.id}",
                        }
                    )

    return pois, osm_lamps, roads


def _sample_worldpop_for_cells(worldpop_path: Path, cell_ids: list[str]) -> dict[str, float | None]:
    """Aggregate WorldPop 1 km population density GeoTIFF onto H3 Resolution 8 cells."""
    results: dict[str, float | None] = {}
    with rasterio.open(worldpop_path) as src:
        nodata = src.nodata
        coords = []
        for cid in cell_ids:
            lat, lng = h3.cell_to_latlng(cid)
            coords.append((lng, lat))
        for cid, arr in zip(cell_ids, src.sample(coords)):
            val = float(arr[0]) if len(arr) else float("nan")
            if math.isnan(val) or (nodata is not None and math.isclose(val, float(nodata))) or val < 0:
                results[cid] = None
            else:
                results[cid] = round(val, 2)
    return results


def _dedupe_infrastructure(items: list[dict[str, Any]], bbox: tuple[float, float, float, float], max_items: int) -> list[dict[str, Any]]:
    """Filter items inside bbox, prefer named features, deduplicate nearby entries, and sort deterministically."""
    min_lat, min_lng, max_lat, max_lng = bbox
    inside = [
        item
        for item in items
        if min_lat <= item["lat"] <= max_lat and min_lng <= item["lng"] <= max_lng
    ]
    seen: set[tuple[str, int, int]] = set()
    deduped: list[dict[str, Any]] = []
    # Sort named features first for cleaner map popups, then deterministically by osm_id
    inside.sort(key=lambda x: (x["name"].lower() in {"bus stop", "transit stop", "clinic", "hospital"}, x["osm_id"]))
    for item in inside:
        key = (item["name"].lower(), round(item["lat"] * 500), round(item["lng"] * 500))
        if key in seen:
            continue
        seen.add(key)
        deduped.append(item)
        if len(deduped) >= max_items:
            break
    deduped.sort(key=lambda x: (x["name"], x["osm_id"]))
    return deduped


def onboard_places(
    specs: list[dict[str, Any]],
    pbf_path: Path,
    worldpop_path: Path,
    output_dir: Path,
    allow_weather_network: bool = True,
) -> list[Path]:
    if not pbf_path.exists():
        raise FileNotFoundError(f"OSM PBF extract not found: {pbf_path}")
    if not worldpop_path.exists():
        raise FileNotFoundError(f"WorldPop GeoTIFF not found: {worldpop_path}")

    print(f"[onboard_place] Scanning OSM PBF ({pbf_path.name}) for {len(specs)} place(s)...", flush=True)
    all_pois, all_osm_lamps, all_roads = _extract_osm_features(pbf_path, specs)
    print("[onboard_place] OSM extraction complete.", flush=True)

    weather_service = WeatherCacheService()
    output_dir.mkdir(parents=True, exist_ok=True)
    written_paths: list[Path] = []

    for idx, spec in enumerate(specs):
        name: str = spec["name"]
        state_iso: str = spec["state_iso"]
        bbox: tuple[float, float, float, float] = spec["bbox"]
        slug = slugify(name)
        streetlights_file: Path | None = spec.get("streetlights_file")

        cell_ids = generate_h3_cells(bbox)
        cell_set = set(cell_ids)
        worldpop_by_cell = _sample_worldpop_for_cells(worldpop_path, cell_ids)

        # Bin roads, lit roads, transit stops, and lamps into H3 resolution 8 cells
        roads_by_cell: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
        lit_yes_by_cell: dict[str, int] = defaultdict(int)
        for lat, lng, hwy, lit_tag in all_roads[idx]:
            cid = h3.latlng_to_cell(lat, lng, H3_RESOLUTION)
            if cid in cell_set:
                roads_by_cell[cid][hwy] += 1
                if lit_tag == "yes":
                    lit_yes_by_cell[cid] += 1

        transit_count_by_cell: dict[str, int] = defaultdict(int)
        for stop in all_pois[idx]["transit_stops"]:
            cid = h3.latlng_to_cell(stop["lat"], stop["lng"], H3_RESOLUTION)
            if cid in cell_set:
                transit_count_by_cell[cid] += 1

        osm_lamps_by_cell: dict[str, int] = defaultdict(int)
        for lat, lng in all_osm_lamps[idx]:
            cid = h3.latlng_to_cell(lat, lng, H3_RESOLUTION)
            if cid in cell_set:
                osm_lamps_by_cell[cid] += 1

        municipal_lamps_by_cell: dict[str, int] = defaultdict(int)
        has_municipal_streetlights = False
        if streetlights_file is not None and streetlights_file.exists():
            has_municipal_streetlights = True
            for lat, lng in load_municipal_streetlights(streetlights_file, bbox):
                cid = h3.latlng_to_cell(lat, lng, H3_RESOLUTION)
                if cid in cell_set:
                    municipal_lamps_by_cell[cid] += 1

        police_all = all_pois[idx]["police"]
        hospitals_all = all_pois[idx]["hospitals"]
        fire_all = all_pois[idx]["fire_stations"]

        center_lat = round((bbox[0] + bbox[2]) / 2.0, 5)
        center_lng = round((bbox[1] + bbox[3]) / 2.0, 5)
        weather_snapshot = weather_service.get_weather(
            center_lat, center_lng, allow_network=allow_weather_network
        )

        cells_payload: list[dict[str, Any]] = []
        observed_lighting_cells = 0

        for cid in cell_ids:
            c_lat, c_lng = h3.cell_to_latlng(cid)
            road_mix = dict(sorted(roads_by_cell[cid].items()))
            transit_cnt = int(transit_count_by_cell[cid])
            pop_val = worldpop_by_cell.get(cid)
            osm_lamp_cnt = int(osm_lamps_by_cell[cid])
            lit_road_cnt = int(lit_yes_by_cell[cid])

            # Lighting provenance:
            # 1) Municipal KML/CSV if supplied -> observed / high
            # 2) Bengaluru reference with observed OSM street_lamp or lit=yes roads -> observed / medium
            # 3) Non-Bengaluru without municipal streetlight file -> explicitly unobserved / low
            if has_municipal_streetlights:
                lamp_count = int(municipal_lamps_by_cell[cid]) + osm_lamp_cnt
                lighting_factor = {
                    "street_lamp_count": lamp_count,
                    "street_lamp_density_per_km2": round(lamp_count / H3_RES8_AREA_KM2, 2),
                    "osm_lit_road_segments": lit_road_cnt,
                    "source": "observed",
                    "confidence": "high",
                }
                observed_lighting_cells += 1
            elif slug == "bengaluru" and (osm_lamp_cnt > 0 or lit_road_cnt > 0):
                # Conservative lamp proxy: observed OSM street_lamp nodes + 2 lamps per lit=yes road segment
                effective_lamps = osm_lamp_cnt + lit_road_cnt * 2
                lighting_factor = {
                    "street_lamp_count": osm_lamp_cnt,
                    "osm_lit_road_segments": lit_road_cnt,
                    "street_lamp_density_per_km2": round(effective_lamps / H3_RES8_AREA_KM2, 2),
                    "source": "observed",
                    "confidence": "medium",
                }
                observed_lighting_cells += 1
            else:
                lighting_factor = {
                    "street_lamp_count": osm_lamp_cnt,
                    "osm_lit_road_segments": lit_road_cnt,
                    "street_lamp_density_per_km2": None,
                    "source": "unobserved",
                    "confidence": "low",
                }

            d_police = nearest_distance_km(c_lat, c_lng, police_all)
            d_hosp = nearest_distance_km(c_lat, c_lng, hospitals_all)
            d_fire = nearest_distance_km(c_lat, c_lng, fire_all)
            has_any_emerg = any(d is not None for d in (d_police, d_hosp, d_fire))

            cells_payload.append(
                {
                    "h3_index": cid,
                    "center": [round(float(c_lat), 6), round(float(c_lng), 6)],
                    "geometry": cell_to_geojson_polygon(cid),
                    "factors": {
                        "lighting": lighting_factor,
                        "emergency_proximity": {
                            "nearest_police_km": d_police,
                            "nearest_hospital_km": d_hosp,
                            "nearest_fire_km": d_fire,
                            "source": "observed" if has_any_emerg else "unobserved",
                            "confidence": "high" if (d_police is not None and d_hosp is not None) else ("medium" if has_any_emerg else "low"),
                        },
                        "transit_access": {
                            "transit_stop_count": transit_cnt,
                            "source": "observed",
                            "confidence": "high" if transit_cnt > 0 else "medium",
                        },
                        "road_environment": {
                            "road_class_mix": road_mix,
                            "total_segments": sum(road_mix.values()),
                            "source": "observed" if road_mix else "unobserved",
                            "confidence": "high" if sum(road_mix.values()) >= 5 else ("medium" if road_mix else "low"),
                        },
                        "population_density": {
                            "density_per_km2": pop_val,
                            "source": "modelled" if pop_val is not None else "unobserved",
                            "confidence": "high" if pop_val is not None else "low",
                        },
                    },
                }
            )

        infrastructure = {
            "police": _dedupe_infrastructure(police_all, bbox, max_items=150),
            "hospitals": _dedupe_infrastructure(hospitals_all, bbox, max_items=200),
            "fire_stations": _dedupe_infrastructure(fire_all, bbox, max_items=80),
            "transit_stops": _dedupe_infrastructure(all_pois[idx]["transit_stops"], bbox, max_items=250),
            "airports_ports": _dedupe_infrastructure(all_pois[idx]["airports_ports"], bbox, max_items=100),
        }

        if has_municipal_streetlights:
            lighting_summary = "observed_municipal_kml_csv"
        elif slug == "bengaluru" and observed_lighting_cells > 0:
            lighting_summary = "observed_osm_partial"
        else:
            lighting_summary = "unobserved"

        output_doc = {
            "slug": slug,
            "name": name,
            "state_iso": state_iso,
            "bbox": [bbox[0], bbox[1], bbox[2], bbox[3]],
            "center": [center_lat, center_lng],
            "h3_resolution": H3_RESOLUTION,
            "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            "weather": weather_snapshot,
            "metadata": {
                "osm_extract": pbf_path.name,
                "worldpop_raster": worldpop_path.name,
                "lighting_source": lighting_summary,
                "observed_lighting_cells": observed_lighting_cells,
                "total_cells": len(cells_payload),
                "attributions": [
                    "OpenStreetMap contributors (ODbL) via Geofabrik",
                    "WorldPop India 1km 2020 (CC BY 4.0)",
                    OPEN_METEO_ATTRIBUTION,
                ],
            },
            "infrastructure": infrastructure,
            "cells": cells_payload,
        }

        dest = (output_dir / f"{slug}.json").resolve()
        tmp = dest.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(output_doc, separators=(",", ":")) + "\n", encoding="utf-8")
        tmp.replace(dest)
        written_paths.append(dest)
        try:
            display_path = dest.relative_to(PROJECT_ROOT)
        except ValueError:
            display_path = dest
        print(
            f"[onboard_place] Wrote {display_path} "
            f"({len(cells_payload)} H3 res-8 cells, "
            f"police={len(infrastructure['police'])}, hospitals={len(infrastructure['hospitals'])}, "
            f"fire={len(infrastructure['fire_stations'])}, transit={len(infrastructure['transit_stops'])}, "
            f"airports_ports={len(infrastructure['airports_ports'])}, lighting={lighting_summary})",
            flush=True,
        )

    return written_paths


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Onboard any Indian place onto UrbanShield AI H3 Res-8 grid.")
    parser.add_argument("--name", help="Display name of the place (e.g., Bengaluru)")
    parser.add_argument("--state", help="ISO 3166-2:IN state/UT code (e.g., IN-KA)")
    parser.add_argument("--bbox", help="Bounding box: min_lat,min_lng,max_lat,max_lng")
    parser.add_argument(
        "--batch-json",
        type=Path,
        help="Optional JSON file containing a list of {name, state, bbox} specs to onboard in one PBF pass.",
    )
    parser.add_argument(
        "--pbf",
        type=Path,
        default=RAW_DATA_DIR / "southern-zone-latest.osm.pbf",
        help="Path to Geofabrik regional .osm.pbf extract",
    )
    parser.add_argument(
        "--worldpop",
        type=Path,
        default=RAW_DATA_DIR / "ind_pd_2020_1km.tif",
        help="Path to WorldPop India 1 km GeoTIFF",
    )
    parser.add_argument(
        "--streetlights-file",
        type=Path,
        default=None,
        help="Optional municipal streetlight KML or CSV file",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=PLACES_DIR,
        help="Directory for processed place JSON files",
    )
    parser.add_argument(
        "--no-weather",
        action="store_true",
        help="Skip live Open-Meteo fetch (use local cache if present)",
    )
    return parser


def main() -> None:
    parser = build_arg_parser()
    args = parser.parse_args()

    specs: list[dict[str, Any]] = []
    if args.batch_json:
        raw_specs = json.loads(args.batch_json.read_text(encoding="utf-8"))
        for item in raw_specs:
            specs.append(
                {
                    "name": item["name"],
                    "state_iso": item["state"],
                    "bbox": parse_bbox(item["bbox"]) if isinstance(item["bbox"], str) else tuple(item["bbox"]),
                    "streetlights_file": Path(item["streetlights_file"]) if item.get("streetlights_file") else None,
                }
            )
    else:
        if not (args.name and args.state and args.bbox):
            parser.error("Provide --name, --state, and --bbox (or --batch-json).")
        specs.append(
            {
                "name": args.name,
                "state_iso": args.state.strip().upper(),
                "bbox": parse_bbox(args.bbox),
                "streetlights_file": args.streetlights_file,
            }
        )

    onboard_places(
        specs=specs,
        pbf_path=args.pbf,
        worldpop_path=args.worldpop,
        output_dir=args.output_dir,
        allow_weather_network=not args.no_weather,
    )


if __name__ == "__main__":
    main()
