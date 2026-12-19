# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 SrednaBG Contributors
#
# SrednaBG — qa

"""Unit tests for the self-retracing-centerline tripwire (`zones.geometry`).

Pure logic, no device. The shape under test is the one BG TOLL's map shipped
for Път I-4 Омуртаг – Моравица in 2026-11: the line leaves the camera, comes
back past it, and leaves again.
"""

import copy
import unittest
from unittest import mock

import _paths  # noqa: F401

from qa import geo, zone_source
from qa.assertions import AssertionFailure
from qa.scenarios import catalog_geometry
from qa.scenarios.edge import jog_start_measured as jog


def _retraced(zone: dict, out_m: float = 1100.0) -> dict:
    """`zone` with its first `out_m` of centerline driven out, back, and out again."""
    cl = zone["centerline"]
    acc, k = 0.0, 1
    while k < len(cl) - 1 and acc < out_m:
        acc += geo.haversine_m(*cl[k - 1], *cl[k])
        k += 1
    bad = copy.deepcopy(zone)
    bad["centerline"] = cl[:k] + cl[k - 2::-1] + cl[1:]
    return bad


def _eastbound_zone(zone_id: str, lat: float, jog_m: float = 0.0) -> dict:
    """A made-up ~12 km zone running due east, whose centerline first reaches
    `jog_m` behind the entry camera. Synthetic because the served catalog can
    stop containing a jogged zone at any refresh."""
    camera = (lat, 23.0)
    jog_points = [geo.destination_point(*camera, 270.0, jog_m)] if jog_m else []
    road = [(lat, 23.0 + i * 0.005) for i in range(1, 30)]
    cl = [list(p) for p in [camera, *jog_points, *road]]
    return {
        "id": zone_id,
        "start": {"lat": cl[0][0], "lng": cl[0][1]},
        "end": {"lat": cl[-1][0], "lng": cl[-1][1]},
        "centerline": cl,
    }


class RetraceSpanTests(unittest.TestCase):
    def test_straight_line_is_clean(self):
        line = [(42.0, 23.0 + i * 0.01) for i in range(20)]
        self.assertEqual(geo.polyline_retrace_spans(line), [])

    def test_out_and_back_is_found(self):
        out = [(42.0, 23.0 + i * 0.005) for i in range(5)]   # ~1.6 km east
        line = out + out[-2::-1] + [(42.0, 23.0 + i * 0.005) for i in range(1, 30)]
        self.assertTrue(geo.polyline_retrace_spans(line))

    def test_return_leg_between_sparse_vertices_is_found(self):
        # No vertex of the return leg coincides with an outbound vertex.
        line = [(42.0, 23.00), (42.0, 23.04), (42.0, 23.02), (42.0, 23.30)]
        self.assertTrue(geo.polyline_retrace_spans(line))

    def test_short_backwards_jog_is_not_a_retrace(self):
        # ISSUE-001: ~120 m behind the camera, then forward. Under the arc gap.
        line = [(42.0, 23.0), (42.0, 22.9985), (42.0, 23.001), (42.0, 23.3)]
        self.assertEqual(geo.polyline_retrace_spans(line), [])

    def test_too_few_points(self):
        self.assertEqual(geo.polyline_retrace_spans([(42.0, 23.0), (42.0, 23.1)]), [])


class CatalogGeometryTests(unittest.TestCase):
    def setUp(self):
        self.zones = copy.deepcopy(zone_source.zones_by_id())

    def _run(self, zones: dict) -> None:
        with mock.patch.object(zone_source, "zones_by_id", return_value=zones):
            catalog_geometry.build().steps[0](mock.Mock())

    def test_bundled_catalog_is_clean(self):
        self._run(self.zones)

    def test_retraced_zone_fails_by_name_with_the_measured_excursion(self):
        victim = sorted(self.zones)[0]
        self.zones[victim] = _retraced(self.zones[victim])
        with self.assertRaises(AssertionFailure) as cm:
            self._run(self.zones)
        message = str(cm.exception)
        self.assertIn(victim, message)
        self.assertIn("re-covers arc", message)
        self.assertIn("catalog defect", message)
        # Only the broken zone is named.
        self.assertNotIn(sorted(self.zones)[1] + " (", message)


class JogZoneSelectionTests(unittest.TestCase):
    def test_a_retraced_zone_is_never_the_jog_zone(self):
        """A retraced line whose out-leg starts backwards out-jogs every honest
        zone (it is what `i4-04-west` did) — and must still not be picked."""
        honest, victim = "jogged-01-east", "retraced-01-east"
        zones = {
            honest: _eastbound_zone(honest, 42.0, jog_m=80.0),
            victim: _eastbound_zone(victim, 42.5),
        }
        with mock.patch.object(zone_source, "zones_by_id", return_value=zones):
            self.assertEqual(jog.longest_jog_zone()["id"], honest)
            bad = _retraced(zones[victim])
            # Prepend a 140 m stub behind the camera so its jog is the longest.
            cl = jog._oriented_centerline(bad)
            back = (jog._forward_bearing_at_start(cl) + 180) % 360
            stub = geo.destination_point(cl[0][0], cl[0][1], back, 140.0)
            bad["centerline"] = [list(cl[0]), list(stub)] + [list(p) for p in cl]
            zones[victim] = bad
            self.assertGreater(jog.jog_length_m(bad), jog.jog_length_m(zones[honest]))
            self.assertTrue(catalog_geometry.is_retraced(bad))
            self.assertEqual(jog.longest_jog_zone()["id"], honest)


if __name__ == "__main__":
    unittest.main()
