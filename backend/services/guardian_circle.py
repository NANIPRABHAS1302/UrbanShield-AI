"""Guardian Circle & Consent Service (5-member TTL sharing + Haversine deviation checks)."""

from __future__ import annotations

import math
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from ..data_store import JsonDataStore

MAX_CIRCLE_MEMBERS = 5
ALLOWED_TTL_HOURS: dict[str, int] = {
    "1h": 1,
    "4h": 4,
    "8h": 8,
}
CIRCLE_STORE_FILE = "guardian_circle.json"


def _utc_now(now: datetime | None = None) -> datetime:
    if now is None:
        return datetime.now(timezone.utc)
    if now.tzinfo is None:
        return now.replace(tzinfo=timezone.utc)
    return now.astimezone(timezone.utc)


def _parse_iso(ts: str) -> datetime:
    dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def haversine_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Return great-circle distance between two WGS-84 coordinates in meters."""
    earth_radius_m = 6_371_000.0
    phi1 = math.radians(float(lat1))
    phi2 = math.radians(float(lat2))
    d_phi = math.radians(float(lat2) - float(lat1))
    d_lam = math.radians(float(lng2) - float(lng1))
    a = (
        math.sin(d_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lam / 2.0) ** 2
    )
    return 2.0 * earth_radius_m * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))


def _point_to_segment_distance_m(
    lat: float,
    lng: float,
    a_lat: float,
    a_lng: float,
    b_lat: float,
    b_lng: float,
) -> float:
    """Approximate shortest distance in meters from point to polyline segment."""
    if abs(a_lat - b_lat) < 1e-12 and abs(a_lng - b_lng) < 1e-12:
        return haversine_m(lat, lng, a_lat, a_lng)

    ref_lat_rad = math.radians((a_lat + b_lat) / 2.0)
    cos_ref = max(math.cos(ref_lat_rad), 1e-6)
    m_per_deg_lat = 111_320.0
    m_per_deg_lng = 111_320.0 * cos_ref

    px = (lng - a_lng) * m_per_deg_lng
    py = (lat - a_lat) * m_per_deg_lat
    bx = (b_lng - a_lng) * m_per_deg_lng
    by = (b_lat - a_lat) * m_per_deg_lat

    seg_len_sq = bx * bx + by * by
    if seg_len_sq <= 1e-9:
        return haversine_m(lat, lng, a_lat, a_lng)

    t = max(0.0, min(1.0, (px * bx + py * by) / seg_len_sq))
    proj_lat = a_lat + t * (b_lat - a_lat)
    proj_lng = a_lng + t * (b_lng - a_lng)
    return haversine_m(lat, lng, proj_lat, proj_lng)


class GuardianCircleService:
    """Manages a 5-member opt-in Guardian Circle with TTL location pings and deviation checks."""

    def __init__(self, store: JsonDataStore) -> None:
        self.store = store

    def _load_state(self) -> dict[str, Any]:
        default_state: dict[str, Any] = {"members": [], "pings": []}
        data = self.store.read_json(CIRCLE_STORE_FILE, default=default_state)
        if not isinstance(data, dict):
            return default_state
        data.setdefault("members", [])
        data.setdefault("pings", [])
        return data

    def _save_state(self, state: dict[str, Any]) -> None:
        self.store.write_json(CIRCLE_STORE_FILE, state)

    def _filter_expired_pings(
        self, state: dict[str, Any], now: datetime
    ) -> tuple[list[dict[str, Any]], int]:
        active: list[dict[str, Any]] = []
        purged = 0
        for ping in state.get("pings", []):
            expires_raw = ping.get("expires_at")
            if not expires_raw:
                purged += 1
                continue
            try:
                expires_dt = _parse_iso(str(expires_raw))
            except ValueError:
                purged += 1
                continue
            if expires_dt <= now:
                purged += 1
            else:
                active.append(ping)
        return active, purged

    def purge_expired(self, now: datetime | None = None) -> dict[str, Any]:
        """Remove all expired location pings and return purge summary."""
        current = _utc_now(now)
        state = self._load_state()
        active, purged_count = self._filter_expired_pings(state, current)
        if purged_count > 0:
            state["pings"] = active
            self._save_state(state)
        return {
            "purged_count": purged_count,
            "remaining_active": len(active),
            "purged_at": current.replace(microsecond=0).isoformat(),
        }

    def list_members(self, now: datetime | None = None) -> dict[str, Any]:
        """Return circle members and active (non-expired) location pings."""
        current = _utc_now(now)
        state = self._load_state()
        active_pings, purged = self._filter_expired_pings(state, current)
        if purged > 0:
            state["pings"] = active_pings
            self._save_state(state)

        latest_ping_by_member: dict[str, dict[str, Any]] = {}
        for ping in active_pings:
            latest_ping_by_member[ping["member_id"]] = ping

        enriched_members = [
            {
                **member,
                "latest_ping": latest_ping_by_member.get(member["id"]),
            }
            for member in state.get("members", [])
        ]

        return {
            "max_members": MAX_CIRCLE_MEMBERS,
            "count": len(enriched_members),
            "allowed_ttls": list(ALLOWED_TTL_HOURS.keys()),
            "auto_purged_expired": purged,
            "members": enriched_members,
            "active_pings": active_pings,
        }

    def add_member(self, payload: dict[str, Any], now: datetime | None = None) -> dict[str, Any]:
        """Register a new guardian circle member with mandatory explicit opt-in consent."""
        current = _utc_now(now)
        state = self._load_state()
        members = state.get("members", [])

        if len(members) >= MAX_CIRCLE_MEMBERS:
            raise ValueError(f"Guardian Circle is capped at {MAX_CIRCLE_MEMBERS} members")

        if payload.get("consent_granted") is not True:
            raise ValueError("Explicit opt-in consent (consent_granted=true) is required")

        name = str(payload.get("name", "")).strip()
        if not name:
            raise ValueError("Member name is required")

        phone_raw = str(payload.get("phone", "")).strip()
        phone_digits = re.sub(r"[\s\-\+\(\)]", "", phone_raw)
        if len(phone_digits) < 10:
            raise ValueError("Valid phone number with at least 10 digits is required")

        share_ttl = str(payload.get("share_ttl", "4h")).strip().lower()
        if share_ttl not in ALLOWED_TTL_HOURS:
            raise ValueError(
                f"Unsupported share_ttl '{share_ttl}'. Must be one of: {', '.join(ALLOWED_TTL_HOURS)}"
            )

        for existing in members:
            existing_digits = re.sub(r"[\s\-\+\(\)]", "", str(existing.get("phone", "")))
            if existing_digits == phone_digits:
                raise ValueError(f"Circle member with phone {phone_raw} already exists")

        member = {
            "id": f"CIR-{uuid.uuid4().hex[:8].upper()}",
            "name": name,
            "relationship": str(payload.get("relationship", "Family")).strip() or "Family",
            "phone": phone_raw,
            "consent_granted": True,
            "consent_timestamp": current.replace(microsecond=0).isoformat(),
            "share_ttl": share_ttl,
            "ttl_hours": ALLOWED_TTL_HOURS[share_ttl],
            "added_at": current.replace(microsecond=0).isoformat(),
        }
        members.append(member)
        state["members"] = members
        self._save_state(state)
        return member

    def record_ping(
        self,
        member_id: str,
        lat: float,
        lng: float,
        share_ttl: str | None = None,
        accuracy_m: float | None = None,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        """Record a TTL-bounded location ping for a consented circle member."""
        current = _utc_now(now)
        state = self._load_state()

        # Auto-purge expired pings before appending
        active_pings, purged = self._filter_expired_pings(state, current)
        state["pings"] = active_pings

        member = next((m for m in state.get("members", []) if m["id"] == member_id), None)
        if member is None:
            raise ValueError(f"Unknown circle member: {member_id}")
        if member.get("consent_granted") is not True:
            raise ValueError("Member has not granted location sharing consent")

        ttl_key = (share_ttl or member.get("share_ttl") or "4h").strip().lower()
        if ttl_key not in ALLOWED_TTL_HOURS:
            raise ValueError(
                f"Unsupported share_ttl '{ttl_key}'. Must be one of: {', '.join(ALLOWED_TTL_HOURS)}"
            )

        expires_at = current + timedelta(hours=ALLOWED_TTL_HOURS[ttl_key])
        ping = {
            "id": f"PNG-{uuid.uuid4().hex[:8].upper()}",
            "member_id": member_id,
            "member_name": member["name"],
            "lat": round(float(lat), 6),
            "lng": round(float(lng), 6),
            "accuracy_m": round(float(accuracy_m), 1) if accuracy_m is not None else None,
            "share_ttl": ttl_key,
            "created_at": current.replace(microsecond=0).isoformat(),
            "expires_at": expires_at.replace(microsecond=0).isoformat(),
        }
        active_pings.append(ping)
        state["pings"] = active_pings
        self._save_state(state)

        return {
            "ping": ping,
            "auto_purged_expired": purged,
            "active_pings_count": len(active_pings),
        }

    def check_deviation(
        self,
        lat: float,
        lng: float,
        route_points: list[dict[str, float]],
        threshold_m: float = 300.0,
        geofence_center: dict[str, float] | None = None,
        geofence_radius_m: float | None = None,
        member_id: str | None = None,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        """Evaluate Haversine route-deviation and optional geofence boundary checks."""
        current = _utc_now(now)
        if not route_points:
            raise ValueError("route_points must contain at least one coordinate")

        if len(route_points) == 1:
            min_dist_m = haversine_m(lat, lng, route_points[0]["lat"], route_points[0]["lng"])
        else:
            min_dist_m = min(
                _point_to_segment_distance_m(
                    lat,
                    lng,
                    a["lat"],
                    a["lng"],
                    b["lat"],
                    b["lng"],
                )
                for a, b in zip(route_points, route_points[1:])
            )

        deviation_detected = min_dist_m > float(threshold_m)

        geofence_distance_m: float | None = None
        geofence_breached = False
        if geofence_center is not None and geofence_radius_m is not None:
            geofence_distance_m = round(
                haversine_m(lat, lng, geofence_center["lat"], geofence_center["lng"]),
                1,
            )
            geofence_breached = geofence_distance_m > float(geofence_radius_m)

        alert_triggered = deviation_detected or geofence_breached
        if deviation_detected and geofence_breached:
            severity = "CRITICAL"
            action = "Route corridor and geofence both breached; alert circle members and confirm rider safety."
        elif min_dist_m > float(threshold_m) * 2.0:
            severity = "CRITICAL"
            action = "Major route deviation detected (>2x threshold); initiate guardian check-in immediately."
        elif alert_triggered:
            severity = "WARNING"
            action = "Position drifted beyond configured safety corridor; send check-in prompt."
        else:
            severity = "NONE"
            action = "Position within expected route corridor and geofence."

        return {
            "member_id": member_id,
            "position": {"lat": round(float(lat), 6), "lng": round(float(lng), 6)},
            "min_distance_to_route_m": round(min_dist_m, 1),
            "threshold_m": round(float(threshold_m), 1),
            "deviation_detected": deviation_detected,
            "geofence_distance_m": geofence_distance_m,
            "geofence_radius_m": round(float(geofence_radius_m), 1)
            if geofence_radius_m is not None
            else None,
            "geofence_breached": geofence_breached,
            "alert_triggered": alert_triggered,
            "severity": severity,
            "recommended_action": action,
            "checked_at": current.replace(microsecond=0).isoformat(),
        }
