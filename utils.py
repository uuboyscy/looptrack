from __future__ import annotations

import json
import math
from base64 import urlsafe_b64decode, urlsafe_b64encode
from xml.etree import ElementTree
from typing import Iterable

Coordinate = tuple[float, float]
EARTH_RADIUS_M = 6_371_008.8
MAX_SHARE_WAYPOINTS = 50
MAX_GPX_POINTS = 10_000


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
    """Return the shortest distance from a point to a polyline.

    Using only the distance to route vertices causes false off-route alerts on
    long, straight segments.  A local equirectangular projection is accurate
    enough for the short segments used by navigation and lets us measure the
    perpendicular distance to every segment instead.
    """
    points = list(path_points)
    if not points:
        return math.inf
    if len(points) == 1:
        return haversine_meters(point, points[0])

    origin_lat, origin_lon = point
    origin_phi = math.radians(origin_lat)

    def project(coordinate: Coordinate) -> tuple[float, float]:
        lat, lon = coordinate
        mean_phi = (origin_phi + math.radians(lat)) / 2
        x = math.radians(lon - origin_lon) * EARTH_RADIUS_M * math.cos(mean_phi)
        y = math.radians(lat - origin_lat) * EARTH_RADIUS_M
        return x, y

    min_distance = math.inf
    previous_x, previous_y = project(points[0])
    for route_point in points[1:]:
        current_x, current_y = project(route_point)
        delta_x = current_x - previous_x
        delta_y = current_y - previous_y
        length_squared = delta_x * delta_x + delta_y * delta_y
        if length_squared == 0:
            distance = math.hypot(previous_x, previous_y)
        else:
            projection = -(previous_x * delta_x + previous_y * delta_y) / length_squared
            projection = max(0.0, min(1.0, projection))
            nearest_x = previous_x + projection * delta_x
            nearest_y = previous_y + projection * delta_y
            distance = math.hypot(nearest_x, nearest_y)
        min_distance = min(min_distance, distance)
        previous_x, previous_y = current_x, current_y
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


def _validate_coordinate(lat_value: object, lon_value: object) -> Coordinate:
    try:
        lat = float(lat_value)
        lon = float(lon_value)
    except (TypeError, ValueError) as exc:
        raise ValueError("Waypoint coordinates must be numbers.") from exc

    if not math.isfinite(lat) or not -90 <= lat <= 90:
        raise ValueError(f"Latitude out of range: {lat}")
    if not math.isfinite(lon) or not -180 <= lon <= 180:
        raise ValueError(f"Longitude out of range: {lon}")
    return lat, lon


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

            coordinate = _validate_coordinate(item["lat"], item[lon_key])
        elif isinstance(item, (list, tuple)) and len(item) == 2:
            coordinate = _validate_coordinate(item[0], item[1])
        else:
            raise ValueError("Each waypoint must be [lat, lon] or {'lat': ..., 'lon': ...}.")

        coordinates.append(coordinate)

    return coordinates


def serialize_gpx(route_points: Iterable[Coordinate], *, name: str = "LoopTrack route") -> bytes:
    """Serialize a route as a standards-friendly GPX 1.1 track."""
    points = list(route_points)
    if not points:
        raise ValueError("A GPX route needs at least one point.")

    namespace = "http://www.topografix.com/GPX/1/1"
    ElementTree.register_namespace("", namespace)
    gpx = ElementTree.Element(
        f"{{{namespace}}}gpx",
        {"version": "1.1", "creator": "LoopTrack"},
    )
    metadata = ElementTree.SubElement(gpx, f"{{{namespace}}}metadata")
    ElementTree.SubElement(metadata, f"{{{namespace}}}name").text = name
    track = ElementTree.SubElement(gpx, f"{{{namespace}}}trk")
    ElementTree.SubElement(track, f"{{{namespace}}}name").text = name
    segment = ElementTree.SubElement(track, f"{{{namespace}}}trkseg")
    for lat, lon in points:
        valid_lat, valid_lon = _validate_coordinate(lat, lon)
        ElementTree.SubElement(
            segment,
            f"{{{namespace}}}trkpt",
            {"lat": f"{valid_lat:.7f}", "lon": f"{valid_lon:.7f}"},
        )
    return ElementTree.tostring(gpx, encoding="utf-8", xml_declaration=True)


