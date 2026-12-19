// SPDX-License-Identifier: MIT
// SPDX-FileCopyrightText: 2026 SrednaBG Contributors
//
// SrednaBG — ios / SrednaBG

import os
import SwiftUI
import SrednaBGCore
import SrednaBGData
import SrednaBGTracking
import SrednaBGMapCore
import SrednaBGUI

/// Top-level SwiftUI app. Composes the four packages, owns the long-lived
/// services as `@State`, and wires the SwiftUI view tree to `RootView`.
///
/// This file lives outside the SwiftPM manifest — it's the source for the
/// thin app shell `Xcode` target that bundles the SwiftPM packages into a
/// distributable `.app`. See `ios/README.md` for project-creation steps.
@main
struct SrednaBGApp: App {

    // Owns `application(_:supportedInterfaceOrientationsFor:)` so Home + Settings
    // stay portrait while the Map tab rotates. RootView drives the mask via
    // OrientationLock. Additive — does not affect the init() task registration.
    @UIApplicationDelegateAdaptor(AppDelegate.self) private var appDelegate

    @State private var container: AppContainer

    init() {
        // The container constructor wires sync, settings, zones, tracking,
        // and audio together. Constructed once per process — main-actor
        // isolated so SwiftUI bindings work without `await`.
        let container = AppContainer()
        _container = State(initialValue: container)

        // Register both background tasks before scenes connect — Apple's
        // requirement (must happen during app launch, not later). Capture
        // the local `container` so the closures don't try to capture the
        // `App` struct's mutating `self` via `@State`.
        //
        // Map-sync is gated on `FeatureFlags.isMapSyncEnabled` (off until the
        // production backend serves `/api/map/bundle.zip` + `map_hash`). We
        // still register the identifier with BGTaskScheduler so any task
        // queued by a prior version completes via a no-op handler instead of
        // being treated as unhandled; we just never submit a new request.
        #if os(iOS)
        BackgroundSyncScheduler.register(
            zoneSync: {
                // Defensive: skip the periodic run when the user has opted out
                // of automatic zone updates. The manual "Sync zones now" path
                // (runZoneSync) is intentionally NOT gated. Mirrors the Android
                // ZoneSyncWorker guard, which re-reads the setting at run time.
                guard await container.automaticZoneSyncEnabled else { return }
                _ = await container.runZoneSync()
            },
            mapSync: {
                guard FeatureFlags.isMapSyncEnabled else { return }
                _ = await container.runMapSync()
            }
        )
        // "Automatic zone updates" is a user opt-out (default on): arm the
        // periodic refresh only when enabled, mirroring the Android onCreate
        // gating. The Settings toggle re-arms / cancels via onZoneSyncToggle.
        if container.settings.zoneSyncEnabled {
            BackgroundSyncScheduler.scheduleZoneSync()
        } else {
            BackgroundSyncScheduler.cancelZoneSync()
        }
        if FeatureFlags.isMapSyncEnabled {
            BackgroundSyncScheduler.scheduleMapSync()
        }
        #endif

        // QA harness debug surface — see SrednaBGApp+DebugServer.swift.
        // Debug builds only; no-op in Release.
        #if DEBUG
        container.startDebugServer()
        #endif
    }

    var body: some Scene {
        WindowGroup {
            RootView(
                tracking: container.tracking,
                settings: container.settings,
                historyStore: container.historyStore,
                onSyncTap: { await container.runZoneSync() },
                onZoneSyncToggle: { enabled in
                    // Apply the "Automatic zone updates" toggle immediately:
                    // arm or cancel the periodic background refresh. The
                    // setting itself persists via SettingsStore's didSet.
                    #if os(iOS)
                    if enabled {
                        BackgroundSyncScheduler.scheduleZoneSync()
                    } else {
                        BackgroundSyncScheduler.cancelZoneSync()
                    }
                    #endif
                },
                mapStyleURLProvider: { theme in await container.mapStyleURL(for: theme) }
            )
            .task { await container.bootstrap() }
        }
    }
}

/// Single composition root. Construct once at process start; all services
/// are reachable through this object.
@MainActor
final class AppContainer {

    let settings: SettingsStore
    let tracking: ZoneTrackingService
    let zoneStore: ZoneStore
    /// SwiftData-backed History persistence + the recorder that captures
    /// completed traversals from the tracking loop. Read by the History UI and
    /// the QA `DUMP_HISTORY` dump.
    let historyStore: HistoryStore
    let historyRecorder: HistoryRecorder
    let mapInstaller: OfflineMapInstaller
    let syncClient: SyncClient
    let alerts: AudioAlertManager

