from __future__ import annotations

import unittest
from unittest.mock import Mock, patch

import geocoding
from geocoding import search_locations


class GeocodingTests(unittest.TestCase):
    def setUp(self) -> None:
        search_locations.cache_clear()
        geocoding._last_request_at = 0.0

    @patch("geocoding.requests.get")
    def test_search_parsing_and_cache(self, request_get: Mock) -> None:
        response = Mock()
        response.json.return_value = [
            {"display_name": "台北 101", "lat": "25.033968", "lon": "121.564468"},
        ]
        request_get.return_value = response

        first = search_locations(" 台北   101 ")
        second = search_locations(" 台北   101 ")

        self.assertEqual(first[0].display_name, "台北 101")
        self.assertEqual(first[0].latitude, 25.033968)
        self.assertEqual(second, first)
        request_get.assert_called_once()

    def test_short_query_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "two characters"):
            search_locations("A")

    @patch("geocoding.requests.get")
    def test_malformed_items_are_skipped(self, request_get: Mock) -> None:
        response = Mock()
        response.json.return_value = [
            {"display_name": "Missing coordinates"},
            {"display_name": "Valid", "lat": "25", "lon": "121"},
        ]
        request_get.return_value = response
        self.assertEqual(len(search_locations("valid place")), 1)


if __name__ == "__main__":
    unittest.main()
