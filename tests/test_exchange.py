import json
import tempfile
import unittest
from datetime import date
from pathlib import Path

from tcg_tracker.exchange import daily_rates, to_aud

TODAY = date(2026, 12, 29)
ROWS = [
    {"base": "AUD", "quote": "USD", "rate": 0.5, "date": "2026-12-28"},
    {"base": "AUD", "quote": "EUR", "rate": 0.4, "date": "2026-12-28"},
]


class ExchangeTest(unittest.TestCase):
    def test_fetch_cache_and_convert(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "rates.json"
            rates, stale = daily_rates(path, TODAY, lambda: ROWS)
            self.assertFalse(stale)
            self.assertEqual(rates["observed_on"]["USD"], "2026-12-28")
            self.assertEqual(to_aud(10, "USD", rates), 20)
            self.assertEqual(to_aud(10, "EUR", rates), 25)
            self.assertEqual(to_aud(10, "AUD", rates), 10)
            self.assertEqual(daily_rates(path, TODAY, lambda: self.fail("unexpected fetch")), (rates, False))

    def test_fallback_and_invalid_cache(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "rates.json"
            rates, _ = daily_rates(path, TODAY, lambda: ROWS)

            def fail():
                raise OSError("offline")

            self.assertEqual(daily_rates(path, date(2026, 12, 30), fail), (rates, True))
            path.write_text(json.dumps({"fetched_on": "2026-12-29", "rates": {"USD": 0, "EUR": 1}}))
            with self.assertRaisesRegex(ValueError, "no valid cached"):
                daily_rates(path, TODAY, fail)

    def test_invalid_response_preserves_cache(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "rates.json"
            rates, _ = daily_rates(path, TODAY, lambda: ROWS)
            self.assertEqual(daily_rates(path, date(2026, 12, 30), lambda: ROWS[:1]), (rates, True))
            self.assertEqual(json.loads(path.read_text()), rates)
            with self.assertRaisesRegex(ValueError, "Unsupported"):
                to_aud(5, "GBP", rates)
