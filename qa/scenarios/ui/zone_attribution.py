# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 SrednaBG Contributors
#
# SrednaBG — qa

"""The zone-data credit line in About: built-in until served, then the served
text, in the language of the UI around it.

The server can change this line between app releases (`attribution` in
`/api/version`), so the app must show what it was last sent, follow a language
switch, and go back to its own text when the server stops sending one. Driven
through the debug keys, which call the setter the sync path uses, because the
live text may equal the built-in one and would then prove nothing.

Android-only, like the rest of the ui suite. The iOS row carries the same
identifier (`about-zone-data`).
"""

from __future__ import annotations

import time

from ... import adb
from ... import device as device_mod
from ... import settings, uiauto
from ...assertions import AssertionFailure, expect_crash_free
from ...runner import RunContext, Scenario, step_lambda
from ...ui import UiRecorder

ROW_ID = "about-zone-data"
KEYS = {"bg": "zone_attribution_bg", "en": "zone_attribution_en"}
BUILT_IN = {
    "bg": "Данни за зони: официални публични източници",
    "en": "Zone data: official public sources",
}
SERVED = {"bg": "Данни за зони: проба едно", "en": "Zone data: sample one"}
TIMEOUT_S = 20.0


def _await_text(ctx: RunContext, expected: str) -> None:
    """Wait for the row to read ``expected``, scrolling down to it as needed.

    A language switch recreates the activity and may reset the scroll position,
    so every attempt looks for the row again.
    """
    deadline = time.monotonic() + TIMEOUT_S
    seen: str | None = None
    while time.monotonic() < deadline:
        root = uiauto.dump_ui()
        row = uiauto.find_by_resource_id(root, ROW_ID)
        if row is None:
            if uiauto.has_resource_id(root, "tab-settings"):
                adb.shell("input swipe 540 1600 540 500 250")
            time.sleep(0.5)
            continue
        seen = row.get("text")
        if seen == expected:
            return
        time.sleep(0.5)
    UiRecorder(ctx.report_dir).screenshot("zone_attribution_failed")
    raise AssertionFailure(f"'{ROW_ID}' reads {seen!r}, expected {expected!r}")


def _serve(lines: dict[str, str], ctx: RunContext | None = None) -> None:
    for lang, key in KEYS.items():
        settings.set_setting(key, lines.get(lang, ""), obs=ctx.obs if ctx else None)


def build() -> Scenario:
    def open_settings(ctx: RunContext) -> None:
        d = device_mod.current()
        d.grant_runtime_permissions()
        _serve({}, ctx)
        settings.set_setting("app_language", "en", obs=ctx.obs)
        d.start_main()
        time.sleep(2.0)
        uiauto.tap_node(uiauto.dump_ui(), "tab-settings", "Settings tab")

    def shows_built_in(ctx: RunContext) -> None:
        _await_text(ctx, BUILT_IN["en"])

    def shows_served(ctx: RunContext) -> None:
        _serve(SERVED, ctx)
        _await_text(ctx, SERVED["en"])

    def follows_language(ctx: RunContext) -> None:
        settings.set_setting("app_language", "bg", obs=ctx.obs)
        _await_text(ctx, SERVED["bg"])

    def returns_to_built_in(ctx: RunContext) -> None:
        _serve({}, ctx)
        _await_text(ctx, BUILT_IN["bg"])

    def teardown(ctx: RunContext) -> None:
        _serve({})
        settings.set_setting("app_language", "system")
        device_mod.current().force_stop()
        expect_crash_free(ctx.obs)

    return Scenario(
        name="ui.zone_attribution",
        steps=[
            step_lambda("open_settings", open_settings),
            step_lambda("shows_built_in", shows_built_in),
            step_lambda("shows_served", shows_served),
            step_lambda("follows_language", follows_language),
            step_lambda("returns_to_built_in", returns_to_built_in),
        ],
        teardown=teardown,
        timeout_s=150,
    )
