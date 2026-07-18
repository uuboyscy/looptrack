from __future__ import annotations

import unittest
from unittest.mock import Mock, patch

import routing
from routing import RoutingError, get_route


class RoutingTests(unittest.TestCase):
    def setUp(self) -> None:
        routing._get_route_cached.cache_clear()
        routing._last_request_at = 0.0

    @patch("routing.requests.get")
    def test_route_parsing_and_cache(self, request_get: Mock) -> None:
        response = Mock()
        response.json.return_value = {
            "code": "Ok",
            "routes": [{
                "distance": 1234.5,
                "duration": 600,
                "geometry": {"coordinates": [[121.5, 25.0], [121.51, 25.01]]},
            }],
        }
        request_get.return_value = response

        first = get_route([(25.0, 121.5), (25.01, 121.51)], profile="walking")
        second = get_route([(25.0, 121.5), (25.01, 121.51)], profile="walking")

        self.assertEqual(first.coordinates, [(25.0, 121.5), (25.01, 121.51)])
        self.assertEqual(first.distance_m, 1234.5)
        self.assertEqual(second, first)
        request_get.assert_called_once()
        self.assertIn("/routed-foot/route/v1/driving/", request_get.call_args.args[0])

    @patch("routing.requests.get")
    def test_invalid_service_payload_raises_routing_error(self, request_get: Mock) -> None:
        response = Mock()
        response.json.return_value = {"code": "NoRoute", "message": "No route"}
        request_get.return_value = response
        with self.assertRaisesRegex(RoutingError, "No route"):
            get_route([(25.0, 121.5), (25.01, 121.51)])

    def test_invalid_coordinate_is_rejected_before_network(self) -> None:
        with self.assertRaisesRegex(ValueError, "Latitude"):
            get_route([(95.0, 121.5), (25.01, 121.51)])

    def test_too_many_points_are_rejected(self) -> None:
        points = [(25.0, 121.0 + index / 1_000) for index in range(51)]
        with self.assertRaisesRegex(ValueError, "up to 50"):
            get_route(points)


if __name__ == "__main__":
    unittest.main()
