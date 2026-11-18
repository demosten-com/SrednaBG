# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 SrednaBG Contributors
#
# SrednaBG — scrapers

"""Shared geodesic helpers used across the scraper pipeline."""

import math

EARTH_RADIUS_M = 6371000


def haversine_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Haversine distance in meters between two points."""
    lat1_r, lat2_r = math.radians(lat1), math.radians(lat2)
    dlat = math.radians(lat2 - lat1)
    dlng = math.radians(lng2 - lng1)
    a = (
        math.sin(dlat / 2) ** 2
        + math.cos(lat1_r) * math.cos(lat2_r) * math.sin(dlng / 2) ** 2
    )
    return EARTH_RADIUS_M * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def bearing_deg(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Compute bearing in degrees from point 1 to point 2."""
    lat1_r = math.radians(lat1)
    lat2_r = math.radians(lat2)
    dlng = math.radians(lng2 - lng1)
    x = math.sin(dlng) * math.cos(lat2_r)
    y = math.cos(lat1_r) * math.sin(lat2_r) - math.sin(lat1_r) * math.cos(
        lat2_r
    ) * math.cos(dlng)
    bearing = math.degrees(math.atan2(x, y))
    return (bearing + 360) % 360


def polyline_length_m(centerline: list[list[float]]) -> float:
    """Total arc length (m) of a [[lat, lng], ...] polyline."""
    return sum(
        haversine_m(centerline[i - 1][0], centerline[i - 1][1],
                    centerline[i][0], centerline[i][1])
        for i in range(1, len(centerline))
    )


def point_to_polyline_m(lat: float, lng: float,
                        polyline: list[list[float]]) -> float:
    """Minimum distance (m) from a point to a [[lat, lng], ...] polyline.

    Uses a local equirectangular projection around the query point — accurate
    for the short (sub-km) distances this is used for. Returns ``inf`` for a
    polyline with fewer than two points.
    """
    if len(polyline) < 2:
        return float("inf")

    m_per_deg_lat = 111_320.0
    m_per_deg_lng = 111_320.0 * math.cos(math.radians(lat))

    def to_xy(plat: float, plng: float) -> tuple[float, float]:
        return ((plng - lng) * m_per_deg_lng, (plat - lat) * m_per_deg_lat)

    best = float("inf")
    for i in range(1, len(polyline)):
        ax, ay = to_xy(polyline[i - 1][0], polyline[i - 1][1])
        bx, by = to_xy(polyline[i][0], polyline[i][1])
        dx, dy = bx - ax, by - ay
        seg_len2 = dx * dx + dy * dy
        if seg_len2 == 0:
            t = 0.0
        else:
            t = max(0.0, min(1.0, (-ax * dx + -ay * dy) / seg_len2))
        cx, cy = ax + t * dx, ay + t * dy  # closest point on segment
        best = min(best, math.hypot(cx, cy))  # query point is the origin (0, 0)
    return best


def polyline_retrace_spans(
    polyline: list[list[float]],
    near_m: float = 25.0,
    min_arc_gap_m: float = 300.0,
) -> list[tuple[int, int]]:
    """Places where a polyline comes back over road it has already covered.

    Returns ``(i, j)`` pairs: vertex ``i`` lies within ``near_m`` of the earlier
    segment ``j → j+1``, with more than ``min_arc_gap_m`` of arc between that
    segment's end and vertex ``i``. An honest road line returns ``[]``.

    The arc gap is what separates a retrace from ordinary geometry: adjacent
    vertices are always "near" each other, and a short backwards stub at a
    terminal (an opening jog of ~100 m) is a different, much smaller defect
    that must not trip this. ``near_m`` spans a dual carriageway, so a line
    drawn out on one side and back on the other is caught too.

    Point-to-*segment*, not vertex-to-vertex, so a sparse straight line whose
    vertices are kilometres apart is still caught. Local equirectangular
    projection (accurate to well under ``near_m`` over a zone's extent). The
    inner scan skips ahead by the triangle inequality — a point ``d`` away from
    a segment cannot be within ``near_m`` of anything less than ``d - near_m``
    of arc further on — so a clean line costs close to linear time.
    """
    n = len(polyline)
    if n < 3:
        return []

    m_per_deg_lat = 111_320.0
    m_per_deg_lng = 111_320.0 * math.cos(math.radians(polyline[0][0]))
    xs = [(p[1] - polyline[0][1]) * m_per_deg_lng for p in polyline]
    ys = [(p[0] - polyline[0][0]) * m_per_deg_lat for p in polyline]
    arc = [0.0]
    for k in range(1, n):
        arc.append(arc[-1] + math.hypot(xs[k] - xs[k - 1], ys[k] - ys[k - 1]))

    hits: list[tuple[int, int]] = []
    for i in range(2, n):
        px, py = xs[i], ys[i]
        limit = arc[i] - min_arc_gap_m  # segment j qualifies while arc[j+1] < limit
        j = 0
        while j + 1 < i and arc[j + 1] < limit:
            ax, ay = xs[j], ys[j]
            dx, dy = xs[j + 1] - ax, ys[j + 1] - ay
            seg_len2 = dx * dx + dy * dy
            if seg_len2 == 0:
                t = 0.0
            else:
                t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / seg_len2))
            d = math.hypot(px - (ax + t * dx), py - (ay + t * dy))
            if d <= near_m:
                hits.append((i, j))
                j += 1
                continue
            # Nothing before arc[j+1] + (d - near_m) can be close enough.
            reach = arc[j + 1] + (d - near_m)
            j += 1
            while j + 1 < i and arc[j + 1] < reach:
                j += 1
    return hits
