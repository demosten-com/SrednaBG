// SPDX-License-Identifier: MIT
// SPDX-FileCopyrightText: 2026 SrednaBG Contributors
//
// SrednaBG — android / app

package com.demosten.srednabg.app.data

import com.demosten.srednabg.app.data.remote.VersionResponse
import com.google.gson.FieldNamingPolicy
import com.google.gson.GsonBuilder
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Test
import org.junit.jupiter.params.ParameterizedTest
import org.junit.jupiter.params.provider.ValueSource

class ZoneAttributionTest {

    // The configuration AppModule.provideGson() builds.
    private val gson = GsonBuilder()
        .setFieldNamingPolicy(FieldNamingPolicy.LOWER_CASE_WITH_UNDERSCORES)
        .create()

    private fun version(extra: String) = gson.fromJson(
        """{"version": "v", "hash": "h", "zone_count": 84, "map_hash": null$extra}""",
        VersionResponse::class.java,
    )

    @Test
    fun `both languages are read and picked by UI language`() {
        val a = version(""", "attribution": {"bg": " Данни ", "en": "Data"}""").zoneAttribution
        assertEquals("Данни", a.text("bg"))
        assertEquals("Data", a.text("en"))
    }

    @Test
    fun `absent means the built-in text`() {
        assertEquals(ZoneAttribution(), version("").zoneAttribution)
    }

    @ParameterizedTest
    @ValueSource(
        strings = ["null", "\"text\"", "7", "[]", "{}", """{"bg": "", "en": "  "}""", """{"bg": 7, "en": {}}"""],
    )
    fun `an unusable value never fails the version response`(value: String) {
        val v = version(""", "attribution": $value""")
        assertEquals("h", v.hash)
        assertEquals(ZoneAttribution(), v.zoneAttribution)
    }

    @Test
    fun `one usable language does not need the other`() {
        val a = version(""", "attribution": {"en": "Data", "bg": null}""").zoneAttribution
        assertEquals("Data", a.text("en"))
        assertNull(a.text("bg"))
    }
}
