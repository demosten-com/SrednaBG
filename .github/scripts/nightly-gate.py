#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 SrednaBG Contributors
#
# SrednaBG — CI

"""Run the nightly only when there is something it hasn't passed on yet.

What the nightly tests is a pair: this commit, driven over the served zone
catalog. Once that pair is green, another five hours on the Mac mini can only
repeat the answer. So a green nightly leaves a marker for its pair, and the
scheduled run is skipped when the marker for tonight's pair already exists.

The marker is a commit status, `qa-nightly/zones-<hash>`: it sits on the very
commit it vouches for, never expires, and is written with the workflow's own
token. Only a pass is recorded, so a failed or cancelled night is retried.

Both commands run on a GitHub-hosted runner; the Mac mini never holds a token
that can write to the repo.

    nightly-gate.py check     # writes run=true|false to $GITHUB_OUTPUT
    nightly-gate.py record    # marks $GITHUB_SHA + $ZONES_HASH as passed

`check` fails open: if the feed or GitHub can't be read, the nightly runs. A
broken gate must cost a redundant night, never silently switch QA off.
"""

from __future__ import annotations

import json
import os
import re
import sys
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

from qa import zone_source  # noqa: E402 — needs the repo root on sys.path

_HASH_RE = re.compile(r"sha256:[0-9a-f]{64}")
_HASH_PREFIX_LEN = 12  # same shortening as the harness's live-<hash> GPX caches
_HTTP_TIMEOUT_S = 30.0


def marker(zones_hash: str) -> str:
    """The commit-status context that means "passed on this catalog"."""
    if not _HASH_RE.fullmatch(zones_hash):
        raise ValueError(f"not a zone catalog hash: {zones_hash!r}")
    return f"qa-nightly/zones-{zones_hash.removeprefix('sha256:')[:_HASH_PREFIX_LEN]}"


def _github(path: str, body: dict | None = None):
    """GET `path` under this repo, or POST `body` to it."""
    api = os.environ.get("GITHUB_API_URL", "https://api.github.com")
    request = urllib.request.Request(
        f"{api}/repos/{os.environ['GITHUB_REPOSITORY']}/{path}",
        data=None if body is None else json.dumps(body).encode(),
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}",
        },
    )
    with urllib.request.urlopen(request, timeout=_HTTP_TIMEOUT_S) as resp:
        return json.load(resp)


def already_passed(sha: str, context: str) -> bool:
    page = 1
    while True:
        statuses = _github(f"commits/{sha}/statuses?per_page=100&page={page}")
        if any(s["context"] == context and s["state"] == "success" for s in statuses):
            return True
        if len(statuses) < 100:
            return False
        page += 1


def _append(env_name: str, line: str) -> None:
    if os.environ.get(env_name):
        with open(os.environ[env_name], "a", encoding="utf-8") as f:
            f.write(line + "\n")


def check() -> int:
    try:
        sha = os.environ["GITHUB_SHA"]
        zones_hash = zone_source.fetch_version()["hash"]
        run = not already_passed(sha, marker(zones_hash))
        pair = f"commit `{sha[:7]}` with zone data `{zones_hash}`"
        reason = (f"Nightly runs: no pass recorded yet for {pair}." if run
                  else f"Nightly skipped: already passed for {pair}.")
    except Exception as e:  # fail open, whatever went wrong — see the docstring
        run = True
        reason = f"Nightly runs: could not tell whether it is needed ({type(e).__name__}: {e})."
        # An annotation, because a gate that fails open every night looks
        # exactly like one that was never added.
        print(f"::warning title=Nightly gate::{' '.join(reason.split())}")
    print(reason)
    _append("GITHUB_STEP_SUMMARY", reason)
    _append("GITHUB_OUTPUT", f"run={'true' if run else 'false'}")
    return 0


def record() -> int:
    sha = os.environ["GITHUB_SHA"]
    zones_hash = os.environ.get("ZONES_HASH", "")
    context = marker(zones_hash)
    _github(f"statuses/{sha}", {
        "state": "success",
        "context": context,
        "description": f"Nightly QA passed on {zones_hash}",
        "target_url": os.environ["RUN_URL"],
    })
    print(f"Recorded {context} on {sha[:7]}.")
    return 0


if __name__ == "__main__":
    commands = {"check": check, "record": record}
    if len(sys.argv) != 2 or sys.argv[1] not in commands:
        sys.exit("usage: nightly-gate.py check|record")
    sys.exit(commands[sys.argv[1]]())
