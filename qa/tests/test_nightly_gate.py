# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 SrednaBG Contributors
#
# SrednaBG — qa

"""The nightly is skipped only for a commit + catalog pair that already passed."""

import contextlib
import importlib.util
import io
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import _paths  # noqa: F401


SCRIPT = Path(__file__).resolve().parents[2] / ".github/scripts/nightly-gate.py"
spec = importlib.util.spec_from_file_location("nightly_gate", SCRIPT)
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)

SHA = "e45c456" + "0" * 33
HASH_A = "sha256:" + "a" * 64
HASH_B = "sha256:" + "b" * 64


class FakeGitHub:
    """Commit statuses, in memory, behind the gate's one HTTP helper."""

    def __init__(self):
        self.statuses = {}

    def __call__(self, path, body=None):
        if body is not None:
            sha = path.removeprefix("statuses/")
            self.statuses.setdefault(sha, []).insert(0, body)
            return body
        sha, query = path.removeprefix("commits/").split("/statuses?per_page=100&page=")
        start = (int(query) - 1) * 100
        return self.statuses.get(sha, [])[start:start + 100]


class NightlyGate(unittest.TestCase):
    def setUp(self):
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.output = tmp / "output"
        self.github = FakeGitHub()
        self.enterContext(patch.object(gate, "_github", self.github))
        self.enterContext(patch.dict(os.environ, {
            "GITHUB_SHA": SHA, "GITHUB_OUTPUT": str(self.output),
            "RUN_URL": "https://example.invalid/run",
        }, clear=True))

    def check(self, served=HASH_A, sha=SHA):
        """(does the nightly run, what the gate printed)"""
        self.output.unlink(missing_ok=True)
        log = io.StringIO()
        feed = (patch.object(gate.zone_source, "fetch_version", side_effect=served)
                if isinstance(served, Exception) else
                patch.object(gate.zone_source, "fetch_version",
                             return_value={"hash": served}))
        with feed, patch.dict(os.environ, {"GITHUB_SHA": sha}), \
                contextlib.redirect_stdout(log):
            self.assertEqual(gate.check(), 0)
        return {"run=true\n": True, "run=false\n": False}[self.output.read_text()], log.getvalue()

    def record(self, tested=HASH_A):
        with patch.dict(os.environ, {"ZONES_HASH": tested}), \
                contextlib.redirect_stdout(io.StringIO()):
            gate.record()

    def test_runs_until_the_pair_has_passed_then_skips(self):
        self.assertTrue(self.check()[0])
        self.record()
        self.assertFalse(self.check()[0])

    def test_new_zone_data_runs_again(self):
        self.record(HASH_A)
        self.assertTrue(self.check(HASH_B)[0])

    def test_new_commit_runs_again(self):
        self.record()
        self.assertTrue(self.check(sha="f" * 40)[0])

    def test_other_statuses_on_the_commit_are_not_a_pass(self):
        self.github.statuses[SHA] = [
            {"context": "something-else", "state": "success"},
            {"context": gate.marker(HASH_A), "state": "failure"},
        ]
        self.assertTrue(self.check()[0])

    def test_pass_is_found_past_the_first_page(self):
        self.record()
        self.github.statuses[SHA][:0] = [{"context": "x", "state": "success"}] * 100
        self.assertFalse(self.check()[0])

    def test_unreadable_feed_or_github_runs_the_nightly_and_says_so(self):
        self.record()
        run, log = self.check(served=OSError("feed down"))
        self.assertTrue(run)
        self.assertIn("::warning", log)
        with patch.object(gate, "_github", side_effect=OSError("api down")):
            run, log = self.check()
        self.assertTrue(run)
        self.assertIn("::warning", log)

    def test_malformed_hash_runs_the_nightly_and_is_never_recorded(self):
        self.assertTrue(self.check(served="")[0])
        with self.assertRaises(ValueError):
            self.record(tested="")
        self.assertEqual(self.github.statuses, {})


if __name__ == "__main__":
    unittest.main()
