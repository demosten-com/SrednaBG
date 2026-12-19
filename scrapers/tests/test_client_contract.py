# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 SrednaBG Contributors
#
# SrednaBG — scrapers

"""The publish gate that keeps /api/zones consumable by the shipped 1.x apps.

The fixture-driven cases are the load-bearing ones: they assert that each rule
in `contracts/wire-v1.json` actually rejects a payload violating it, and that a
compliant payload passes. A gate nobody has watched reject anything is a gate
you are trusting on faith — and the fleet has no second line of defence.
"""

import json
from pathlib import Path

import pytest

from src.client_contract import (
    ContractError,
    contract_violations,
    load_manifest,
)

FIXTURES = Path(__file__).parent.parent / "contracts" / "fixtures"


def _fixture(name: str) -> dict:
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


class TestManifest:
    def test_only_published_versions_are_enforced(self):
        """v1.0.1-v1.0.3 are tags that never reached a store, so they impose no
        obligation. Listing them would block publishes to protect nobody."""
        versions = {c["version"] for c in load_manifest()}
        assert versions == {"1.0.4", "1.1.0", "2.0.0"}

    def test_every_client_resolves_a_contract(self):
        for client in load_manifest():
            assert client["_contract"]["name"], client["version"]

    def test_a_missing_manifest_fails_loudly(self, tmp_path):
        """Never 'no contracts loaded, therefore no violations'."""
        with pytest.raises(ContractError):
            load_manifest(tmp_path)


class TestCompliantPayload:
    def test_a_good_payload_has_no_violations(self):
        assert contract_violations(_fixture("compliant")) == []

    def test_the_shipped_data_satisfies_every_published_client(self):
        data = json.loads(
            (Path(__file__).parent.parent / "data" / "zones.json").read_text("utf-8")
        )
        assert contract_violations(data) == []


class TestEveryRuleIsProved:
    """One case per constraint in wire-v1.json. If you add a rule, add a case —
    an unproved rule is indistinguishable from a typo."""

    @pytest.mark.parametrize(
        "fixture,expected",
        [
            ("violation-missing-limits", "speed_limits is missing required key"),
            ("violation-empty-centerline", "centerline has 0 point(s)"),
            ("violation-short-point", "fewer than 2 coordinates"),
            ("violation-zero-endpoint", "(0, 0) placeholder"),
            ("violation-zero-distance", "distance_m is 0"),
            ("violation-zero-limit", "speed_limits.truck is 0"),
            ("violation-missing-key", "missing required key 'description'"),
        ],
    )
    def test_violation_is_rejected(self, fixture, expected):
        errors = contract_violations(_fixture(fixture))
        assert errors, f"{fixture} was accepted — the rule is not enforced"
        assert any(expected in e for e in errors), (
            f"{fixture} was rejected, but for the wrong reason: {errors}"
        )

    def test_every_violation_names_the_clients_it_breaks(self):
        errors = contract_violations(_fixture("violation-missing-limits"))
        # Derived from the manifest, not hardcoded: a newly published client
        # must show up in the message without anyone remembering to edit here.
        expected = {c["version"] for c in load_manifest() if c["feed"] == 1}
        assert all(all(v in e for v in expected) for e in errors), errors

    def test_every_constraint_in_the_contract_has_a_fixture(self):
        """Tripwire: a rule added without a fixture proving it fails here."""
        contract = load_manifest()[0]["_contract"]
        rule_ids = {c["id"] for c in contract["constraints"]}
        covered = {
            "centerline-min-points",
            "centerline-point-arity",
            "endpoints-not-null-island",
            "distance-positive",
            "limits-positive",
        }
        assert rule_ids == covered, (
            "contracts/wire-v1.json changed — add a fixture under "
            "contracts/fixtures/ and a case above for each new rule"
        )


class TestUnknownRuleIsNotSilentlySkipped:
    def test_an_unrecognized_rule_is_reported(self, tmp_path):
        contract = {
            "name": "bogus",
            "response": {"required": {"version": "string", "hash": "string",
                                      "zones": "array"}},
            "zone": {"required": {}, "optional": {}},
            "endpoint": {"required": {}, "optional": {}},
            "speed_limits": {"required": {}, "optional": {}},
            "constraints": [{"id": "future-rule", "rule": "not_implemented_yet"}],
        }
        (tmp_path / "c.json").write_text(json.dumps(contract), encoding="utf-8")
        (tmp_path / "manifest.json").write_text(
            json.dumps({
                "feeds": [{"version": 1, "status": "active"}],
                "clients": [{"version": "9.9.9", "status": "live", "feed": 1,
                             "contract": "c.json"}],
            }),
            encoding="utf-8",
        )
        errors = contract_violations(_fixture("compliant"), contracts_dir=tmp_path)
        assert any("unknown constraint rule" in e for e in errors), errors
