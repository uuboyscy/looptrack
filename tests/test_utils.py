from __future__ import annotations

import math
import unittest

from utils import (
    closest_distance_m,
    decode_share_route,
    deserialize_gpx,
    encode_share_route,
    haversine_meters,
    reduce_coordinates,
    serialize_gpx,
    waypoint_label,
)


class GeoMathTests(unittest.TestCase):
    def test_haversine_known_distance(self) -> None:
        taipei_101 = (25.033968, 121.564468)
        taipei_main_station = (25.047924, 121.517081)
        self.assertAlmostEqual(haversine_meters(taipei_101, taipei_main_station), 5_027, delta=40)

    def test_distance_to_middle_of_segment(self) -> None:
        route = [(25.0, 121.0), (25.0, 121.02)]
        point = (25.001, 121.01)
        distance = closest_distance_m(point, route)
        self.assertAlmostEqual(distance, 111.2, delta=2)

    def test_empty_polyline_is_infinite(self) -> None:
        self.assertTrue(math.isinf(closest_distance_m((0, 0), [])))


class FormatTests(unittest.TestCase):
    def test_waypoint_labels_continue_after_z(self) -> None:
        self.assertEqual(waypoint_label(0), "A")
        self.assertEqual(waypoint_label(25), "Z")
        self.assertEqual(waypoint_label(26), "AA")


class GpxTests(unittest.TestCase):
    def test_gpx_round_trip(self) -> None:
        points = [(25.033968, 121.564468), (25.0375, 121.5637), (25.033968, 121.564468)]
        encoded = serialize_gpx(points, name="Morning loop")
        self.assertIn(b"Morning loop", encoded)
        decoded = deserialize_gpx(encoded)
        self.assertEqual(decoded, points)

    def test_gpx_route_points_without_namespace(self) -> None:
        payload = '<gpx><rte><rtept lat="25" lon="121"/><rtept lat="25.1" lon="121.1"/></rte></gpx>'
        self.assertEqual(deserialize_gpx(payload), [(25.0, 121.0), (25.1, 121.1)])

    def test_gpx_rejects_entities(self) -> None:
        payload = '<!DOCTYPE gpx [<!ENTITY x "bad">]><gpx><wpt lat="0" lon="0"/></gpx>'
        with self.assertRaisesRegex(ValueError, "DTD"):
            deserialize_gpx(payload)

    def test_dense_route_reduction_keeps_endpoints(self) -> None:
        points = [(25.0, 121.0 + index / 10_000) for index in range(100)]
        reduced = reduce_coordinates(points, limit=10)
        self.assertEqual(len(reduced), 10)
        self.assertEqual(reduced[0], points[0])
        self.assertEqual(reduced[-1], points[-1])


class ShareRouteTests(unittest.TestCase):
    def test_share_route_round_trip(self) -> None:
        points = [(25.0339681, 121.5644681), (25.04, 121.57)]
        token = encode_share_route(points, "running")
        decoded_points, profile = decode_share_route(token)
        self.assertEqual(profile, "running")
        self.assertEqual(decoded_points, [(25.033968, 121.564468), (25.04, 121.57)])

    def test_invalid_share_route_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            decode_share_route("not-a-route")


if __name__ == "__main__":
    unittest.main()
