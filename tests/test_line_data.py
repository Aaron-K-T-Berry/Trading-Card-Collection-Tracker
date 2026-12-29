import tempfile
import unittest
from datetime import date
from unittest.mock import patch

from tcg_tracker.pricing import refresh_collection
from tcg_tracker.storage import TrackerStore

PRICED = {
    "price": 10.0,
    "source_price": 6.5,
    "set": "Old Set",
    "image": "old.png",
    "uri": "https://example.test/old",
    "source": "Test",
    "price_as_of": "2026-01-01",
    "currency": "AUD",
    "market_currency": "AUD",
    "stale": False,
}
RATES = {"USD": 1.5, "EUR": 1.7}


class LineDataTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = TrackerStore(tmp.name)

    def write(self, game, *lines):
        self.store.card_file(game).write_text("".join(f"{line}\n" for line in lines), encoding="utf-8")

    def price_all(self):
        state = self.store.load_state()
        for card in state["cards"]:
            card.update(PRICED, value=10.0 * card["quantity"], unit_value=10.0)
        self.store.save_state(state)

    def cards(self):
        return {card["source_line"]: card for card in self.store.load_state()["cards"]}

    def assert_unpriced(self, card):
        for field in ("price", "unit_value", "value", "source_price", "price_as_of"):
            self.assertIsNone(card.get(field), field)
        for field in ("set", "image", "source"):
            self.assertEqual(card.get(field), "", field)
        self.assertTrue(card["stale"])

    def test_hand_edited_line_does_not_take_the_data_at_its_position(self):
        for game, old, new in (
            ("MTG", "Sample # abc/1", "Sample # abc/1 (Foil)"),
            ("YGO", "Sample Dragon", "Other Dragon"),
            ("PKM", "Sample Mouse", "Sample Mouse (Foil)"),
        ):
            with self.subTest(game=game):
                self.write(game, old)
                self.price_all()
                self.write(game, new)
                self.assert_unpriced(self.cards()[new])

    def test_inserted_line_is_unpriced_and_the_others_keep_their_own_data(self):
        self.write("MTG", "First", "Second")
        self.price_all()
        self.write("MTG", "New", "First", "Second")

        cards = self.cards()
        self.assert_unpriced(cards["New"])
        self.assertEqual((cards["First"]["price"], cards["Second"]["price"]), (10.0, 10.0))

    def test_added_card_does_not_take_the_data_of_a_card_it_pushes_down(self):
        self.write("YGO", "Sample Dragon")
        self.price_all()
        self.store.add_card("MTG", "Sample")

        cards = self.cards()
        self.assert_unpriced(cards["Sample"])
        self.assertEqual(cards["Sample Dragon"]["price"], 10.0)

    def test_changing_the_card_or_finish_drops_everything_looked_up(self):
        for change in ({"card_line": "Other"}, {"finish": "foil"}):
            with self.subTest(change=change):
                self.write("MTG", "Sample")
                self.price_all()
                card_id = self.cards()["Sample"]["card_id"]
                new_id = self.store.update_card(card_id, change)["card_id"]
                (card,) = self.store.load_state()["cards"]
                self.assertEqual(card["card_id"], new_id)
                self.assert_unpriced(card)

    def test_returning_a_copy_keeps_the_cards_own_data(self):
        self.write("MTG", "2x Sample")
        self.price_all()
        sale = self.store.sell_card(self.cards()["2x Sample"]["card_id"], 1, 8)
        self.store.return_sale(sale["transaction_id"], 1, 8)

        card = self.cards()["2x Sample"]
        self.assertEqual((card["price"], card["value"]), (10.0, 20.0))

    def test_failed_refresh_of_an_edited_line_stays_unpriced(self):
        self.write("MTG", "Sample")
        self.price_all()
        self.write("MTG", "Sample (Foil)")

        with patch("tcg_tracker.pricing.daily_rates", return_value=(RATES, False)), \
                patch("tcg_tracker.pricing.fetch_entry", side_effect=RuntimeError("provider down")):
            (card,) = refresh_collection(self.store, today=date(2026, 1, 2))["cards"]

        self.assert_unpriced(card)


if __name__ == "__main__":
    unittest.main()
