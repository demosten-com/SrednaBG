// SPDX-License-Identifier: MIT
// SPDX-FileCopyrightText: 2026 SrednaBG Contributors
//
// SrednaBG — android / app

package com.demosten.srednabg.app.data

import com.google.gson.JsonElement

/**
 * The zone-data credit line for the About section, as sent by the server: the
 * complete text per UI language, or null where there is nothing usable.
 *
 * Served rather than built in because the origin of the data can change between
 * app releases. Swift twin: `ZoneAttribution` in `ApiTypes.swift`.
 */
data class ZoneAttribution(val bg: String? = null, val en: String? = null) {

    /** The line for a UI language code; null means "show the built-in text". */
    fun text(language: String): String? = if (language == "bg") bg else en

    companion object {
        /**
         * Never throws. This is decoration on the response that gates zone
         * sync, so whatever arrives here must not be able to stop a sync.
         */
        fun fromJson(json: JsonElement?): ZoneAttribution {
            val obj = json?.takeIf { it.isJsonObject }?.asJsonObject ?: return ZoneAttribution()
            fun line(key: String): String? = obj.get(key)
                ?.takeIf { it.isJsonPrimitive && it.asJsonPrimitive.isString }
                ?.asString?.trim()?.takeIf { it.isNotEmpty() }
            return ZoneAttribution(bg = line("bg"), en = line("en"))
        }
    }
}
