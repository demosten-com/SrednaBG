# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 SrednaBG Contributors
#
# SrednaBG — contracts

"""The zone data users get: the bundled snapshot, and the live feed.

Both are results of a pipeline this repo does not contain, so they are checked
from the outside — exactly as a client sees them.
"""

import json
import urllib.request
from pathlib import Path

import pytest

from contracts.catalog_hash import catalog_hash
from contracts.client_contract import contract_violations, version_violations

BUNDLE_DIR = Path(__file__).resolve().parents[2] / "backend" / "data"
API = "https://srednabg.com/api"
# Far below the real count; catches a collapsed catalog, not a closed section.
MIN_ZONES = 50


def _check_pair(catalog: dict, meta: dict) -> None:
    assert contract_violations(catalog) == []
    assert version_violations(meta) == []
    assert len(catalog["zones"]) >= MIN_ZONES
    assert catalog["hash"] == catalog_hash(catalog["zones"])
    assert (meta["hash"], meta["version"], meta["zone_count"]) == (
        catalog["hash"],
        catalog["version"],
        len(catalog["zones"]),
    )


def test_the_bundled_snapshot():
    _check_pair(
        json.loads((BUNDLE_DIR / "zones.json").read_text(encoding="utf-8")),
        json.loads((BUNDLE_DIR / "version.json").read_text(encoding="utf-8")),
    )


def test_bundled_zone_ids_are_unique():
    zones = json.loads((BUNDLE_DIR / "zones.json").read_text("utf-8"))["zones"]
    assert len({z["id"] for z in zones}) == len(zones)


def test_the_hash_notices_a_changed_limit_but_not_a_reverification():
    zones = json.loads((BUNDLE_DIR / "zones.json").read_text("utf-8"))["zones"]
    before = catalog_hash(zones)
    zones[0]["last_verified"] = "1999-01-01"
    assert catalog_hash(zones) == before
    zones[0]["speed_limits"]["car"] += 1
    assert catalog_hash(zones) != before


def _get(path: str) -> dict:
    request = urllib.request.Request(
        f"{API}/{path}", headers={"User-Agent": "SrednaBG-contract-check"}
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


@pytest.mark.network
def test_the_live_feed():
    _check_pair(_get("zones"), _get("version"))
