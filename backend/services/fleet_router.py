"""Probabilistic Routing & Fleet Profile Service built on NetworkX."""

from __future__ import annotations

import math
from typing import Any

import networkx as nx

from ..ai_modules.gnn_module import GraphSafetyAnalyzer
from ..ai_modules.risk_classifier import RiskClassifier
from ..core.weather import WeatherCacheService
from ..data_store import JsonDataStore
from ..time_risk_analyzer import TimeRiskAnalyzer
from ..utils import clamp, coerce_datetime, mean

Z_SCORE_P90 = 1.28155

FLEET_PROFILES: dict[str, dict[str, Any]] = {
    "commuter": {
        "id": "commuter",
        "label": "Urban Commuter",
        "description": "Balanced everyday passenger travel weighing lighting, congestion, and travel time.",
        "speed_factor": 1.00,
        "risk_weight_multiplier": 1.00,
        "congestion_sensitivity": 1.00,
        "variance_base": 0.22,
        "urban_speed_limit_kmh": 40,
        "school_zone_cap_kmh": 25,
        "priority_clearance": False,
        "lighting_bias": 1.00,
    },
    "ambulance": {
        "id": "ambulance",
        "label": "Emergency Ambulance",
        "description": "Time-critical medical corridor dispatch with siren/priority clearance and arterial bias.",
        "speed_factor": 1.35,
        "risk_weight_multiplier": 0.55,
        "congestion_sensitivity": 0.55,
        "variance_base": 0.18,
        "urban_speed_limit_kmh": 60,
        "school_zone_cap_kmh": 35,
        "priority_clearance": True,
        "lighting_bias": 0.70,
    },
    "school_bus": {
        "id": "school_bus",
        "label": "School Bus",
        "description": "Strict safety-first routing avoiding low-light/high-risk stretches with conservative speed caps.",
        "speed_factor": 0.78,
        "risk_weight_multiplier": 1.65,
        "congestion_sensitivity": 1.15,
        "variance_base": 0.26,
        "urban_speed_limit_kmh": 30,
        "school_zone_cap_kmh": 20,
        "priority_clearance": False,
        "lighting_bias": 1.60,
    },
    "delivery_2w": {
        "id": "delivery_2w",
        "label": "Delivery Two-Wheeler",
        "description": "Agile last-mile two-wheeler profile with reduced congestion drag and weather-slip sensitivity.",
        "speed_factor": 1.12,
        "risk_weight_multiplier": 1.20,
        "congestion_sensitivity": 0.70,
        "variance_base": 0.21,
        "urban_speed_limit_kmh": 38,
        "school_zone_cap_kmh": 25,
        "priority_clearance": False,
        "lighting_bias": 1.25,
    },
    "patrol": {
        "id": "patrol",
        "label": "Civic / Police Patrol",
        "description": "High-mobility patrol dispatch covering main corridors and rapid-response arterials.",
        "speed_factor": 1.18,
        "risk_weight_multiplier": 0.75,
        "congestion_sensitivity": 0.65,
        "variance_base": 0.19,
        "urban_speed_limit_kmh": 50,
        "school_zone_cap_kmh": 30,
        "priority_clearance": True,
        "lighting_bias": 0.85,
    },
}