def deserialize_gpx(raw_payload: str | bytes) -> list[Coordinate]:
    """Read track, route, or waypoint coordinates from a GPX document."""
    if isinstance(raw_payload, bytes):
        payload_bytes = raw_payload
    else:
        payload_bytes = raw_payload.encode("utf-8")
    if b"<!DOCTYPE" in payload_bytes.upper() or b"<!ENTITY" in payload_bytes.upper():
        raise ValueError("GPX documents with DTD or entity declarations are not supported.")

    try:
        root = ElementTree.fromstring(payload_bytes)
    except ElementTree.ParseError as exc:
        raise ValueError("Invalid GPX document.") from exc

    def local_name(tag: str) -> str:
        return tag.rsplit("}", 1)[-1].lower()

    elements = list(root.iter())
    point_elements = [element for element in elements if local_name(element.tag) == "trkpt"]
    if not point_elements:
        point_elements = [element for element in elements if local_name(element.tag) == "rtept"]
    if not point_elements:
        point_elements = [element for element in elements if local_name(element.tag) == "wpt"]
    if not point_elements:
        raise ValueError("GPX document does not contain track, route, or waypoint points.")
    if len(point_elements) > MAX_GPX_POINTS:
        raise ValueError(f"GPX document contains more than {MAX_GPX_POINTS:,} points.")

    coordinates: list[Coordinate] = []
    for element in point_elements:
        if "lat" not in element.attrib or "lon" not in element.attrib:
            raise ValueError("Every GPX point must contain lat and lon attributes.")
        coordinate = _validate_coordinate(element.attrib["lat"], element.attrib["lon"])
        if not coordinates or coordinate != coordinates[-1]:
            coordinates.append(coordinate)
    return coordinates


def reduce_coordinates(points: Iterable[Coordinate], *, limit: int = 40) -> list[Coordinate]:
    """Evenly reduce a dense track while preserving its first and last points."""
    coordinates = list(points)
    if limit < 2:
        raise ValueError("Coordinate limit must be at least two.")
    if len(coordinates) <= limit:
        return coordinates

    last_index = len(coordinates) - 1
    sampled_indices = {
        round(sample_index * last_index / (limit - 1))
        for sample_index in range(limit)
    }
    return [coordinates[index] for index in sorted(sampled_indices)]


def encode_share_route(waypoints: Iterable[Coordinate], profile: str) -> str:
    coordinates = list(waypoints)
    if not coordinates:
        raise ValueError("Add at least one waypoint before sharing a route.")
    if len(coordinates) > MAX_SHARE_WAYPOINTS:
        raise ValueError(f"Shared routes support up to {MAX_SHARE_WAYPOINTS} waypoints.")
    payload = {
        "v": 1,
        "p": profile,
        "w": [[round(lat, 6), round(lon, 6)] for lat, lon in coordinates],
    }
    raw = json.dumps(payload, ensure_ascii=True, separators=(",", ":")).encode("utf-8")
    return urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def decode_share_route(token: str) -> tuple[list[Coordinate], str]:
    if len(token) > 8_000:
        raise ValueError("Shared route token is too large.")
    try:
        padding = "=" * (-len(token) % 4)
        raw = urlsafe_b64decode((token + padding).encode("ascii"))
        payload = json.loads(raw)
    except (ValueError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError("Invalid shared route link.") from exc

    if not isinstance(payload, dict) or payload.get("v") != 1:
        raise ValueError("Unsupported shared route version.")
    profile = str(payload.get("p", "walking"))
    if profile not in {"walking", "running", "cycling"}:
        raise ValueError("Invalid activity profile in shared route.")
    waypoints = deserialize_waypoints(json.dumps(payload.get("w")))
    if not waypoints or len(waypoints) > MAX_SHARE_WAYPOINTS:
        raise ValueError("Shared route has an invalid number of waypoints.")
    return waypoints, profile
