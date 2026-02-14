from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Sequence

import requests

Coordinate = tuple[float, float]
RouteProfile = Literal["walking", "running", "cycling", "driving"]
OSRM_BASE_URL = "https://router.project-osrm.org"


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

    osrm_profile = "walking" if profile == "running" else profile

    coordinate_string = ";".join(f"{lon:.6f},{lat:.6f}" for lat, lon in waypoints)
    url = f"{OSRM_BASE_URL}/route/v1/{osrm_profile}/{coordinate_string}"

    try:
        response = requests.get(
            url,
            params={
                "overview": "full",
                "geometries": "geojson",
                "steps": "false",
            },
            timeout=timeout,
        )
        response.raise_for_status()
    except requests.RequestException as exc:
        raise RoutingError("Unable to reach OSRM routing service.") from exc

    payload = response.json()
    if payload.get("code") != "Ok" or not payload.get("routes"):
        message = payload.get("message", "No route returned by OSRM.")
        raise RoutingError(f"OSRM failed to build a route: {message}")

    route = payload["routes"][0]
    geometry = route.get("geometry", {})
    raw_coordinates = geometry.get("coordinates", [])

    if not raw_coordinates:
        raise RoutingError("OSRM response did not include route geometry.")

    coordinates: list[Coordinate] = [(float(lat), float(lon)) for lon, lat in raw_coordinates]

    return RouteResult(
        coordinates=coordinates,
        distance_m=float(route.get("distance", 0.0)),
        duration_s=float(route.get("duration", 0.0)),
    )