    /// Ends any Live Activity orphaned by a prior, killed process — invoked
    /// once on launch from `bootstrap()`. No-op on non-iOS.
    private let onLaunchReconcile: @Sendable () async -> Void

    // Lazily started the first time `mapStyleURL(for:)` sees an installed
    // bundle. Kept for the lifetime of the process so MapLibre's tile cache
    // doesn't churn when the user switches tabs. Rewrite output is cached
    // per theme — the rewriter writes `style.http.<theme>.json` once per
    // theme and reuses that URL on subsequent map mounts.
    private var tileServer: LocalTileServer?
    private var tileReader: MBTilesReader?
    private var cachedStyleURLs: [MapTheme: URL] = [:]

    #if DEBUG
    /// Owned by `startDebugServer()` (in `SrednaBGApp+DebugServer.swift`)
    /// so the QA loopback listener outlives any local scope. Stored
    /// properties must live in the class body, so this declaration stays
    /// here even though everything that touches it lives in the +Debug
    /// extension. Nil in non-debug builds.
    var debugServer: DebugControlServer?
    #endif

    init() {
        // Settings live in the standard `UserDefaults` so the app, the
        // future Widget extension, and the future debug `URL` handler can
        // all read the same values without an App Group.
        self.settings = SettingsStore()

        // Persistent zone cache + offline map under the app sandbox's
        // Application Support directory.
        let baseDir = (try? ZoneStore.defaultURL().deletingLastPathComponent())
            ?? FileManager.default.temporaryDirectory
        self.zoneStore = ZoneStore(url: baseDir.appendingPathComponent("zones.json"))
        self.mapInstaller = OfflineMapInstaller(rootDir: baseDir)

        // History persistence (SwiftData) + the traversal recorder. The
        // recorder's `recordingEnabled` flag and pruning are driven by the
        // retention observer armed in `bootstrap()`.
        let historyStore = HistoryStore()
        self.historyStore = historyStore
        let historyRecorder = HistoryRecorder(store: historyStore)
        self.historyRecorder = historyRecorder

        // Backend host — both debug and release hit the Namecheap production
        // host so dev builds always exercise real zone data. Mirrors the
        // unified Android `ZONE_API_BASE_URL`.
        self.syncClient = SyncClient(urls: .production)

        let settings = self.settings
        let snapshotProvider: @Sendable () async -> SettingsSnapshot = {
            await MainActor.run {
                SettingsSnapshot(
                    voiceEnabled: settings.voiceEnabled,
                    periodicVoiceUpdates: settings.periodicVoiceUpdates,
                    announceOnlyWhenOver: settings.announceOnlyWhenOver,
                    vehicleType: settings.vehicleType,
                    appLanguage: settings.appLanguage
                )
            }
        }

        #if canImport(AVFoundation)
        let engine: any TTSEngine = AVSpeechTTSEngine()
        #else
        let engine: any TTSEngine = SilentTTSEngine()
        #endif
        self.alerts = AudioAlertManager(engine: engine, snapshot: snapshotProvider)

        #if os(iOS)
        let provider: any LocationProviding = CLLocationTracker()
        // The LiveActivityManager keeps an ActivityKit Live Activity in sync
        // with `ZoneState`. Beyond surfacing tracking on the Lock Screen, an
        // active Live Activity is what convinces iOS to keep the process
        // resident in the background for the duration of a drive — the
        // single biggest fix for "GPS stopped while screen was locked".
        //
        // The activity is created at session start (foreground-only — Apple
        // rejects `Activity.request` from the background) and torn down at
        // session stop. Per-zone updates flow through the regular sink while
        // the activity is alive.
        let liveActivity = LiveActivityManager()
        let zoneStateSink: @Sendable (ZoneState, Double?, Int?) async -> Void = { state, speed, limit in
            await liveActivity.update(state: state, currentSpeedKmh: speed, limitKmh: limit)
        }
        let onSessionStart: @Sendable () async -> Void = {
            await liveActivity.sessionStart()
        }
        let onSessionStop: @Sendable () async -> Void = {
            await liveActivity.sessionStop()
        }
        let onLaunchReconcile: @Sendable () async -> Void = {
            await liveActivity.endOrphanedActivities()
        }
        #else
        let provider: any LocationProviding = SilentLocationProvider()
        let zoneStateSink: @Sendable (ZoneState, Double?, Int?) async -> Void = { _, _, _ in }
        let onSessionStart: @Sendable () async -> Void = {}
        let onSessionStop: @Sendable () async -> Void = {}
        let onLaunchReconcile: @Sendable () async -> Void = {}
        #endif
        self.tracking = ZoneTrackingService(
            zones: [],
            provider: provider,
            alerts: alerts,
            settings: settings,
            historyRecorder: historyRecorder,
            zoneStateSink: zoneStateSink,
            onSessionStart: onSessionStart,
            onSessionStop: onSessionStop
        )
        self.onLaunchReconcile = onLaunchReconcile
    }

