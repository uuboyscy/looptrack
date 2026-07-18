from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import math
import threading
import time
from typing import Literal, Sequence

import requests

Coordinate = tuple[float, float]
RouteProfile = Literal["walking", "running", "cycling", "driving"]
PROFILE_ENDPOINTS = {
    "walking": "https://routing.openstreetmap.de/routed-foot/route/v1/driving",
    "running": "https://routing.openstreetmap.de/routed-foot/route/v1/driving",
    "cycling": "https://routing.openstreetmap.de/routed-bike/route/v1/driving",
    "driving": "https://router.project-osrm.org/route/v1/driving",
}
MAX_ROUTE_WAYPOINTS = 50
VALID_PROFILES: set[str] = {"walking", "running", "cycling", "driving"}
PUBLIC_API_INTERVAL_S = 1.0
_request_lock = threading.Lock()
_last_request_at = 0.0


class RoutingError(RuntimeError):
    """Raised when OSRM routing fails or returns invalid data."""


@dataclass(slots=True)
class RouteResult:
    coordinates: list[Coordinate]
    distance_m: float
    duration_s: float


def get_loop_route(
    waypoints: Sequence[Coordinate],
    profile: RouteProfile = "walking",
    timeout: float = 12.0,
) -> RouteResult:
    if len(waypoints) < 2:
        raise ValueError("At least two waypoints are required to create a loop route.")
    loop_points = list(waypoints) + [waypoints[0]]
    return get_route(loop_points, profile=profile, timeout=timeout)


def get_route(
    waypoints: Sequence[Coordinate],
    profile: RouteProfile = "walking",
    timeout: float = 12.0,
) -> RouteResult:
    if len(waypoints) < 2:
        raise ValueError("At least two coordinates are required for routing.")
    if len(waypoints) > MAX_ROUTE_WAYPOINTS:
        raise ValueError(f"Routes support up to {MAX_ROUTE_WAYPOINTS} coordinates.")
    if profile not in VALID_PROFILES:
        raise ValueError(f"Unsupported routing profile: {profile}")

    normalized_waypoints: tuple[Coordinate, ...] = tuple(
        _normalize_coordinate(coordinate) for coordinate in waypoints
    )
    cached = _get_route_cached(normalized_waypoints, profile, round(timeout, 2))
    return RouteResult(list(cached.coordinates), cached.distance_m, cached.duration_s)


def _normalize_coordinate(coordinate: Coordinate) -> Coordinate:
    lat, lon = float(coordinate[0]), float(coordinate[1])
    if not math.isfinite(lat) or not -90 <= lat <= 90:
        raise ValueError(f"Latitude out of range: {lat}")
    if not math.isfinite(lon) or not -180 <= lon <= 180:
        raise ValueError(f"Longitude out of range: {lon}")
    return round(lat, 6), round(lon, 6)


@lru_cache(maxsize=64)
def _get_route_cached(
    waypoints: tuple[Coordinate, ...],
    profile: RouteProfile,
    timeout: float,
) -> RouteResult:
    """Request and cache immutable route inputs to avoid duplicate API work."""

    coordinate_string = ";".join(f"{lon:.6f},{lat:.6f}" for lat, lon in waypoints)
    url = f"{PROFILE_ENDPOINTS[profile]}/{coordinate_string}"

    try:
        # The public FOSSGIS service asks clients to stay below one request per
        # second. Keeping the wait inside a worker thread preserves UI
        # responsiveness while ensuring concurrent users do not burst it.
        global _last_request_at
        with _request_lock:
            delay = PUBLIC_API_INTERVAL_S - (time.monotonic() - _last_request_at)
            if delay > 0:
                time.sleep(delay)
            try:
                response = requests.get(
                    url,
                    params={
                        "overview": "full",
                        "geometries": "geojson",
                        "steps": "false",
                    },
                    headers={"User-Agent": "LoopTrack/0.2 route planner"},
                    timeout=timeout,
                )
            finally:
                _last_request_at = time.monotonic()
        response.raise_for_status()
    except requests.RequestException as exc:
        raise RoutingError("Unable to reach OSRM routing service.") from exc

    try:
        payload = response.json()
    except (requests.JSONDecodeError, ValueError) as exc:
        raise RoutingError("Routing service returned an invalid response.") from exc
    if payload.get("code") != "Ok" or not payload.get("routes"):
        message = payload.get("message", "No route returned by OSRM.")
        raise RoutingError(f"OSRM failed to build a route: {message}")

    route = payload["routes"][0]
    geometry = route.get("geometry", {})
    raw_coordinates = geometry.get("coordinates", []) if isinstance(geometry, dict) else []

    if not raw_coordinates:
        raise RoutingError("OSRM response did not include route geometry.")

    try:
        coordinates: list[Coordinate] = [
            _normalize_coordinate((float(lat), float(lon)))
            for lon, lat in raw_coordinates
        ]
    except (TypeError, ValueError) as exc:
        raise RoutingError("Routing service returned malformed route geometry.") from exc

    return RouteResult(
        coordinates=coordinates,
        distance_m=float(route.get("distance", 0.0)),
        duration_s=float(route.get("duration", 0.0)),
    )
