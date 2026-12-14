import datetime as dt
import unittest
import urllib.parse
from unittest.mock import Mock, patch

from pipeline import daily_activity, fetch_changes


class FetchChangesTest(unittest.TestCase):
    def test_pages_and_options(self):
        get = Mock(side_effect=[[{"_number": 1, "_more_changes": True}],
                                [{"_number": 2}, {"_number": 3}]])
        self.assertEqual([c["_number"] for c in fetch_changes(
            get, "project:P status:open", ("MESSAGES", "LABELS"), page_size=2)], [1, 2, 3])
        params = [urllib.parse.parse_qs(urllib.parse.urlsplit(call.args[0]).query)
                  for call in get.call_args_list]
        self.assertEqual([p["S"] for p in params], [["0"], ["1"]])
        self.assertEqual(params[0]["q"], ["project:P status:open"])
        self.assertEqual(params[0]["o"], ["MESSAGES", "LABELS"])

    def test_empty(self):
        self.assertEqual(fetch_changes(Mock(return_value=[]), "project:P"), [])

    def test_duplicate_is_not_silently_counted(self):
        get = Mock(side_effect=[[{"_number": 1, "_more_changes": True}], [{"_number": 1}]])
        with self.assertRaisesRegex(ValueError, "moved"):
            fetch_changes(get, "project:P")

    def test_empty_continuation_is_not_a_complete_result(self):
        get = Mock(side_effect=[[{"_number": 1, "_more_changes": True}], []])
        with self.assertRaisesRegex(ValueError, "continuation"):
            fetch_changes(get, "project:P")

    def test_invalid_response(self):
        for response in ({}, [{}]):
            with self.subTest(response=response), self.assertRaises(ValueError):
                fetch_changes(Mock(return_value=response), "project:P")

    def test_page_limit(self):
        with self.assertRaisesRegex(ValueError, "page limit"):
            fetch_changes(Mock(return_value=[{"_number": 1, "_more_changes": True}]),
                          "project:P", max_pages=1)

    def test_time_budget(self):
        with patch("pipeline.time.monotonic", side_effect=[0, 1, 31]):
            with self.assertRaisesRegex(ValueError, "time budget"):
                fetch_changes(Mock(return_value=[{"_number": 1, "_more_changes": True}]),
                              "project:P")

    def test_second_page_error_propagates(self):
        get = Mock(side_effect=[[{"_number": 1, "_more_changes": True}], OSError("offline")])
        with self.assertRaises(OSError):
            fetch_changes(get, "project:P")


class DailyActivityTest(unittest.TestCase):
    def test_creation_and_merge_are_separate_events(self):
        result = daily_activity([
            {"created": "2026-12-11 10:00:00.000", "status": "MERGED",
             "submitted": "2026-12-13 10:00:00.000"},
            {"created": "2026-12-01 10:00:00.000", "status": "MERGED",
             "submitted": "2026-12-12 10:00:00.000"},
            {"created": "2026-12-13 10:00:00.000", "status": "NEW"},
        ], dt.datetime(2026, 12, 13, 18, tzinfo=dt.timezone.utc), days=3)
        self.assertEqual(result["days"], [
            {"date": "2026-12-11", "created": 1, "merged": 0},
            {"date": "2026-12-12", "created": 0, "merged": 1},
            {"date": "2026-12-13", "created": 1, "merged": 1},
        ])
        self.assertEqual(result["missing_timestamps"], {"created": 0, "merged": 0})

    def test_missing_merge_date_not_replaced_with_update(self):
        result = daily_activity([{"status": "MERGED", "created": "2026-12-13",
                                  "updated": "2026-12-13"}],
                                dt.datetime(2026, 12, 13, tzinfo=dt.timezone.utc), days=1)
        self.assertEqual(result["days"][0]["merged"], 0)
        self.assertEqual(result["missing_timestamps"]["merged"], 1)

    def test_empty_window_is_zero(self):
        result = daily_activity([], dt.datetime(2026, 12, 13, tzinfo=dt.timezone.utc), days=1)
        self.assertEqual(result["days"], [{"date": "2026-12-13", "created": 0, "merged": 0}])


if __name__ == "__main__":
    unittest.main()
