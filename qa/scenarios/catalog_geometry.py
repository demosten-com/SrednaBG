# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 SrednaBG Contributors
#
# SrednaBG — qa

"""The catalog under test must not contain a centerline that retraces itself.

The 2026-11 defect this guards: BG TOLL's own map drew Път I-4 Омуртаг –
Моравица as camera → 1.15 km along the road → U-turn → back past the camera →
off again for real. Published verbatim (`i4-04-west`, and reversed as
`i4-04-east`), the zone parsed and rendered fine on every client, and was wrong
in ways no decode check sees:

* `distance_m` was the inflated arc — 30.89 km for a 28.74 km section.
* The remaining distance dropped 2.1 km in a single fix, where the projection
  snapped from the outbound leg to the post-excursion one.
* At the entry camera the nearest segment could be the *return* leg, whose
  heading is backwards, so the pending entry was dropped and the traversal
  reopened past `START_WITNESS_ARC_M` — `Unmeasured` instead of `InZone`.

The nightly did go red on it, but through `edge.jog_start_measured`, which had
picked that zone for its 101 m opening jog and then blamed the witness
threshold. This is the check that names the real cause: it runs no drive and
touches no device — it reads the catalog every drive scenario after it is built
from, and fails once, by zone id, with the measured excursion. Scenarios that
choose a zone by its geometry (`longest_jog_zone`) skip retraced zones, so the
defect costs exactly this one red line.

The scraper excises such lines and refuses to publish one it cannot repair
(`validator.repair_centerline_retrace`, `output.geometry_errors`); this is the
harness's independent reading of what actually got served.
"""

from __future__ import annotations

from .. import geo, zone_source
from ..assertions import AssertionFailure
from ..runner import RunContext, Scenario, step_lambda

NAME = "zones.geometry"


def retrace_spans(zone: dict) -> list[tuple[int, int]]:
    return geo.polyline_retrace_spans(zone["centerline"])


def is_retraced(zone: dict) -> bool:
    return bool(retrace_spans(zone))


def describe_retrace(zone: dict) -> str:
    """One line a human can act on: where the line re-covers itself, and what
    it does to the published length."""
    cl = zone["centerline"]
    arc = [0.0]
    for a, b in zip(cl, cl[1:]):
        arc.append(arc[-1] + geo.haversine_m(a[0], a[1], b[0], b[1]))
    spans = retrace_spans(zone)
    again = (min(arc[i] for i, _ in spans), max(arc[i] for i, _ in spans))
    first = (min(arc[j] for _, j in spans), max(arc[j + 1] for _, j in spans))
    return (f"{zone['id']} ({zone.get('description', '?')}): arc "
            f"{again[0]:.0f}–{again[1]:.0f} m re-covers arc "
            f"{first[0]:.0f}–{first[1]:.0f} m; published distance_m "
            f"{zone['distance_m']}")


def build() -> Scenario:
    def check(ctx: RunContext) -> None:
        retraced = [z for z in zone_source.zones_by_id().values() if is_retraced(z)]
        if retraced:
            raise AssertionFailure(
                f"{len(retraced)} zone(s) of the catalog under test "
                f"({zone_source.describe()}) have a centerline that retraces "
                f"itself — a catalog defect: distance_m is inflated by the "
                f"excursion, the remaining distance jumps mid-zone, and entry "
                f"at the camera can match the backwards return leg. Fix it in "
                f"the scraper (validator.repair_centerline_retrace) and "
                f"re-publish. "
                + "; ".join(describe_retrace(z) for z in sorted(retraced, key=lambda z: z["id"]))
            )

    return Scenario(name=NAME, steps=[step_lambda("no_centerline_retraces_itself", check)],
                    timeout_s=30)