    /// Hydrate from disk (then attempt a fresh sync in the background) so the
    /// app comes up with last-known zones immediately.
    func bootstrap() async {
        // End any Live Activity left orphaned by a prior, killed process so a
        // stale chip doesn't linger after the user taps it back into the app.
        await onLaunchReconcile()

        // Arm the History retention observer. It runs once now (the launch
        // prune + seeds the recorder's gate) and re-arms itself on every
        // retention change — one hook covering both, mirroring Android's
        // single prune-on-emission observer.
        observeHistoryRetention()

        await zoneStore.loadFromDisk()
        let cached = await zoneStore.snapshot()
        // First launch seeds from the bundled `bundled-zones.json`; an app
        // upgrade re-seeds over a non-empty store when the bundle is provably
        // newer than the last synced data (a build can carry a fresher scrape
        // than the weekly server cron). Runs before the launch sync task below,
        // so the sync's recency gate sees the bundle's version.
        var seeded = false
        if let response = BundledZonesLoader().load(),
           cached.isEmpty || ZoneDataRecency.shouldReseedFromBundle(
               bundleHash: response.hash,
               bundleVersion: response.version,
               cachedHash: settings.cachedZoneHash,
               cachedVersion: settings.cachedZoneVersion
           ) {
            let usable = Self.usableZones(response.zones, origin: "bundle \(response.version)")
            try? await zoneStore.replaceAll(with: usable)
            tracking.updateZones(usable)
            settings.cachedZoneHash = response.hash
            settings.cachedZoneVersion = response.version
            seeded = true
        }
        if !seeded {
            tracking.updateZones(cached)
        }

        // Bootstrap the offline map from the in-app bundle if present.
        if let bundleSource = Bundle.main.url(forResource: "OfflineMap", withExtension: nil) {
            try? await mapInstaller.installFromBundle(bundleSource)
        }

        // Kick off initial zone + map syncs, fire-and-forget. Mirrors the
        // Android app scheduling both `ZoneSyncWorker` and `MapSyncWorker` —
        // iOS `BGAppRefreshTask` / `BGProcessingTask` are best-effort, so we
        // also run them on launch to guarantee a hash-gated check per session.
        // Map sync is gated on `FeatureFlags.isMapSyncEnabled` — see QAFlags.swift.
        Task { _ = await runZoneSync() }
        if FeatureFlags.isMapSyncEnabled {
            Task { _ = await runMapSync() }
        }
    }

    /// Apply the History retention setting and re-arm the observer. Reading the
    /// current value seeds the recorder's `recordingEnabled` gate and prunes
    /// the store (`none` purges everything); `withObservationTracking` then
    /// fires `onChange` the next time the Picker / QA flips the setting, which
    /// re-invokes this on the main actor. One hook covers both the launch prune
    /// and every subsequent change — mirrors Android's prune-on-emission.
    private func observeHistoryRetention() {
        let retention = HistoryRetention.fromSetting(settings.historyRetention)
        historyRecorder.recordingEnabled = retention.isRecording
        historyStore.applyRetention(retention, nowMs: Self.nowMs())
        withObservationTracking {
            _ = settings.historyRetention
        } onChange: {
            // `onChange` fires during willSet (before the new value commits),
            // so defer to the next main-actor turn to read the applied value.
            // Capture `self` weakly on the Task itself (not the outer closure) so
            // Swift 6 doesn't flag a captured-var reference in concurrent code.
            Task { @MainActor [weak self] in self?.observeHistoryRetention() }
        }
    }