class FleetRouterService:
    """Computes vehicle-profile routes, speed advisories, and probabilistic P50/P90 ETAs."""

    def __init__(
        self,
        store: JsonDataStore,
        graph_analyzer: GraphSafetyAnalyzer | None = None,
        time_analyzer: TimeRiskAnalyzer | None = None,
        weather_service: WeatherCacheService | None = None,
    ) -> None:
        self.store = store
        self.graph_analyzer = graph_analyzer or GraphSafetyAnalyzer(store)
        self.time_analyzer = time_analyzer or TimeRiskAnalyzer(store)
        self.weather_service = weather_service or WeatherCacheService()
        self.classifier = RiskClassifier()

    def _edge_weight_fn(
        self,
        graph: nx.Graph,
        profile: dict[str, Any],
        women_mode: bool,
    ):
        risk_mult = float(profile["risk_weight_multiplier"])
        cong_sens = float(profile["congestion_sensitivity"])
        lighting_bias = float(profile["lighting_bias"])

        def weight(source: str, target: str, attrs: dict[str, Any]) -> float:
            src_node = graph.nodes[source]
            dst_node = graph.nodes[target]
            low_light = mean(
                [1.0 - src_node.get("lighting_score", 0.7), 1.0 - dst_node.get("lighting_score", 0.7)]
            )
            women_penalty = low_light * 2.2 if women_mode else 0.0
            base_time = float(attrs.get("travel_time_min", 10.0))
            congestion = float(attrs.get("congestion", 0.5))
            risk_weight = float(attrs.get("risk_weight", 1.0))

            effective_time = base_time * (1.0 + congestion * 0.35 * cong_sens) / float(profile["speed_factor"])
            safety_cost = risk_weight * 2.4 * risk_mult + low_light * 2.0 * lighting_bias + women_penalty
            return effective_time + safety_cost

        return weight

    def _time_congestion_multiplier(self, period: str, hour: int) -> tuple[float, float]:
        """Return (median_multiplier, variance_boost) from time-of-day traffic regime."""
        if hour in {8, 9, 10, 17, 18, 19, 20}:
            return 1.24, 0.14
        if period == "night" or hour >= 22 or hour < 5:
            return 0.88, 0.08
        if period == "afternoon":
            return 1.05, 0.06
        return 1.00, 0.05

    def _weather_multiplier(
        self, weather: dict[str, Any], profile_id: str
    ) -> tuple[float, float]:
        """Return (median_multiplier, variance_boost) from cached weather conditions."""
        precip = float(weather.get("precipitation_mm", 0.0) or 0.0)
        code = int(weather.get("weather_code", 0) or 0)
        two_wheeler_penalty = 1.25 if profile_id == "delivery_2w" else 1.0

        if precip >= 8.0 or code >= 80:
            return 1.0 + 0.24 * two_wheeler_penalty, 0.18 * two_wheeler_penalty
        if precip >= 2.0 or code >= 51:
            return 1.0 + 0.12 * two_wheeler_penalty, 0.10 * two_wheeler_penalty
        if precip > 0.0 or code in {45, 48}:
            return 1.0 + 0.06 * two_wheeler_penalty, 0.06 * two_wheeler_penalty
        return 1.00, 0.02

    def _segment_speed_advisory(
        self,
        profile: dict[str, Any],
        src_node: dict[str, Any],
        dst_node: dict[str, Any],
        congestion: float,
        precip_mm: float,
    ) -> int:
        base_limit = int(profile["urban_speed_limit_kmh"])
        zone_types = {str(src_node.get("type", "")).lower(), str(dst_node.get("type", "")).lower()}
        if zone_types & {"university", "education", "residential", "school", "park"}:
            base_limit = min(base_limit, int(profile["school_zone_cap_kmh"]) + 10)
        if congestion >= 0.70:
            base_limit = int(round(base_limit * 0.80))
        if precip_mm >= 2.0:
            base_limit = int(round(base_limit * 0.85))
        return max(15, base_limit)

    def _evaluate_profile(
        self,
        graph: nx.Graph,
        start_zone: str,
        end_zone: str,
        profile_id: str,
        hour: int,
        time_context: dict[str, Any],
        weather: dict[str, Any],
        women_mode: bool,
    ) -> dict[str, Any]:
        profile = FLEET_PROFILES[profile_id]
        route = nx.shortest_path(
            graph,
            source=start_zone,
            target=end_zone,
            weight=self._edge_weight_fn(graph, profile, women_mode),
        )
        gnn_metrics = self.graph_analyzer.route_metrics(route)

        time_mult, time_var = self._time_congestion_multiplier(time_context["period"], hour)
        weather_mult, weather_var = self._weather_multiplier(weather, profile_id)
        precip_mm = float(weather.get("precipitation_mm", 0.0) or 0.0)

        segment_advisories: list[dict[str, Any]] = []
        congestions: list[float] = []
        base_minutes = 0.0
        distance_km = 0.0

        for src, dst in zip(route, route[1:]):
            edge = graph.edges[src, dst]
            cong = float(edge.get("congestion", 0.5))
            congestions.append(cong)
            seg_dist = float(edge.get("distance_km", 0.0))
            seg_time = float(edge.get("travel_time_min", 0.0))
            distance_km += seg_dist
            base_minutes += seg_time
            advisory_kmh = self._segment_speed_advisory(
                profile, graph.nodes[src], graph.nodes[dst], cong, precip_mm
            )
            segment_advisories.append(
                {
                    "from": src,
                    "to": dst,
                    "from_name": graph.nodes[src].get("name", src),
                    "to_name": graph.nodes[dst].get("name", dst),
                    "distance_km": round(seg_dist, 2),
                    "congestion": round(cong, 2),
                    "advisory_speed_kmh": advisory_kmh,
                }
            )

        mean_congestion = mean(congestions, default=0.5)
        congestion_variance = (
            sum((c - mean_congestion) ** 2 for c in congestions) / len(congestions)
            if congestions
            else 0.0
        )
        congestion_std = math.sqrt(congestion_variance)

        congestion_drag = 1.0 + (mean_congestion - 0.5) * 0.30 * float(profile["congestion_sensitivity"])
        raw_p50 = (base_minutes / float(profile["speed_factor"])) * congestion_drag * time_mult * weather_mult
        eta_p50_min = round(max(1.0, raw_p50), 1)

        combined_cv = (
            float(profile["variance_base"]) * (0.65 + 0.70 * mean_congestion)
            + congestion_std * 0.35
            + time_var
            + weather_var
        )
        std_min = max(0.5, eta_p50_min * combined_cv)
        eta_p90_min = round(max(eta_p50_min, eta_p50_min + Z_SCORE_P90 * std_min), 1)
        spread_min = round(eta_p90_min - eta_p50_min, 1)

        adjusted_risk = clamp(
            gnn_metrics["route_risk"] * 0.65 + time_context["risk_score"] * 0.35
        )
        risk_classification = self.classifier.classify(adjusted_risk)
        risk_classification["score"] = round(adjusted_risk, 3)

        advisory_speeds = [seg["advisory_speed_kmh"] for seg in segment_advisories]
        recommended_speed_kmh = int(round(mean(advisory_speeds, default=profile["urban_speed_limit_kmh"])))

        return {
            "vehicle_profile": profile["id"],
            "profile_label": profile["label"],
            "profile_description": profile["description"],
            "priority_clearance": profile["priority_clearance"],
            "zone_ids": route,
            "zone_names": [graph.nodes[z].get("name", z) for z in route],
            "coordinates": [
                {
                    "zone_id": z,
                    "name": graph.nodes[z].get("name", z),
                    "lat": graph.nodes[z]["lat"],
                    "lng": graph.nodes[z]["lng"],
                }
                for z in route
                if z in graph.nodes
            ],
            "distance_km": round(distance_km, 2),
            "eta_p50_min": eta_p50_min,
            "eta_p90_min": eta_p90_min,
            "uncertainty_band": {
                "p50_min": eta_p50_min,
                "p90_min": eta_p90_min,
                "spread_min": spread_min,
                "confidence_interval": "P50-P90",
                "variance_drivers": {
                    "mean_congestion": round(mean_congestion, 3),
                    "congestion_std": round(congestion_std, 3),
                    "time_of_day_period": time_context["period"],
                    "time_multiplier": round(time_mult, 2),
                    "weather_source": weather.get("source", "unobserved"),
                    "weather_multiplier": round(weather_mult, 2),
                },
            },
            "speed_advisory_kmh": recommended_speed_kmh,
            "max_profile_speed_kmh": profile["urban_speed_limit_kmh"],
            "segment_advisories": segment_advisories,
            "risk": risk_classification,
        }

    def analyze_fleet_route(
        self,
        start_zone: str,
        end_zone: str,
        vehicle_profile: str = "commuter",
        departure_time: Any = None,
        women_mode: bool = False,
        allow_live_weather: bool = False,
    ) -> dict[str, Any]:
        """Analyze a corridor for a chosen vehicle profile plus P50/P90 comparison across all 5 profiles."""
        profile_key = vehicle_profile.strip().lower()
        if profile_key not in FLEET_PROFILES:
            raise ValueError(
                f"Unknown vehicle_profile '{vehicle_profile}'. Must be one of: {', '.join(FLEET_PROFILES)}"
            )

        zones = self.store.zones_by_id()
        if start_zone not in zones:
            raise ValueError(f"Unknown start_zone: {start_zone}")
        if end_zone not in zones:
            raise ValueError(f"Unknown end_zone: {end_zone}")
        if start_zone == end_zone:
            raise ValueError("start_zone and end_zone must be different")

        departure = coerce_datetime(departure_time)
        time_context = self.time_analyzer.analyze(departure)
        start_meta = zones[start_zone]
        weather = self.weather_service.get_weather(
            start_meta["lat"],
            start_meta["lng"],
            allow_network=allow_live_weather,
        )

        graph = self.graph_analyzer.build_graph()
        selected = self._evaluate_profile(
            graph=graph,
            start_zone=start_zone,
            end_zone=end_zone,
            profile_id=profile_key,
            hour=departure.hour,
            time_context=time_context,
            weather=weather,
            women_mode=women_mode,
        )

        comparison = []
        for pid in FLEET_PROFILES:
            res = (
                selected
                if pid == profile_key
                else self._evaluate_profile(
                    graph=graph,
                    start_zone=start_zone,
                    end_zone=end_zone,
                    profile_id=pid,
                    hour=departure.hour,
                    time_context=time_context,
                    weather=weather,
                    women_mode=women_mode,
                )
            )
            comparison.append(
                {
                    "vehicle_profile": res["vehicle_profile"],
                    "profile_label": res["profile_label"],
                    "distance_km": res["distance_km"],
                    "eta_p50_min": res["eta_p50_min"],
                    "eta_p90_min": res["eta_p90_min"],
                    "spread_min": res["uncertainty_band"]["spread_min"],
                    "speed_advisory_kmh": res["speed_advisory_kmh"],
                    "risk_score": res["risk"]["score"],
                    "zone_code": res["risk"]["zone_code"],
                    "zone_color": res["risk"]["zone_color"],
                }
            )

        return {
            "query": {
                "start_zone": start_zone,
                "start_name": zones[start_zone]["name"],
                "end_zone": end_zone,
                "end_name": zones[end_zone]["name"],
                "vehicle_profile": profile_key,
                "departure_time": departure.isoformat(),
                "women_mode": women_mode,
            },
            "route": selected,
            "eta_p50_min": selected["eta_p50_min"],
            "eta_p90_min": selected["eta_p90_min"],
            "uncertainty_band": selected["uncertainty_band"],
            "profile_comparison": comparison,
            "time_context": time_context,
            "weather_context": weather,
            "available_profiles": list(FLEET_PROFILES.keys()),
        }
