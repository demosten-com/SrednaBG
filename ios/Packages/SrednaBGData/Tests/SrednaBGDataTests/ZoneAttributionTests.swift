// SPDX-License-Identifier: MIT
// SPDX-FileCopyrightText: 2026 SrednaBG Contributors
//
// SrednaBG — ios / SrednaBGData

import Foundation
import Testing
@testable import SrednaBGData

/// Twin of Android's `ZoneAttributionTest`.
@MainActor
@Suite("ZoneAttribution")
struct ZoneAttributionTests {

    private func version(_ extra: String) throws -> VersionResponse {
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        let json = #"{"version": "v", "hash": "h", "zone_count": 84, "map_hash": null\#(extra)}"#
        return try decoder.decode(VersionResponse.self, from: Data(json.utf8))
    }

    @Test
    func bothLanguagesAreReadAndPickedByUILanguage() throws {
        let a = try version(#", "attribution": {"bg": " Данни ", "en": "Data"}"#).attribution
        #expect(a?.text(language: "bg") == "Данни")
        #expect(a?.text(language: "en") == "Data")
    }

    @Test
    func absentMeansTheBuiltInText() throws {
        #expect(try version("").attribution == nil)
    }

    @Test(arguments: ["null", #""text""#, "7", "[]", "{}", #"{"bg": "", "en": "  "}"#, #"{"bg": 7, "en": {}}"#])
    func anUnusableValueNeverFailsTheVersionResponse(value: String) throws {
        let v = try version(#", "attribution": \#(value)"#)
        #expect(v.hash == "h")
        #expect((v.attribution ?? ZoneAttribution()) == ZoneAttribution())
    }

    @Test
    func oneUsableLanguageDoesNotNeedTheOther() throws {
        let a = try version(#", "attribution": {"en": "Data", "bg": null}"#).attribution
        #expect(a?.text(language: "en") == "Data")
        #expect(a?.text(language: "bg") == nil)
    }

    @Test
    func theStoredLineSurvivesARestartAndCanBeCleared() throws {
        let suite = "SrednaBGTests-\(UUID().uuidString)"
        let defaults = try #require(UserDefaults(suiteName: suite))
        defer { defaults.removePersistentDomain(forName: suite) }

        let store = SettingsStore(defaults: defaults)
        #expect(store.zoneAttribution == ZoneAttribution())
        store.zoneAttribution = ZoneAttribution(bg: "Данни", en: "Data")
        #expect(SettingsStore(defaults: defaults).zoneAttribution.text(language: "bg") == "Данни")

        store.zoneAttribution = ZoneAttribution()
        #expect(SettingsStore(defaults: defaults).zoneAttribution == ZoneAttribution())
        #expect(defaults.object(forKey: "zone_attribution_bg") == nil)
    }
}
