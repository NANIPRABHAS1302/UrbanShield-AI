"""Risk classification and Six-Zone Environmental Safety Risk Index helpers."""

from __future__ import annotations

import math
from typing import Any

from ..utils import clamp

SIX_ZONE_BANDS: tuple[dict[str, Any], ...] = (
    {
        "zone_code": "SAFE",
        "zone_label": "Safe",
        "zone_color": "#16A34A",
        "min_score": 0.00,
        "max_score": 0.17,
        "action": "Favourable environmental safety indicators for normal travel.",
    },
    {
        "zone_code": "LOW",
        "zone_label": "Low",
        "zone_color": "#84CC16",
        "min_score": 0.17,
        "max_score": 0.34,
        "action": "Low environmental risk; maintain standard urban awareness.",
    },
    {
        "zone_code": "MODERATE",
        "zone_label": "Moderate",
        "zone_color": "#EAB308",
        "min_score": 0.34,
        "max_score": 0.51,
        "action": "Moderate environmental risk; prefer well-lit arterial corridors.",
    },
    {
        "zone_code": "ELEVATED",
        "zone_label": "Elevated",
        "zone_color": "#F97316",
        "min_score": 0.51,
        "max_score": 0.68,
        "action": "Elevated environmental risk; stay near transit hubs and share trip status.",
    },
    {
        "zone_code": "HIGH",
        "zone_label": "High",
        "zone_color": "#EF4444",
        "min_score": 0.68,
        "max_score": 0.85,
        "action": "High environmental risk; use an alternate corridor or travel with support.",
    },
    {
        "zone_code": "CRITICAL",
        "zone_label": "Critical",
        "zone_color": "#991B1B",
        "min_score": 0.85,
        "max_score": 1.00,
        "action": "Critical environmental risk; avoid isolated stretches and keep SOS ready.",
    },
)

DEFAULT_ENVIRONMENTAL_WEIGHTS: dict[str, float] = {
    "lighting": 0.22,
    "emergency_proximity": 0.24,
    "transit_access": 0.14,
    "road_environment": 0.14,
    "population_density_time": 0.16,
    "weather": 0.10,
}

CONFIDENCE_NUMERIC: dict[str, float] = {
    "high": 0.90,
    "medium": 0.68,
    "low": 0.38,
}


