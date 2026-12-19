# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 SrednaBG Contributors
#
# SrednaBG — contracts

"""Recompute the `hash` of a published zone catalog from its JSON alone.

The apps compare this hash to decide whether to download, so a catalog whose
hash does not match its content is one they may never fetch — or fetch forever.

The canonical form is every zone with **all** its fields, absent optional ones
as null, minus `last_verified` (it changes on every run without the data
changing), serialized with sorted keys. `exclude_none` drops the nulls from the
served file, which is why they have to be put back here first.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

_ZONE_OPTIONAL = ("road_latin", "road_type")
_ENDPOINT_OPTIONAL = ("km_marker", "settlement", "settlement_latin")
_LIMITS_OPTIONAL = ("truck", "bus", "motorcycle")
_EXCLUDED = ("last_verified",)


def _filled(obj: dict[str, Any], optional: tuple[str, ...]) -> dict[str, Any]:
    return {**dict.fromkeys(optional), **obj}


def catalog_hash(zones: list[dict[str, Any]]) -> str:
    canonical = []
    for zone in zones:
        full = _filled(zone, _ZONE_OPTIONAL)
        full["start"] = _filled(zone["start"], _ENDPOINT_OPTIONAL)
        full["end"] = _filled(zone["end"], _ENDPOINT_OPTIONAL)
        full["speed_limits"] = _filled(zone["speed_limits"], _LIMITS_OPTIONAL)
        canonical.append({k: v for k, v in full.items() if k not in _EXCLUDED})
    body = json.dumps(canonical, sort_keys=True, ensure_ascii=False)
    return f"sha256:{hashlib.sha256(body.encode('utf-8')).hexdigest()}"
