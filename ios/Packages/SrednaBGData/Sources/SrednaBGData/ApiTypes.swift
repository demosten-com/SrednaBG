// SPDX-License-Identifier: MIT
// SPDX-FileCopyrightText: 2026 SrednaBG Contributors
//
// SrednaBG — ios / SrednaBGData

import Foundation
import SrednaBGCore

/// The zone-data credit line for the About section, as sent by the server: the
/// complete text per UI language, or nil where there is nothing usable.
///
/// Served rather than built in because the origin of the data can change between
/// app releases. Kotlin twin: `ZoneAttribution.kt`.
public struct ZoneAttribution: Sendable, Codable, Equatable {
    public let bg: String?
    public let en: String?

    public init(bg: String? = nil, en: String? = nil) {
        self.bg = bg
        self.en = en
    }

    /// Never throws. This is decoration on the response that gates zone sync,
    /// so whatever arrives here must not be able to stop a sync.
    public init(from decoder: any Decoder) {
        let container = try? decoder.container(keyedBy: CodingKeys.self)
        func line(_ key: CodingKeys) -> String? {
            guard let text = try? container?.decode(String.self, forKey: key) else { return nil }
            let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
            return trimmed.isEmpty ? nil : trimmed
        }
        self.init(bg: line(.bg), en: line(.en))
    }

    /// The line for a UI language code; nil means "show the built-in text".
    public func text(language: String) -> String? {
        language == "bg" ? bg : en
    }
}

/// Mirrors `VersionResponse` in `android/.../data/remote/ZoneApi.kt`. The
/// backend emits snake_case; we decode with `.convertFromSnakeCase`.
public struct VersionResponse: Sendable, Codable, Equatable {
    public let version: String
    public let hash: String
    public let minAppVersion: String?
    public let zoneCount: Int?
    public let mapHash: String?
    /// Set by the backend when this build's data feed is no longer maintained.
    /// Any non-zero value means "tell the user to update"; absent is the normal,
    /// supported state. Read through `isFeedUnsupported` — the field is
    /// deliberately an `Int?` so a future `true` decodes as readily as `1`.
    public let unsupported: Int?
    /// The served zone-data credit line; nil when the server sends none.
    public let attribution: ZoneAttribution?

    /// Whether this feed has been retired and stopped receiving fresh data.
    public var isFeedUnsupported: Bool { (unsupported ?? 0) != 0 }

    public init(
        version: String,
        hash: String,
        minAppVersion: String? = nil,
        zoneCount: Int? = nil,
        mapHash: String? = nil,
        unsupported: Int? = nil,
        attribution: ZoneAttribution? = nil
    ) {
        self.version = version
        self.hash = hash
        self.minAppVersion = minAppVersion
        self.zoneCount = zoneCount
        self.mapHash = mapHash
        self.unsupported = unsupported
        self.attribution = attribution
    }
}

/// Mirrors `ZonesResponse` in `android/.../data/remote/ZoneApi.kt`. The
/// `zones` array is the same wire shape as `core.Zone` / Swift `Zone`.
public struct ZonesResponse: Sendable, Codable, Equatable {
    public let version: String
    public let hash: String
    public let zones: [Zone]

    public init(version: String, hash: String, zones: [Zone]) {
        self.version = version
        self.hash = hash
        self.zones = zones
    }
}
