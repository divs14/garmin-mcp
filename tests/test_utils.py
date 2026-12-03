"""
Unit tests for the pure summarisation layer.

Zero mocks, zero credentials, instant. Because utils.py is pure, the tests
just assert on dicts. Coverage targets the things that actually break:
formatting edges, sport-aware unit branching, the API's list-vs-dict
inconsistency, zone percentages, and the weekly rollup's ordering and deltas.
"""

import sys
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from garmin_mcp import utils  # noqa: E402


class TestFormatters(unittest.TestCase):
    def test_duration_with_hours(self):
        self.assertEqual(utils.fmt_duration(3725), "1:02:05")

    def test_duration_without_hours(self):
        self.assertEqual(utils.fmt_duration(65), "1:05")

    def test_duration_zero(self):
        self.assertEqual(utils.fmt_duration(0), "0:00")

    def test_duration_none(self):
        self.assertIsNone(utils.fmt_duration(None))

    def test_pace(self):
        self.assertEqual(utils.fmt_pace(3.2051), "5:12 /km")

    def test_pace_zero_and_none(self):
        self.assertIsNone(utils.fmt_pace(0))
        self.assertIsNone(utils.fmt_pace(None))


class TestPrimitives(unittest.TestCase):
    def test_compact_drops_none_but_keeps_zero(self):
        self.assertEqual(
            utils.compact({"a": 1, "b": None, "c": 0}), {"a": 1, "c": 0}
        )

    def test_first_item_tolerates_list_dict_and_empty(self):
        self.assertEqual(utils.first_item([{"x": 1}]), {"x": 1})
        self.assertEqual(utils.first_item({"x": 1}), {"x": 1})
        self.assertEqual(utils.first_item([]), {})
        self.assertEqual(utils.first_item(None), {})

    def test_first_item_rejects_non_dict(self):
        self.assertEqual(utils.first_item("garbage"), {})
        self.assertEqual(utils.first_item([None]), {})

    def test_as_list_normalises_wrapping(self):
        self.assertEqual(utils.as_list([{"x": 1}]), [{"x": 1}])
        self.assertEqual(utils.as_list({"x": 1}), [{"x": 1}])
        self.assertEqual(utils.as_list(None), [])
        self.assertEqual(utils.as_list("garbage"), [])

    def test_as_list_filters_non_dict_members(self):
        self.assertEqual(utils.as_list([{"x": 1}, None, "junk"]), [{"x": 1}])

    def test_monday_of(self):
        # 2024-03-15 is a Friday.
        self.assertEqual(utils.monday_of(date(2024, 3, 15)), date(2024, 3, 11))


class TestActivityUnits(unittest.TestCase):
    """A run gets avg_pace and no avg_speed_kmh; a ride gets the reverse."""

    def _activity(self, type_key):
        return {
            "activityId": 1,
            "activityType": {"typeKey": type_key},
            "distance": 10000,
            "duration": 3000,
            "averageSpeed": 3.2051,
        }

    def test_run_reports_pace_only(self):
        out = utils.summarize_activity(self._activity("running"))
        self.assertEqual(out["avg_pace"], "5:12 /km")
        self.assertNotIn("avg_speed_kmh", out)

    def test_ride_reports_speed_only(self):
        out = utils.summarize_activity(self._activity("cycling"))
        self.assertEqual(out["avg_speed_kmh"], 11.5)
        self.assertNotIn("avg_pace", out)

    def test_distance_converted_to_km(self):
        out = utils.summarize_activity(self._activity("running"))
        self.assertEqual(out["distance_km"], 10.0)


class TestSleep(unittest.TestCase):
    def test_nested_null_does_not_crash(self):
        raw = {"dailySleepDTO": {"sleepScores": {"overall": None},
                                 "sleepTimeSeconds": 27000}}
        out = utils.summarize_sleep(raw)
        self.assertNotIn("sleep_score", out)
        self.assertEqual(out["total_sleep"], "7:30:00")


class TestShapeTolerance(unittest.TestCase):
    """Against an unofficial API, a wrong wrapper must not crash a tool."""

    SUMMARISERS = (
        "summarize_readiness", "summarize_hrv", "summarize_body_battery",
        "summarize_daily_stats", "summarize_sleep", "summarize_activities",
        "summarize_splits", "summarize_hr_zones", "summarize_max_metrics",
        "summarize_training_status", "summarize_race_predictions",
    )
    HOSTILE = ({}, None, [], "", [None], {"unexpected": None}, [{"a": None}])

    def test_no_summariser_raises_on_bad_shapes(self):
        for name in self.SUMMARISERS:
            fn = getattr(utils, name)
            for payload in self.HOSTILE:
                with self.subTest(summariser=name, payload=payload):
                    fn(payload)  # must not raise

    def test_sleep_tolerates_list_wrapper(self):
        raw = [{"dailySleepDTO": {"sleepTimeSeconds": 27000}}]
        self.assertEqual(utils.summarize_sleep(raw)["total_sleep"], "7:30:00")


class TestHrZones(unittest.TestCase):
    def test_percentages(self):
        raw = [
            {"zoneNumber": 1, "secsInZone": 300, "zoneLowBoundary": 100},
            {"zoneNumber": 2, "secsInZone": 900, "zoneLowBoundary": 130},
        ]
        out = utils.summarize_hr_zones(raw)
        self.assertEqual([z["percent"] for z in out], [25.0, 75.0])
        self.assertEqual(out[0]["time"], "5:00")

    def test_empty_zones_do_not_divide_by_zero(self):
        self.assertEqual(utils.summarize_hr_zones([]), [])


class TestWeeklyRollup(unittest.TestCase):
    def setUp(self):
        self.first_week = date(2024, 3, 4)  # a Monday
        self.activities = [
            {"startTimeLocal": "2024-03-05 06:30:00", "distance": 10000,
             "duration": 3000, "activityType": {"typeKey": "running"}},
            {"startTimeLocal": "2024-03-12 06:30:00", "distance": 15000,
             "duration": 4500, "activityType": {"typeKey": "running"}},
        ]

    def test_newest_week_first(self):
        rows = utils.group_by_week(self.activities, self.first_week, 2)
        self.assertEqual(rows[0]["week_starting"], "2024-03-11")
        self.assertEqual(rows[1]["week_starting"], "2024-03-04")

    def test_week_over_week_change(self):
        rows = utils.group_by_week(self.activities, self.first_week, 2)
        self.assertEqual(rows[0]["distance_change_pct"], 50.0)

    def test_empty_week_present_with_zero_sessions(self):
        rows = utils.group_by_week([], self.first_week, 3)
        self.assertEqual(len(rows), 3)
        self.assertTrue(all(r["sessions"] == 0 for r in rows))
        self.assertTrue(all(r["distance_km"] == 0 for r in rows))

    def test_sport_mix(self):
        rows = utils.group_by_week(self.activities, self.first_week, 2)
        self.assertEqual(rows[0]["sports"], {"running": 1})


if __name__ == "__main__":
    unittest.main()
