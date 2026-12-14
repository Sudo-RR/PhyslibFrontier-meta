import datetime as dt
import unittest

from dashboard import render_pipeline, table, rate
from metrics import aggregate


class DashboardTest(unittest.TestCase):
    def test_unavailable(self):
        self.assertIn("unavailable", render_pipeline({"error": "offline"}))

    def test_zero_rates_are_not_zero_percent(self):
        self.assertEqual(rate(0, 0), "—")
        self.assertEqual(rate(0, 2), "0%")

    def test_html_escaping(self):
        rendered = table(("<script>",), [("<img>",)])
        self.assertIn("&lt;script&gt;", rendered)
        self.assertNotIn("<img>", rendered)

    def test_empty_snapshot_and_stale_warning(self):
        state = aggregate([], dt.datetime(2026, 12, 13, tzinfo=dt.timezone.utc))
        state.update(checked="2026-12-13T00:00:00+00:00", error="offline")
        rendered = render_pipeline(state)
        for label in ("Last refresh failed", "Daily values", "First-patch approval", "Review outcomes", "Outcomes by task"):
            self.assertIn(label, rendered)


if __name__ == "__main__":
    unittest.main()
