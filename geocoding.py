from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import threading
import time

import requests

NOMINATIM_SEARCH_URL = "https://nominatim.openstreetmap.org/search"
PUBLIC_API_INTERVAL_S = 1.0
_request_lock = threading.Lock()
_last_request_at = 0.0


class GeocodingError(RuntimeError):
    """Raised when location search is unavailable or malformed."""


@dataclass(frozen=True, slots=True)
class SearchResult:
    display_name: str
    latitude: float
    longitude: float


@lru_cache(maxsize=64)
def search_locations(query: str, *, limit: int = 5, timeout: float = 8.0) -> tuple[SearchResult, ...]:
    normalized_query = " ".join(query.split()).strip()
    if len(normalized_query) < 2:
        raise ValueError("Search query must contain at least two characters.")
    limit = max(1, min(int(limit), 5))

    try:
        global _last_request_at
        with _request_lock:
            delay = PUBLIC_API_INTERVAL_S - (time.monotonic() - _last_request_at)
            if delay > 0:
                time.sleep(delay)
            try:
                response = requests.get(
                    NOMINATIM_SEARCH_URL,
                    params={
                        "q": normalized_query,
                        "format": "jsonv2",
                        "addressdetails": 0,
                        "limit": limit,
                    },
                    headers={
                        "User-Agent": "LoopTrack/0.2 location search",
                        "Accept-Language": "zh-TW,zh;q=0.9,en;q=0.7",
                    },
                    timeout=timeout,
                )
            finally:
                _last_request_at = time.monotonic()
        response.raise_for_status()
        payload = response.json()
    except (requests.RequestException, requests.JSONDecodeError, ValueError) as exc:
        raise GeocodingError("Unable to reach the location search service.") from exc

    if not isinstance(payload, list):
        raise GeocodingError("Location search returned an invalid response.")

    results: list[SearchResult] = []
    for item in payload:
        if not isinstance(item, dict):
            continue
        try:
            display_name = str(item["display_name"]).strip()
            latitude = float(item["lat"])
            longitude = float(item["lon"])
        except (KeyError, TypeError, ValueError):
            continue
        if display_name and -90 <= latitude <= 90 and -180 <= longitude <= 180:
            results.append(SearchResult(display_name, latitude, longitude))
    return tuple(results)
