# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 SrednaBG Contributors
#
# SrednaBG — qa

"""Dense short-segment zone: a single clean traversal, no integrator-drift exit.

Regression for the qa/feed-zone.sh bug. A zone whose centerline is densely
sampled with segments far shorter than the per-second travel distance
(struma-02-south: 71 of 101 segments under 30 m) used to break the engine when
driven with a constant reported speed: the speed×time distance integrator
over-counted (it credited speed×interval per fix while the car physically moved
a shorter sub-segment), so `distanceTraveled` raced ahead of the true position.
The old engine then (a) collapsed the "max for remainder" to 0 km/h mid-zone
once the integrator passed the zone distance, and (b) tripped the
`distanceTraveled >= distanceM * 1.1` exit, immediately re-matching the same
zone as a mid-zone cold-start and resetting the stats — surfacing as
"zone ended → instantly re-enters, average starts over".

The fix sources the remaining distance and the exit decision from the polyline
projection (drift-free) instead of the integrator. This scenario reproduces the
exact bug input — constant speed via `feed_point`, fixes placed on the raw
(uneven) centerline vertices — and asserts the zone is entered exactly once and
exited exactly once.
"""

from __future__ import annotations

import math
import time

from ... import device as device_mod
from ... import geo
from ...assertions import AssertionFailure
from ...events import ZoneStateChange
from ...runner import RunContext, Scenario, step_lambda
from ._helpers import load_zone, resolve_zone, scenario_setup, scenario_teardown

ZONE = "dense_centerline"
SPEED_MS = 30.0          # 108 km/h, under the 140 limit; > avg segment so the
                         # old integrator over-counts at the 1 Hz feed cadence.
INTERVAL_S = 1.0


STEP_M = SPEED_MS * INTERVAL_S  # ground one fix covers at the reported speed


def _densify(pts: list[tuple[float, float]], max_step_m: float) -> list[tuple[float, float]]:
    """Split every segment longer than `max_step_m` into equal sub-steps.

    Segments already shorter stay exactly as authored. Those raw short segments
    are what reproduce the integrator over-count, so they must not be resampled.
    """
    out = [pts[0]]
    for a, b in zip(pts, pts[1:]):
        seg = geo.haversine_m(*a, *b)
        if seg > max_step_m:
            n = math.ceil(seg / max_step_m)
            brg = geo.bearing_deg(*a, *b)
            out.extend(geo.destination_point(*a, brg, seg * k / n) for k in range(1, n))
        out.append(b)
    return out


def _build_fixes(zone_id: str) -> list[tuple[float, float, float]]:
    """(lat, lng, bearing) per fix: 4 approach points then every raw centerline
    vertex — deliberately uneven spacing to reproduce the integrator over-count.

    No two consecutive fixes may be further apart than `STEP_M`. The over-count
    only needs segments *shorter* than a fix's travel, and a longer one makes
    the trace physically impossible. It also makes the entry flaky: a zone that
    opens with a long first segment (struma-03-south: 263 m) leaves exactly
    one fix, the one on the start vertex, inside `START_WITNESS_ARC_M` (200 m).
    The app's 2 s near-zone cadence forwards only every other 1 Hz fix, so
    whether that fix survived was a coin flip. When it was dropped, the first
    fix the engine saw sat 263 m in and the zone correctly opened `Unmeasured`
    (iOS, nightly run 44434329650). At ≤ `STEP_M` spacing, a forwarded fix
    always lands within 2 × `STEP_M` of the start."""
    zone = load_zone(zone_id)
    cl = [(p[0], p[1]) for p in zone["centerline"]]
    # Orient start -> end so we drive the zone's signed direction.
    start = (zone["start"]["lat"], zone["start"]["lng"])
    if geo.haversine_m(*cl[0], *start) > geo.haversine_m(*cl[-1], *start):
        cl = cl[::-1]

    entry_bearing = geo.bearing_deg(cl[0][0], cl[0][1], cl[1][0], cl[1][1])
    approach = [
        geo.destination_point(cl[0][0], cl[0][1], (entry_bearing + 180) % 360, STEP_M * k)
        for k in (4, 3, 2, 1)
    ]
    pts = _densify(approach + cl, STEP_M)

    fixes: list[tuple[float, float, float]] = []
    for i in range(len(pts)):
        nxt = pts[i + 1] if i + 1 < len(pts) else pts[i]
        brg = geo.bearing_deg(pts[i][0], pts[i][1], nxt[0], nxt[1]) if nxt != pts[i] else entry_bearing
        fixes.append((pts[i][0], pts[i][1], brg))
    return fixes


def build() -> Scenario:
    zone_id = resolve_zone(ZONE)
    fixes = _build_fixes(zone_id)
    drive_s = len(fixes) * INTERVAL_S

    def setup(ctx: RunContext) -> None:
        scenario_setup(ctx, settings_id="S1")

    def drive(ctx: RunContext) -> None:
        d = device_mod.current()
        next_slot = time.monotonic()
        for lat, lng, brg in fixes:
            delay = next_slot - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            d.feed_point(lat, lng, SPEED_MS, brg)
            next_slot += INTERVAL_S

    def asserts(ctx: RunContext) -> None:
        # Drain every zone-state transition emitted during the drive.
        changes: list[ZoneStateChange] = []
        settle = 4.0
        deadline = time.monotonic() + settle
        while time.monotonic() < deadline:
            try:
                ev = ctx.obs.queue.get(timeout=0.2)
            except Exception:
                continue
            if isinstance(ev, ZoneStateChange):
                changes.append(ev)
                deadline = time.monotonic() + settle

        entries = [e for e in changes if e.new == "InZone" and e.prev != "InZone"]
        exits = [e for e in changes if e.new == "Exiting"]

        if not entries:
            raise AssertionFailure(
                f"never entered zone {zone_id} (transitions: "
                f"{[(e.prev, e.new) for e in changes]})", ctx.obs)
        # The bug produced a second entry (Exiting -> InZone re-match) and a
        # second Exiting mid-zone. A clean traversal has exactly one of each.
        if len(entries) != 1:
            raise AssertionFailure(
                f"expected a single uninterrupted traversal of {zone_id}, but it was "
                f"entered {len(entries)}× — integrator-drift exit + mid-zone re-entry "
                f"regressed. Transitions: {[(e.prev, e.new) for e in changes]}", ctx.obs)
        if len(exits) > 1:
            raise AssertionFailure(
                f"expected one clean exit of {zone_id}, saw {len(exits)} (spurious "
                f"mid-zone exit). Transitions: {[(e.prev, e.new) for e in changes]}",
                ctx.obs)

    return Scenario(
        zone_ids=(zone_id,),
        name="edge.dense_centerline",
        steps=[
            step_lambda("setup", setup),
            step_lambda("drive_dense_zone", drive),
            step_lambda("asserts", asserts),
        ],
        teardown=scenario_teardown,
        timeout_s=drive_s + 90,
    )