    private static func nowMs() -> Int64 {
        Int64(Date().timeIntervalSince1970 * 1000)
    }

    /// Whether the periodic background zone sync should run. The Settings
    /// "Automatic zone updates" toggle (default on) flips this; the manual
    /// "Sync zones now" path (`runZoneSync`) is intentionally not gated.
    var automaticZoneSyncEnabled: Bool { settings.zoneSyncEnabled }

    func runZoneSync() async -> SyncResult {
        do {
            let version = try await syncClient.fetchVersion()
            // Record the feed's support state before the recency gate: an
            // unsupported feed is by definition one whose data has stopped
            // changing, so the branch that learns about it is the one that
            // decides nothing needs downloading.
            settings.zoneFeedUnsupported = version.isFeedUnsupported
            // Same reasoning: the credit line can change while the zones do not.
            settings.zoneAttribution = version.attribution ?? ZoneAttribution()
            switch ZoneDataRecency.decide(
                remoteHash: version.hash,
                remoteVersion: version.version,
                cachedHash: settings.cachedZoneHash,
                cachedVersion: settings.cachedZoneVersion
            ) {
            case .upToDate:
                // Backfill for installs that cached the hash before the
                // version timestamp existed — same data, so same version.
                settings.cachedZoneVersion = version.version
                return .upToDate
            case .skipRemoteStale:
                // A locally built app can bundle a fresher scrape than the
                // weekly server cron — the server must never downgrade us.
                QALog.location.info(
                    "Skipping zone sync: server data \(version.version, privacy: .public) is not newer than local \(self.settings.cachedZoneVersion, privacy: .public)"
                )
                return .upToDate
            case .applyRemote:
                let response = try await syncClient.fetchZones()
                let usable = Self.usableZones(response.zones, origin: "server \(response.version)")
                try await zoneStore.replaceAll(with: usable)
                tracking.updateZones(usable)
                settings.cachedZoneHash = response.hash
                settings.cachedZoneVersion = response.version
                return .updated
            }
        } catch {
            return .failed(SyncFailure(underlying: error))
        }
    }

    /// Drop zones the app can't use before they reach the store — see
    /// `ZoneSanitizer`. Logged by id, because a zone quietly vanishing between
    /// the wire and the map is the failure this guard exists to make traceable.
    private static func usableZones(_ zones: [Zone], origin: String) -> [Zone] {
        let result = ZoneSanitizer.sanitize(zones)
        if !result.repairedIds.isEmpty {
            // Separate line from the drop below: this zone is fine for *us* and
            // fatal for the 1.x clients in the stores (1.x fails the whole
            // decode). QA must fail on it, so it can't be a quiet debug log.
            QALog.location.error(
                "zones repaired (n=\(result.repairedIds.count, privacy: .public)) ids=[\(result.repairedIds.joined(separator: ", "), privacy: .public)] origin=\(origin, privacy: .public)"
            )
        }
        if !result.droppedIds.isEmpty {
            // Body matches the Android twin character-for-character — the QA
            // harness reads it as a tripwire on the served data (qa/parsers.py).
            QALog.location.error(
                "zones dropped (n=\(result.droppedIds.count, privacy: .public)) ids=[\(result.droppedIds.joined(separator: ", "), privacy: .public)] origin=\(origin, privacy: .public)"
            )
        }
        return result.zones
    }

    func runMapSync() async -> SyncResult {
        do {
            let version = try await syncClient.fetchVersion()
            guard let remoteHash = version.mapHash, !remoteHash.isEmpty else {
                return .upToDate
            }
            if !settings.cachedMapHash.isEmpty, remoteHash == settings.cachedMapHash {
                return .upToDate
            }
            let zipDest = FileManager.default.temporaryDirectory
                .appendingPathComponent("map-bundle-\(UUID().uuidString).zip")
            _ = try await syncClient.downloadMapBundle(to: zipDest)
            defer { try? FileManager.default.removeItem(at: zipDest) }
            try await mapInstaller.installDownloadedBundle(zipDest)
            settings.cachedMapHash = remoteHash
            // Invalidate cached rewrites — on-disk mbtiles was swapped.
            cachedStyleURLs.removeAll()
            return .updated
        } catch {
            return .failed(SyncFailure(underlying: error))
        }
    }

