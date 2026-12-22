package com.seonin.med

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class PlanTest {
    private val json = """[{"id":"2026-03-10-evening","at":"2026-03-10T18:30:00+09:00","slot":"evening","label":"저녁","count":2},
        {"id":"2026-03-10-lunch","at":"2026-03-10T12:30:00+09:00","slot":"lunch","label":"점심","count":1},
        {"id":"2026-03-10-lunch","at":"2026-03-10T12:30:00+09:00","slot":"lunch","label":"점심","count":1}]"""
    private val lunch = 1773113400000L // 2026-03-10 12:30 KST
    private val minute = 60_000L

    @Test
    fun parsesSortsAndRemovesDuplicates() {
        val all = ReminderPlan.parse(json)
        assertEquals(listOf("점심", "저녁"), all.map { it.label })
        assertEquals(lunch, all[0].at)
    }

    @Test
    fun brokenInputGivesNoAlarm() {
        for (s in listOf("", "null", "{}", "[{}]", """[{"id":"a","at":"내일","label":"x","count":1}]""")) assertTrue(ReminderPlan.parse(s).isEmpty())
    }

    @Test
    fun nextSkipsPastAndShown() {
        val all = ReminderPlan.parse(json)
        assertEquals("점심", ReminderPlan.next(all, lunch - minute, emptySet())?.label)
        assertEquals("저녁", ReminderPlan.next(all, lunch, emptySet())?.label)
        assertNull(ReminderPlan.next(all, lunch, setOf("2026-03-10-evening")))
    }

    @Test
    fun dueOnlyOnceAndNotTooLate() {
        val all = ReminderPlan.parse(json)
        assertEquals(1, ReminderPlan.due(all, lunch + minute, emptySet()).size)
        assertTrue(ReminderPlan.due(all, lunch + minute, setOf("2026-03-10-lunch")).isEmpty())
        assertTrue(ReminderPlan.due(all, lunch + 61 * minute, emptySet()).isEmpty())
        assertTrue(ReminderPlan.due(all, lunch - minute, emptySet()).isEmpty())
    }

    @Test
    fun onlyOurServerOpensInside() {
        val ours = "https://med.example.com/"
        assertTrue(Origin.same("https://med.example.com:443/x#/today", ours))
        for (u in listOf("http://med.example.com/", "https://med.example.com.evil.com/", "https://med.example.com:8443/", "https://med.example.com@evil.com/", "javascript:alert(1)", "file:///sdcard/a.html")) {
            assertFalse(u, Origin.same(u, ours))
        }
    }
}
