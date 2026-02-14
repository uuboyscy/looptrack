from __future__ import annotations

import json
import math
from typing import Iterable

Coordinate = tuple[float, float]
EARTH_RADIUS_M = 6_371_008.8


def haversine_meters(origin: Coordinate, destination: Coordinate) -> float:
    lat1, lon1 = origin
    lat2, lon2 = destination

    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lon2 - lon1)

    a = (
        math.sin(d_phi / 2) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    )
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return EARTH_RADIUS_M * c


def closest_distance_m(point: Coordinate, path_points: Iterable[Coordinate]) -> float:
    min_distance = math.inf
    for path_point in path_points:
        min_distance = min(min_distance, haversine_meters(point, path_point))
    return min_distance


def waypoint_label(index: int) -> str:
    if index < 0:
        raise ValueError("Waypoint index must be non-negative.")

    alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    label = ""
    value = index

    while True:
        value, remainder = divmod(value, 26)
        label = alphabet[remainder] + label
        if value == 0:
            break
        value -= 1

    return label


def serialize_waypoints(waypoints: Iterable[Coordinate]) -> str:
    payload = [{"lat": lat, "lon": lon} for lat, lon in waypoints]
    return json.dumps(payload, indent=2)


def deserialize_waypoints(raw_payload: str) -> list[Coordinate]:
    try:
        parsed = json.loads(raw_payload)
    except json.JSONDecodeError as exc:
        raise ValueError("Invalid JSON payload.") from exc

    if not isinstance(parsed, list):
        raise ValueError("Waypoint JSON must be a list.")

    coordinates: list[Coordinate] = []
    for item in parsed:
        lat: float
        lon: float

        if isinstance(item, dict):
            if "lat" not in item:
                raise ValueError("Each waypoint object must include 'lat'.")
            if "lon" in item:
                lon_key = "lon"
            elif "lng" in item:
                lon_key = "lng"
            else:
                raise ValueError("Each waypoint object must include 'lon' or 'lng'.")

            lat = float(item["lat"])
            lon = float(item[lon_key])
        elif isinstance(item, (list, tuple)) and len(item) == 2:
            lat = float(item[0])
            lon = float(item[1])
        else:
            raise ValueError("Each waypoint must be [lat, lon] or {'lat': ..., 'lon': ...}.")

        if not -90 <= lat <= 90:
            raise ValueError(f"Latitude out of range: {lat}")
        if not -180 <= lon <= 180:
            raise ValueError(f"Longitude out of range: {lon}")

        coordinates.append((lat, lon))

    return coordinates