    /// Resolves the MapLibre style URL used by `ZoneMapScreen` for the
    /// requested theme. Prefers the on-disk offline bundle (served through
    /// the loopback tile server), falls back to the network style when the
    /// bundle isn't installed (first-launch race, missing `OfflineMap/` Run
    /// Script, or corrupted bundle). MapLibre reports a delegate failure if
    /// the network style is also unreachable; `ZoneMapScreen` shows the
    /// retry-sync empty state in that case.
    ///
    /// The dark style only ships in the bundle, so the network fallback is
    /// always the (light) `mapStyleFallbackURL` regardless of the requested
    /// theme — acceptable because the fallback only fires on first launch
    /// before the bundle finishes installing.
    func mapStyleURL(for theme: MapTheme) async -> URL? {
        if let cached = cachedStyleURLs[theme] { return cached }
        if await mapInstaller.isInstalled() {
            do {
                let url = try await ensureTileServerAndRewrite(for: theme)
                cachedStyleURLs[theme] = url
                return url
            } catch {
                // fall through to network fallback
            }
        }
        return syncClient.urls.mapStyleFallbackURL
    }

    private func ensureTileServerAndRewrite(for theme: MapTheme) async throws -> URL {
        let layout = mapInstaller.layout
        if tileReader == nil {
            tileReader = try MBTilesReader(path: layout.mbtilesURL.path)
        }
        guard let tileReader else { throw MapStyleError.readerMissing }

        let server: LocalTileServer
        if let existing = tileServer {
            server = existing
        } else {
            server = LocalTileServer(reader: tileReader)
            tileServer = server
        }
        _ = try await server.start()
        guard let template = server.tileURLTemplate else {
            throw MapStyleError.serverTemplateMissing
        }

        // Read min/max zoom from the mbtiles metadata so MapLibre doesn't ask
        // for tiles outside the bundle's range (everything below minzoom
        // would return 204 and leave the viewport unrenderable).
        let minZoomStr = await tileReader.metadata("minzoom")
        let maxZoomStr = await tileReader.metadata("maxzoom")
        let minZoom = minZoomStr.flatMap(Int.init) ?? 0
        let maxZoom = maxZoomStr.flatMap(Int.init) ?? 14

        // Runtime paths — must be re-derived every launch. The iOS data
        // container UUID can change (reinstall, simulator state rotation, OS
        // restore), so baking `file://` paths into the on-disk style file is
        // a latent bug that resurfaces the moment the UUID moves. The
        // bundled style is a raw placeholder template; we substitute here.
        let mbtilesURI = "mbtiles://" + layout.mbtilesURL.path
        let glyphsURI = "file://" + layout.fontsURL.path
        let spriteURI = "file://" + layout.spriteBaseURL.path

        let original = try Data(contentsOf: layout.styleURL(for: theme))
        let rewritten = try StyleRewriter.rewriteMbtilesToHTTP(
            styleData: original,
            tileTemplate: template,
            mbtilesURI: mbtilesURI,
            glyphsURI: glyphsURI,
            spriteURI: spriteURI,
            defaultMinZoom: minZoom,
            defaultMaxZoom: maxZoom
        )
        // One rewritten output per theme so swapping themes at runtime
        // doesn't trash the other variant's cached file.
        let outputName = "style.http.\(theme.rawValue).json"
        let output = layout.mapDir.appendingPathComponent(outputName)
        try rewritten.write(to: output, options: .atomic)
        return output
    }

    enum MapStyleError: Error {
        case readerMissing
        case serverTemplateMissing
    }
}

/// Stand-in for `Sendable Error` wrapping in `SyncResult.failed(...)`.
struct SyncFailure: Error, Sendable, CustomStringConvertible {
    let description: String
    init(underlying: any Error) {
        self.description = String(describing: underlying)
    }
}

#if !os(iOS)
// macOS preview / `swift test` paths — neither CoreLocation background updates
// nor `AVAudioSession` configuration are available, so swap in silent stubs so
// the rest of the wiring still compiles.

struct SilentLocationProvider: LocationProviding {
    var authorization: LocationAuthorization { get async { .unknown } }
    func updates() async -> AsyncStream<GpsPoint> { AsyncStream { _ in } }
    func start() async throws {}
    func stop() async {}
    func setIntervalMs(_ ms: Int) async {}
    func requestAuthorization() async -> LocationAuthorization { .unknown }
}

struct SilentTTSEngine: TTSEngine {
    func speak(_ phrase: String, language: AppLanguage) async {}
    func stop() async {}
}
#endif
