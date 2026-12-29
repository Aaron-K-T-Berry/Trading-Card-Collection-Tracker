import json
import tempfile
import unittest
from unittest.mock import patch

from tcg_tracker.core import card_identity
from tcg_tracker.importer import parse_collection_csv
from tcg_tracker.pricing import fetch_mtg, search_mtg
from tcg_tracker.storage import TrackerStore


def printing(code, number):
    return {"name": "Sample", "set": code, "set_name": code, "collector_number": number, "prices": {}}


class MagicPrintingTests(unittest.TestCase):
    def test_search_includes_all_pages_and_sets(self):
        with patch("tcg_tracker.pricing.request_json", side_effect=[
            {"data": [printing("one", "1")], "has_more": True, "next_page": "https://api.scryfall.com/page/2"},
            {"data": [printing("two", "1")], "has_more": False},
        ]) as request:
            cards = search_mtg("Sample")
        self.assertIn("unique=prints", request.call_args_list[0].args[0])
        self.assertEqual([c["card_line"] for c in cards], ["Sample # one/1", "Sample # two/1"])

    def test_exact_lookup_rejects_wrong_set(self):
        with patch("tcg_tracker.pricing.request_json", return_value=printing("two", "1")):
            with self.assertRaisesRegex(ValueError, "mismatch"):
                fetch_mtg("Sample # one/1")
        with patch("tcg_tracker.pricing.request_json", return_value=printing("one", "1")) as request:
            self.assertEqual(fetch_mtg("Sample # one/1")["card_line"], "Sample # one/1")
            self.assertTrue(request.call_args.args[0].endswith("/one/1"))

    def test_exact_lookup_rejects_different_card_with_matching_identifier(self):
        wrong = {**printing("one", "1"), "name": "Different card"}
        with patch("tcg_tracker.pricing.request_json", return_value=wrong):
            with self.assertRaisesRegex(ValueError, "card name mismatch"):
                fetch_mtg("Sample # one/1")

    def test_exact_lookup_accepts_flavor_and_face_names(self):
        card = {**printing("one", "1"), "name": "Front // Back", "flavor_name": "Alternate",
                "card_faces": [{"name": "Front"}, {"name": "Back"}]}
        with patch("tcg_tracker.pricing.request_json", return_value=card):
            for name in ("Front // Back", "alternate", "Front", "Back", "Front (Borderless)"):
                with self.subTest(name=name):
                    self.assertEqual(fetch_mtg(f"{name} # one/1")["card_line"], "Alternate # one/1")

    def test_import_set_column(self):
        row = parse_collection_csv(b"Card Name,Set Code,Collector Number\nSample,mh3,241\n")[0]
        self.assertEqual(row["card_line"], "Sample # mh3/241")

    def test_confirming_set_moves_history(self):
        with tempfile.TemporaryDirectory() as folder:
            store = TrackerStore(folder)
            old = store.add_card("MTG", "Sample # 1")
            store.card_history_path.write_text(json.dumps({"2026-01-01": {old["card_id"]: 3}}))
            result = store.update_card(old["card_id"], {"card_line": "Sample # one/1"})
            history = store.read_card_history()["2026-01-01"]
            self.assertEqual(history[card_identity("MTG", result["line"])], 3)
            self.assertNotIn(old["card_id"], history)


if __name__ == "__main__":
    unittest.main()
