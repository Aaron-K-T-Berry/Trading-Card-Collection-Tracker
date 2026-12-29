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


class AudRefreshTests(unittest.TestCase):
    def test_collection_refresh_converts_cards_slabs_comics_and_profit(self):
        from unittest.mock import patch

        from tcg_tracker.analytics import portfolio_breakdowns
        from tcg_tracker.core import entry_fields
        from tcg_tracker.pricing import refresh_collection
        from tcg_tracker.storage import TrackerStore

        rates = {"fetched_on": "2026-12-29", "rates": {"USD": 0.5, "EUR": 0.4}}
        with tempfile.TemporaryDirectory() as directory:
            store = TrackerStore(directory)
            Path(directory, "my_cards.txt").write_text(
                "[MTG] 2x Raw | 5\n[PKM] Euro | 10\n"
                "[PKM] Slab {PSA 10} | 40\n[CMC] Comic {CGC 9.8} | 30\n"
                "[PKM] Own {PSA 10 = 90} | 20\n"
            )

            def provider(entry, today=None):
                card = {
                    **entry_fields(entry),
                    "game": entry.game, "name": entry.name, "price": 10,
                    "currency": "EUR" if entry.name == "Euro" else "USD",
                    "quantity": entry.quantity, "buy_price": entry.buy_price,
                    "grader": entry.slab.grader if entry.slab else "",
                    "graded_value": entry.slab.value if entry.slab else None,
                    "graded_market": 30 if entry.slab and entry.slab.value is None else None,
                    "grade_prices": {"9.8": 30} if entry.game == "CMC" else None,
                }
                return card

            with (patch("tcg_tracker.pricing.daily_rates", return_value=(rates, False)),
                  patch("tcg_tracker.pricing.fetch_entry", side_effect=provider),
                  patch("tcg_tracker.pricing.REQUEST_DELAY_SECONDS", 0)):
                state = refresh_collection(store, today=TODAY)
            cards = state["cards"]
            self.assertEqual([c["value"] for c in cards], [40, 25, 60, 60, 90])
            self.assertEqual([c["profit_loss"] for c in cards], [30, 15, 20, 30, 70])
            self.assertEqual(cards[3]["grade_prices"], {"9.8": 60})
            self.assertEqual(state["total_value"], 275)
            self.assertEqual(portfolio_breakdowns(cards)["unrealized_profit"], 165)
            self.assertEqual(store.load_state()["total_value"], 275)
            sale = store.sell_card(cards[0]["card_id"], 1, 30, fees=2, shipping=3)
            self.assertEqual(sale["realized_profit"], 20)

    def test_old_history_is_not_mixed_with_aud_history(self):
        from tcg_tracker.storage import TrackerStore

        with tempfile.TemporaryDirectory() as directory:
            Path(directory, "price_history.csv").write_text("2026-01-01,500.00\n")
            Path(directory, "card_price_history.json").write_text('{"2026-01-01": {"x": 500}}')
            store = TrackerStore(directory)
            self.assertEqual(store.read_history(), [])
            self.assertEqual(store.read_card_history(), {})