class RiskClassifier:
    """Combines model signals into 4-band legacy risk levels and 6-zone environmental bands."""

    def combine(self, signals: dict[str, float], weights: dict[str, Any]) -> dict[str, Any]:
        weighted_sum = 0.0
        used_weight = 0.0
        for key, value in signals.items():
            raw_weight = weights.get(key, 0.0)
            if isinstance(raw_weight, dict):
                continue
            weight = float(raw_weight)
            weighted_sum += clamp(value) * weight
            used_weight += weight

        score = clamp(weighted_sum / used_weight if used_weight else 0.0)
        classification = self.classify(score)
        classification["score"] = round(score, 3)
        classification["signals"] = {key: round(clamp(value), 3) for key, value in signals.items()}
        classification["confidence"] = round(clamp(0.68 + len(signals) * 0.04, 0.68, 0.92), 2)
        return classification

    def classify_six_zone(self, score: float) -> dict[str, Any]:
        """Map a normalized [0.0, 1.0] score to contiguous 6-zone environmental bands."""
        bounded = clamp(score)
        if bounded < 0.17:
            band = SIX_ZONE_BANDS[0]
        elif bounded < 0.34:
            band = SIX_ZONE_BANDS[1]
        elif bounded < 0.51:
            band = SIX_ZONE_BANDS[2]
        elif bounded < 0.68:
            band = SIX_ZONE_BANDS[3]
        elif bounded < 0.85:
            band = SIX_ZONE_BANDS[4]
        else:
            band = SIX_ZONE_BANDS[5]

        return {
            "zone_code": band["zone_code"],
            "zone_label": band["zone_label"],
            "zone_color": band["zone_color"],
            "index_name": "Environmental Safety Risk Index",
            "zone_action": band["action"],
        }

    def classify(self, score: float) -> dict[str, Any]:
        """Return existing 4-band risk fields plus additive 6-zone environmental fields."""
        score = clamp(score)
        six_zone = self.classify_six_zone(score)

        if score >= 0.75:
            base = {
                "level": "CRITICAL",
                "label": "Critical Risk",
                "color": "#b42318",
                "action": "Avoid this route and trigger SOS if you are already there.",
            }
        elif score >= 0.55:
            base = {
                "level": "HIGH",
                "label": "High Risk",
                "color": "#d92d20",
                "action": "Use an alternate route or travel with support.",
            }
        elif score >= 0.32:
            base = {
                "level": "MODERATE",
                "label": "Moderate Risk",
                "color": "#b54708",
                "action": "Proceed with caution and stay on recommended roads.",
            }
        else:
            base = {
                "level": "LOW",
                "label": "Low Risk",
                "color": "#027a48",
                "action": "Route is currently acceptable for normal travel.",
            }

        return {**base, **six_zone}

    @staticmethod
    def population_density_risk(density_per_km2: float | None, hour: int) -> tuple[float, str]:
        """Time-dependent density risk: isolation risk at night, crowd/bottleneck risk at peak hours."""
        h = int(hour) % 24
        if density_per_km2 is None or density_per_km2 < 0:
            # Neutral fallback when raster value is missing
            return (0.58 if (h >= 21 or h <= 5) else 0.35), "unobserved_density_prior"

        density_norm = clamp(math.log1p(float(density_per_km2)) / math.log1p(25000.0))

        if h >= 21 or h <= 5:
            # Night: low density increases isolation risk
            risk = clamp(0.18 + (1.0 - density_norm) * 0.74)
            regime = "night_isolation_model"
        elif h in {8, 9, 10, 17, 18, 19, 20}:
            # Peak commute: high density increases crowd/bottleneck risk
            risk = clamp(0.16 + density_norm * 0.64)
            regime = "peak_crowd_model"
        else:
            # Daytime off-peak: moderate balanced baseline
            risk = clamp(0.12 + abs(density_norm - 0.5) * 0.32)
            regime = "daytime_balanced_model"

        return round(risk, 4), regime

    def score_environmental_cell(
        self,
        cell: dict[str, Any],
        hour: int = 14,
        weather: dict[str, Any] | None = None,
        weights_config: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Score an onboarded H3 cell into the 6-zone Environmental Safety Risk Index."""
        h = int(hour) % 24
        is_night = h >= 20 or h <= 5

        env_weights = dict(DEFAULT_ENVIRONMENTAL_WEIGHTS)
        if weights_config and isinstance(weights_config.get("environmental_index"), dict):
            for key, val in weights_config["environmental_index"].items():
                if key in env_weights:
                    env_weights[key] = float(val)

        raw_factors = cell.get("factors", {})

        # 1. Street lighting
        lighting_meta = raw_factors.get("lighting", {})
        lighting_source = lighting_meta.get("source", "unobserved")
        lighting_conf = lighting_meta.get("confidence", "low")
        lamp_density = lighting_meta.get("street_lamp_density_per_km2")
        if lighting_source == "observed" and lamp_density is not None:
            lamp_coverage = clamp(math.log1p(float(lamp_density)) / math.log1p(120.0))
            lighting_risk = clamp((1.0 - lamp_coverage) * (0.92 if is_night else 0.25))
            lighting_detail = f"{round(float(lamp_density), 1)} lamps/km² observed"
        else:
            lighting_source = "unobserved"
            lighting_conf = "low"
            lighting_risk = 0.62 if is_night else 0.16
            lighting_detail = "Municipal streetlight layer unobserved"

        # 2. Emergency response proximity (nearest police / hospital / fire station)
        emerg_meta = raw_factors.get("emergency_proximity", {})
        emerg_source = emerg_meta.get("source", "unobserved")
        emerg_conf = emerg_meta.get("confidence", "low")
        d_police = emerg_meta.get("nearest_police_km")
        d_hosp = emerg_meta.get("nearest_hospital_km")
        d_fire = emerg_meta.get("nearest_fire_km")
        dists = [
            (d_police, 0.45, 6.0),
            (d_hosp, 0.35, 8.0),
            (d_fire, 0.20, 10.0),
        ]
        emerg_num = 0.0
        emerg_den = 0.0
        for dist_val, w_part, scale_km in dists:
            if dist_val is not None:
                emerg_num += clamp(float(dist_val) / scale_km) * w_part
                emerg_den += w_part
        if emerg_den > 0:
            emerg_risk = clamp(emerg_num / emerg_den)
            emerg_detail = (
                f"Police {d_police if d_police is not None else 'n/a'} km, "
                f"Hospital {d_hosp if d_hosp is not None else 'n/a'} km, "
                f"Fire {d_fire if d_fire is not None else 'n/a'} km"
            )
        else:
            emerg_risk = 0.65
            emerg_source = "unobserved"
            emerg_conf = "low"
            emerg_detail = "No nearby emergency facilities mapped in extract"

        # 3. Transit access
        transit_meta = raw_factors.get("transit_access", {})
        transit_source = transit_meta.get("source", "unobserved")
        transit_conf = transit_meta.get("confidence", "low")
        transit_count = transit_meta.get("transit_stop_count")
        if transit_count is not None:
            transit_cov = clamp(math.log1p(int(transit_count)) / math.log1p(12.0))
            transit_risk = clamp((1.0 - transit_cov) * (0.85 if is_night else 0.55))
            transit_detail = f"{int(transit_count)} transit stops in cell"
        else:
            transit_risk = 0.55
            transit_source = "unobserved"
            transit_conf = "low"
            transit_detail = "Transit stop layer unavailable"

        # 4. Road class environment
        road_meta = raw_factors.get("road_environment", {})
        road_source = road_meta.get("source", "unobserved")
        road_conf = road_meta.get("confidence", "low")
        road_mix = road_meta.get("road_class_mix") or {}
        total_roads = sum(int(v) for v in road_mix.values()) if isinstance(road_mix, dict) else 0
        if total_roads > 0:
            major = (
                int(road_mix.get("primary", 0))
                + int(road_mix.get("secondary", 0))
                + int(road_mix.get("tertiary", 0))
                + int(road_mix.get("trunk", 0))
            )
            pedestrian_minor = (
                int(road_mix.get("service", 0))
                + int(road_mix.get("track", 0))
                + int(road_mix.get("footway", 0))
                + int(road_mix.get("unclassified", 0))
            )
            major_ratio = major / total_roads
            isolated_ratio = pedestrian_minor / total_roads
            road_risk = clamp(0.32 + isolated_ratio * (0.55 if is_night else 0.25) - major_ratio * 0.28)
            road_detail = f"{total_roads} OSM road segments ({round(major_ratio * 100)}% arterial)"
        else:
            road_risk = 0.60 if is_night else 0.38
            road_detail = "Sparse OSM road network in cell"

        # 5. Time-dependent population density (WorldPop 1km -> H3 Res 8)
        pop_meta = raw_factors.get("population_density", {})
        pop_source = pop_meta.get("source", "unobserved")
        pop_conf = pop_meta.get("confidence", "low")
        pop_density = pop_meta.get("density_per_km2")
        pop_risk, pop_regime = self.population_density_risk(pop_density, h)
        pop_detail = (
            f"{round(float(pop_density), 1)} people/km² ({pop_regime.replace('_', ' ')})"
            if pop_density is not None
            else "Population density raster unavailable"
        )

        # 6. Weather conditions (Open-Meteo cached)
        weather_info = weather or cell.get("weather") or {}
        weather_source = weather_info.get("source", "unobserved")
        weather_conf = weather_info.get("confidence", "low")
        precip = float(weather_info.get("precipitation_mm", 0.0) or 0.0)
        wcode = int(weather_info.get("weather_code", 0) or 0)
        if weather_source in {"observed", "modelled"}:
            storm_penalty = 0.45 if wcode >= 95 else 0.28 if wcode >= 61 else 0.14 if wcode >= 45 else 0.0
            rain_penalty = clamp(precip / 15.0) * 0.45
            weather_risk = clamp(0.10 + storm_penalty + rain_penalty)
            weather_detail = (
                f"{weather_info.get('temperature_c', 'n/a')}°C, "
                f"precip {round(precip, 1)} mm (WMO {wcode})"
            )
        else:
            weather_risk = 0.20
            weather_detail = "Weather feed unavailable"

        factor_scores = {
            "lighting": {
                "risk": round(lighting_risk, 3),
                "source": lighting_source,
                "confidence": lighting_conf,
                "detail": lighting_detail,
            },
            "emergency_proximity": {
                "risk": round(emerg_risk, 3),
                "source": emerg_source,
                "confidence": emerg_conf,
                "detail": emerg_detail,
            },
            "transit_access": {
                "risk": round(transit_risk, 3),
                "source": transit_source,
                "confidence": transit_conf,
                "detail": transit_detail,
            },
            "road_environment": {
                "risk": round(road_risk, 3),
                "source": road_source,
                "confidence": road_conf,
                "detail": road_detail,
            },
            "population_density_time": {
                "risk": round(pop_risk, 3),
                "source": pop_source,
                "confidence": pop_conf,
                "detail": pop_detail,
                "regime": pop_regime,
            },
            "weather": {
                "risk": round(weather_risk, 3),
                "source": weather_source,
                "confidence": weather_conf,
                "detail": weather_detail,
            },
        }

        weighted_sum = 0.0
        total_w = 0.0
        conf_sum = 0.0
        for key, weight in env_weights.items():
            f = factor_scores[key]
            weighted_sum += f["risk"] * weight
            conf_sum += CONFIDENCE_NUMERIC.get(f["confidence"], 0.4) * weight
            total_w += weight

        score = clamp(weighted_sum / total_w if total_w else 0.0)
        classification = self.classify(score)
        classification["score"] = round(score, 4)
        classification["hour"] = h
        classification["confidence"] = round(conf_sum / total_w if total_w else 0.4, 2)
        classification["factors"] = factor_scores
        return classification
