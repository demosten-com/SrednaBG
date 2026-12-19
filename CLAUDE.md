## Project Overview

SrednaBG (Средна БГ) is a free, open-source Android + iOS phone app that tracks real-time running average speed within Bulgaria's section control (секционен контрол) camera zones. It fills the gap where Waze shows zone alerts but doesn't calculate average speed or the max speed sustainable for the remainder of the zone. On Android, an opt-in floating overlay surfaces the live status over Waze/Google Maps; both platforms support per-vehicle-type speed limits (car/truck/bus/motorcycle). Android Auto and CarPlay surfaces exist in the codebase as WIP and are not part of the initial release.

Package ID: `com.demosten.srednabg` | Bulgaria-only scope | MIT license.

## Implementation Status

| Phase | Description | Status |
|-------|-------------|--------|
| 1 | Monorepo scaffolding, Gradle, CI/CD | Done |
| 2 | Zone data schema and pipeline | Done (`zones.json` ships ~84 real zones). The live pipeline is a separate private repository; `contracts/` is its public interface to the apps. The single source of truth is `backend/data/zones.json` — both apps bundle that same file (Android generates its asset at build time; see "Three-Tier Data Flow") |
| 3 | Core calculation engine (pure Kotlin) | Done + comprehensive tests. Self-orienting centerlines, polyline-projection remaining/exit, off-road exit hysteresis, vehicle-type-aware limits |
| 4 | Offline map-bundle build pipeline | Done (self-contained Planetiler-JAR builder; the former Docker/tileserver-gl serving stack is retired) |
| 5 | Android app foundation (phone UI) | Done (Compose UI, Room, Hilt, location service, audio alerts, opt-in draw-over-other-apps overlay, vehicle-type setting) |
| 6 | Android Auto integration | Done in code — WIP, not in initial release (kept for developer testing on DHU/AAOS) |
| 7 | Polish, testing, release prep | Signing wired; signed-APK release workflow shipping `srednabg-<version>.apk` + `.sha256` to GitHub Releases; F-Droid: build recipe **merged into `fdroiddata`** — the app publishes once F-Droid's build server signs the first build; `web/fdroid/` remains the source of truth for ongoing per-tag updates (metadata, locale descriptions, SHA-pinned map-bundle pipeline). Play Store: listing + screenshots done, **1.1.0 live**. Per-channel release state lives in **`VERSIONS.md`** (the single source of truth — do not restate it here, that is how it drifted). See `android/CLAUDE.md` |
| 8a | iOS phone port (Swift 6 + SwiftUI) | Functionally complete (Xcode app shell, MapLibre map, Live Activity + Dynamic Island, permission gating). App Store submission is Phase 8c. |
| 8b | CarPlay | WIP — not in initial release. Code complete (`SrednaBGCarPlay` package — scene delegate, `CPMapTemplate`, `CPNavigationSession`). **Unwired from the app target** until Apple grants `com.apple.developer.carplay-navigation` (iOS 18+ Simulator's `amfi` rejects the un-granted entitlement). Re-link path is documented in `ios/CLAUDE.md`. |
| 8c | Phone-only App Store release | Privacy manifest, App Store metadata + screenshots all done; phone build **live on the App Store (1.1.0)** — see `VERSIONS.md` for per-channel state. CarPlay entitlement filed once TestFlight build exists. |

## Monorepo Layout

Each subfolder owns its own `CLAUDE.md` with build commands, key files, and subfolder-specific notes. Start there when working in that area.

- `contracts/` — what `/api/zones` + `/api/version` must look like for the released apps, and the gate, fixtures and checks that enforce it. See `contracts/README.md`.
- `scrapers/` — **frozen** former data pipeline, kept as a public model. Not used, linted, tested in CI or deployed; don't edit or import it. See `scrapers/README.md`.
- `scrapers-v2/` — the live pipeline, **a separate private repository** cloned here and gitignored; absent from a public checkout, and nothing public may depend on it. Never describe what it reads in any tracked file. Has its own `CLAUDE.md`.
- `android/` — Kotlin phone app (Compose UI, offline map, WorkManager sync); the Android Auto target is in-tree as WIP (developer-only testing on DHU/AAOS, not part of the shipping build). Pure-Kotlin engine at `android/core/` (see `android/core/CLAUDE.md`); the rest is in `android/CLAUDE.md`.
- `backend/` — Offline map-bundle builder (self-contained Planetiler JAR; no Docker) + local zone-data staging. See `backend/CLAUDE.md`.
- `qa/` — End-to-end QA harness driving the emulator via adb. See `qa/CLAUDE.md`.
- `ios/` — SwiftPM monorepo (Swift 6) + Xcode app shell. See `ios/CLAUDE.md`.
- `web/` — Static marketing site for `srednabg.com` (download cards link App Store, Play Store, and F-Droid); same Namecheap host runs the zone-data cron and serves `/api/*`. Houses the F-Droid metadata source of truth in `web/fdroid/` (recipe now merged into `fdroiddata`); the latest map bundle lives on the rolling `map-bundle-latest` GitHub Release, not on the web host. See `web/CLAUDE.md`.

## Three-Tier Data Flow

1. **Data ingestion** (private pipeline) — publishes `/api/zones` + `/api/version` weekly and, before a release, refreshes `backend/data/zones.json` (the single source of truth, with a version hash). Whatever it produces must pass `contracts/`. Both apps bundle that one file: iOS via a `Bundled Zones` Run Script phase, Android via the Gradle `prepareZonesAsset` task (copies it into `android/app/src/main/assets/zones.json` at build time — that asset is generated, gitignored, NOT committed, so the two platforms can't ship different zone data). The Gradle `checkZoneDataFreshness` task WARNS (never fails) when the source is older than 10 days.
2. **Core engine** (Kotlin JVM → `android/core/`) — stateful zone detection, running-average + remainder-sustainable speed, Kalman-like GPS filtering. The iOS side has an independent Swift hand-port at `ios/Packages/SrednaBGCore/`.
3. **Apps** — `android/` (LocationTrackingService → MapLibre on AA Surface + phone Compose UI) and `ios/` (CLLocationManager → SwiftUI + MapLibre Native).

## Key Design Decisions

- **MapLibre over Google Maps/Mapbox** — zero per-request cost with self-generated, in-app bundled tiles
- **NavigationTemplate** — only AA template providing a Surface for custom map rendering
- **Pure Kotlin core** — testable without Android emulator; portable to iOS
- **Offline-first** — zones.json + map bundle ship in APK / iOS bundle; network sync is optional updates
- **No recurring cloud costs** — offline-first apps need no tile server; the zone API runs on the existing Namecheap shared host (cron), and map bundles are built locally / on a future Mac Mini CI runner
- **Adaptive GPS polling** — 1s inside zones, 5s when far from any zone (battery)
- **Inactivity auto-stop** — tracking shuts itself down after a settable timeout (default 3h, also 6h / Never) of no zone state transitions, so a forgotten-in-background session doesn't drain the battery. Setting key `auto_stop_hours`; QA scenarios dial it down via the DEBUG-only `debug_auto_stop_seconds` override
- **Map bundle in APK, not PAD** — mbtiles capped at z12 to fit the APK; avoids Play Asset Delivery so F-Droid / sideload stay open
- **Draw-over-other-apps overlay (Android)** — opt-in (default off), floats a compact badge between zones and the full live-average status in-zone over Waze/Maps via a `TYPE_APPLICATION_OVERLAY` window. Pure AOSP (no GMS, F-Droid-safe); needs the `SYSTEM_ALERT_WINDOW` special permission, routed from the Settings toggle. See `android/CLAUDE.md`
- **Vehicle types** — a `VehicleType` enum (car/truck/bus/motorcycle) in the core picks the per-vehicle speed limit per zone; motorcycle falls back to the car limit where a zone has none. These are **licence categories, not vehicle shapes**: BG TOLL publishes exactly three limits per zone, and `bus` is its `BE,C1,C1E,D,D1,D1E,DE` class — bus, minibus, truck 3.5–7.5 t, **and anything towing a trailer**. So the Settings picker has three rows labelled for the whole class (`Кола/Мотоциклет`, `Автобус/Бус/С ремарке`, `Камион`); a car with a caravan picks the middle one. There is deliberately no separate car-with-trailer type — it would be a second enum value resolving an identical limit. Each case carries a `setting` token (Kotlin) / raw value (Swift) that both platforms persist identically — do not derive it from the enum name. See `android/core/CLAUDE.md`
- **Trip history** — completed average-speed-zone traversals are recorded to an on-device DB (Android Room, iOS SwiftData) and browsed in a **History tab** (list → per-record detail with a speed-over-time graph). The graph draws the instantaneous speed, the running-average band, and the dashed zone limit, framed by a km/h Y axis + `m:ss` X axis. The stats (sustained min/max with spike suppression, running average, downsample) live in the shared pure core (`HistoryStats` in Kotlin, hand-ported to Swift) so both platforms compute identical numbers. Records are pruned by a `history_retention` setting (none / 1 / 3 / 6 months, default 3). Each record also stores a **geometry snapshot** of the zone as driven (description, start/end coordinates, centerline simplified to 10 m by the core `PolylineSimplify`, ~1 KB) — the historic truth, so nothing about a record depends on the live catalog. Zone *names* (`id`) are km-ordered per road and renumber whenever BG TOLL inserts a section mid-road (АМ Струма, 2026-09-07), so a lookup by name can land on a different section. The detail page has a **"Show on map"** top-bar action: it jumps to the Map tab, draws the snapshot on its own layer in the trip's verdict color (green within / red over limit) and puts the location arrow at the recorded start pointing toward the end. The catalog layers keep showing only current data. Hidden for records without a snapshot (rows recorded before it existed — nothing to show) and disabled while tracking is active (the two must not drive the map at once); starting tracking clears the highlight on both platforms. See `android/CLAUDE.md`, `android/core/CLAUDE.md`, `ios/CLAUDE.md`
- **Single zone-data source of truth** — `backend/data/zones.json` is the one file both apps bundle; Android generates its asset from it at build time (see "Three-Tier Data Flow")
- **Data feeds** — the pipeline can serve more than one payload variant at once: feed 1 is `/api/zones` + `/api/version` (what every published install fetches, and what `zones.json` is), feed N>1 is `/api/zones.N` + `zones.N.json`. A build picks its feed at compile time and never negotiates, so a shape or zone set the 1.x fleet can't parse becomes publishable the moment it lives on a feed those installs never request — the only escape from a wire format that is otherwise frozen forever (`contracts/`). Retiring a feed stamps `"unsupported": 1` on its version file, which both apps surface as an "update the app" notice under the zone-data hash in Settings. Feeds are declared in `contracts/manifest.json` and mapped per release in `VERSIONS.md`'s Feed column. See `contracts/README.md` "Feeds"
- **Served attribution** — the zone-data credit line in About comes from `/api/version`'s optional `attribution`, so it can follow the data without an app release; releases up to 2.0.0 ignore it. Apps fall back to a built-in line when it is absent or malformed, and it must never be able to fail a sync
- **No certificate pinning** — sync calls (Android OkHttp, iOS `URLSession`) ride the platform TLS defaults, deliberately *not* pinned. Zone data is public and non-sensitive, so pinning buys little while adding cert-rotation fragility and F-Droid reproducibility friction. Platform defaults (HTTPS / ATS, cleartext denied on API 28+) suffice. Don't add pinning; if a reviewer flags it, point here.

## CI/CD

- `.github/workflows/android-build.yml` — on push/PR: core tests, assemble debug APK, lint, upload APK artifact
- `.github/workflows/android-release.yml` — on `v*.*.*` tag: signed release APK + `.sha256` published to a GitHub Release. Downloads the latest map bundle from the rolling `map-bundle-latest` GitHub Release, verifies it against the single digest in `web/fdroid/map-bundle-checksums.txt`, and snapshots it onto the Release as an immutable `map-bundle-<tag>.zip` (+`.sha256`) — the durable build input F-Droid's prebuild fetches. The `MAP_BUNDLE_URL` secret is an optional override that skips the pin. See `android/CLAUDE.md` for the release tag → versionCode mapping.
- `.github/workflows/qa.yml` — self-hosted Mac mini: Android smoke on push; nightly Android + iOS run of the `qa/` harness against the **live** zone feed (see `qa/CLAUDE.md` "Zone data under test"). The scheduled run is skipped when this commit + served zone-data hash has already passed; the marker is a `qa-nightly/zones-<hash>` commit status (`.github/scripts/nightly-gate.py`, rules in `.github/SELF_HOSTED_RUNNER.md` "When the nightly runs"). A failed nightly job pings the zone-data cron's Telegram bot via `.github/scripts/notify-qa-failure.py` — failure-only, credentials from the `TELEGRAM_BOT_TOKEN` / `TELEGRAM_CHAT_ID` repository secrets (a separate copy from the cron's `scraper.env` on the web host)
- `.github/workflows/contracts.yml` — on push/PR touching `contracts/`, the bundled zone data, `VERSIONS.md` or the four client decode models: lint + `pytest contracts/`. A manual run also checks the live feed

Per-locale F-Droid release notes go in `web/fdroid/{en-US,bg}/changelogs/<versionCode>.txt`.

Store assets (Play Store + App Store screenshots) are produced locally by the `/screenshot-app` skill (raw PNGs from the running emulator / Simulator) followed by `/frame-screenshots` (offline Waze-style framing). See `qa/CLAUDE.md` "Store-screenshot tooling".

## Development Workflow

Use Sonnet 4 as default; escalate to Opus 4 for architecture decisions or when stuck.

### Definition of done — linting

**Every subproject that has a linter must be lint-green before its work is called
done.** Each linted subproject's `CLAUDE.md` states its own command; the set is:

| Subproject | Command |
|---|---|
| `android/` | `cd android && ./gradlew lint` |
| `ios/` | `cd ios && swiftlint --strict` |
| `contracts/` | `ruff check contracts/` |
| `qa/` | `ruff check qa/` |

(`android/core/` is pure-JVM Kotlin with no linter wired up — its bar is
`:core:test`. `backend/`, `web/`, `scripts/` hold only a few Python helpers,
covered by `ruff check backend/ web/ scripts/`.)

There is **no such thing as "a pre-existing warning unrelated to my change"** on
this repo — the LLM is the sole developer, so an unexplained finding means a lint
run was skipped. Therefore:

1. Run the linter for every subproject you touched, before reporting done.
2. Anything you choose not to fix needs a **specific, reasoned entry** in
   `test-data/known-lint-issues.md` (gitignored) — the rule, the count, the
   files, and why. A finding that is neither fixed nor registered there is a
   skipped lint.
3. If you find a finding that predates your change and is *not* in that file,
   you own it too: fix it, or add it there with the reason.
4. Suppressions stay narrow (per-rule, per-site) and carry a comment. No blanket
   disables, and no widening a baseline to make a new finding go away.

Android's `app/lint-baseline.xml` is the one bulk suppression, and every class of
entry in it is justified in `known-lint-issues.md`. Do **not** regenerate it to
absorb a new finding.

### Git policy

**Never use git for write operations** (no `add`, `commit`, `push`, `merge`, `rebase`, `reset`, `checkout -- <file>`, `branch -d`, `tag`, etc.). Read-only (`status`, `log`, `diff`, `show`, `blame`, `branch -l`) and local restore (`git restore`, `git checkout <file>`) are fine. The user handles all commits and pushes.

### Private information — this repo is public

**Never write private or access-related details into anything that gets published**:
tracked files (docs, `CLAUDE.md`s, comments, tests and fixtures included), commit
messages, PR text, release notes, CI logs and uploaded artifacts. An SSH login once sat
in `web/CLAUDE.md` for months and took a history rewrite to get out, and forks and old
commits still have it.

- **What counts:** account usernames, SSH/FTP logins (`user@host`, ports), IP addresses
  and internal hostnames, passwords, tokens, keys, chat IDs, personal email addresses,
  home-directory paths (`/Users/<name>/…`). A value doesn't have to be a secret to count.
- **Instead:** use an environment variable that stops the command when it is unset
  (`"${SREDNABG_WEB_SSH:?}"`), a repository secret in CI, or a placeholder
  (`<account user>`). Name the variable in the docs, never its value. Real values belong
  in the user's shell profile or a gitignored file.
- **Already public, fine to use:** the `demosten-com` org, `demosten@gmail.com` as the
  project contact, `srednabg.com`, the runner label `srednabg`.
- **Before reporting work done**, check your own diff and new files for the above. If you
  find something already committed, tell the user right away: deleting it from the
  current files doesn't remove it from the history.

## Branding & Locale

- **App name:** SrednaBG (Средна БГ) | **Repo:** `demosten-com/SrednaBG` (https://github.com/demosten-com/SrednaBG)
- Zone data is Bulgarian Cyrillic; UI has BG + EN; Play Store targets BG only.
- Play Store listing details (subtitle, keywords) live in `android/CLAUDE.md`.

## Open Questions

- BG TOLL tolerance rumored at +3 km/h (≤100) / +3% (>100) — factor into the over-limit check if confirmed
- Per-vehicle limits are now modeled (car/truck/bus/motorcycle); motorcycle falls back to the car limit where a zone has no explicit value. the other public data sources have **no motorcycle category at all** (and their BE limit equals D on every zone), so the fallback matches the published model — treat the motorcycle question as closed
- Custom user-reported zones — support for zones not yet officially certified?
- Cloudflare CDN for tiles — consider if user base grows
