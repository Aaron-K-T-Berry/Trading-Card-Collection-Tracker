"""Concurrent writers, interrupted changes and durability of the data files."""

import multiprocessing
import os
import stat
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from tcg_tracker import pricing
from tcg_tracker.storage import TrackerStore

CRASHED = 17
# spawn gives each writer a fresh interpreter, like a second worker or the scheduled job.
PROCESSES = multiprocessing.get_context("spawn")
RATES = {"fetched_on": "2026-01-01", "rates": {"USD": 1.0, "EUR": 1.0}}


def _crash_during_sale(directory, card_id, replacements_before_crash):
    """Sell a card, dying without cleanup just before a later file replacement."""
    real_replace = os.replace
    remaining = [replacements_before_crash]

    def replace_then_die(source, target):
        if not remaining[0]:
            os._exit(CRASHED)
        remaining[0] -= 1
        real_replace(source, target)

    store = TrackerStore(directory)
    with patch("os.replace", replace_then_die):
        store.sell_card(card_id, 1, 5, external_reference="order-1")


def _add_transactions(directory, worker, count):
    store = TrackerStore(directory)
    for index in range(count):
        store.add_transaction({"type": "adjustment", "notes": f"{worker}-{index}"})


def _sell_same_reference(directory, card_id):
    TrackerStore(directory).sell_card(card_id, 1, 5, external_reference="order-1")


def _failing_sale(directory, card_id, inside, proceed):
    """Start a sale, wait while another process tries to write, then fail."""
    store = TrackerStore(directory)

    def pause_then_fail(*_args, **_kwargs):
        inside.set()
        proceed.wait(2)
        raise ValueError("sale interrupted")

    with patch.object(store, "update_card", pause_then_fail):
        try:
            store.sell_card(card_id, 1, 5)
        except ValueError:
            pass


class DataDirectoryTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = directory.name
        self.store = TrackerStore(self.directory)
        self.card_id = self.store.add_card("MTG", "Sol Ring", quantity=3, buy_price="2")["card_id"]

    def run_processes(self, target, *argument_sets):
        processes = [PROCESSES.Process(target=target, args=args) for args in argument_sets]
        for process in processes:
            process.start()
        for process in processes:
            process.join(60)
            self.assertFalse(process.is_alive())
        return [process.exitcode for process in processes]

    def quantity(self):
        return sum(entry.quantity for entry in TrackerStore(self.directory).read_entries())

    def sales(self):
        return [row for row in self.store.list_transactions(0) if row["type"] == "sale"]


class ConcurrentWriterTests(DataDirectoryTest):
    def test_separate_processes_do_not_lose_each_others_writes(self):
        codes = self.run_processes(
            _add_transactions, *[(self.directory, worker, 20) for worker in range(4)]
        )

        self.assertEqual(codes, [0] * 4)
        notes = [row["notes"] for row in self.store.list_transactions(0) if row["type"] == "adjustment"]
        self.assertEqual(len(notes), 80)
        self.assertEqual(len(set(notes)), 80)

    def test_simultaneous_repeats_of_a_sale_record_once(self):
        codes = self.run_processes(_sell_same_reference, *[(self.directory, self.card_id)] * 4)

        self.assertEqual(codes, [0] * 4)
        self.assertEqual(len(self.sales()), 1)
        self.assertEqual(self.quantity(), 2)

    def test_a_failed_sale_does_not_undo_another_processes_write(self):
        inside, proceed = PROCESSES.Event(), PROCESSES.Event()
        process = PROCESSES.Process(
            target=_failing_sale, args=(self.directory, self.card_id, inside, proceed)
        )
        process.start()
        self.assertTrue(inside.wait(60))

        # The scheduled refresh writes card history while the sale is still open.
        self.store.save_card_history(
            [{"card_id": "other", "currency": "AUD", "unit_value": 7}], today=date(2026, 1, 2)
        )
        proceed.set()
        process.join(60)

        self.assertEqual(process.exitcode, 0)
        self.assertEqual(self.store.read_card_history()["2026-01-02"], {"other": 7})
        self.assertEqual(self.sales(), [])

    def test_web_refresh_keeps_a_sale_made_while_it_was_fetching(self):
        def sell_then_price(entry, today=None):
            # Sell every copy and buy a different card before the price comes back.
            self.store.sell_card(self.card_id, 3, 5)
            self.store.add_card("MTG", "Counterspell")
            return {"game": entry.game, "name": entry.name, "currency": "AUD", "price": 9,
                    "quantity": entry.quantity, "card_id": self.card_id, "value": 27,
                    "source_line": entry.raw_line, "unit_value": 9}

        with patch.object(pricing, "daily_rates", return_value=(RATES, False)), \
                patch.object(pricing, "fetch_entry", sell_then_price):
            pricing.refresh_collection(self.store)

        (card,) = self.store.load_state()["cards"]
        self.assertEqual(card["source_line"], "Counterspell")
        self.assertIsNone(card.get("value"))
        self.assertEqual(len(self.sales()), 1)

    def test_web_refresh_keeps_a_wishlist_edit_made_while_it_was_fetching(self):
        wishlist_id = self.store.add_wishlist("MTG", "Mana Crypt", "<", 10)["wishlist_id"]

        def edit_then_price(entry, today=None):
            self.store.update_wishlist(wishlist_id, {"target_price": 50})
            return {"game": entry.game, "name": entry.name, "currency": "AUD", "unit_value": 20,
                    "price": 20}

        with patch.object(pricing, "daily_rates", return_value=(RATES, False)), \
                patch.object(pricing, "fetch_entry", edit_then_price):
            pricing.refresh_wishlist(self.store)

        item = self.store.read_wishlist(limit=0)[0]
        self.assertEqual(item["target_price"], 50)
        self.assertTrue(item["is_deal"])


class InterruptedOperationTests(DataDirectoryTest):
    def test_a_sale_killed_at_any_replacement_is_all_or_nothing(self):
        outcomes = []
        for step in range(20):
            with self.subTest(step=step):
                before = (self.quantity(), len(self.sales()))
                (code,) = self.run_processes(_crash_during_sale, (self.directory, self.card_id, step))
                after = (self.quantity(), len(self.sales()))
                self.assertIn(after, [before, (before[0] - 1, before[1] + 1)])
                outcomes.append(after != before)
            if code == 0 or after != before:
                # Start the next step from a fresh card and an unused reference.
                self.setUp()
            if code == 0:
                break
            self.assertEqual(code, CRASHED)
        self.assertEqual(code, 0, "the sale never ran to completion")
        self.assertIn(False, outcomes)
        self.assertIn(True, outcomes[:-1], "no crash happened after the commit point")

    def test_recovery_cannot_overwrite_a_later_writer(self):
        # Two replacements let the sale change some, but not all, of its files.
        for step in (1, 2, 3):
            with self.subTest(step=step):
                self.setUp()
                (code,) = self.run_processes(_crash_during_sale, (self.directory, self.card_id, step))
                self.assertEqual(code, CRASHED)

                # A worker that was already running writes next, then the app restarts.
                self.store.save_card_history(
                    [{"card_id": "other", "currency": "AUD", "unit_value": 7}], today=date(2026, 1, 2)
                )
                self.store.add_transaction({"type": "adjustment", "notes": "later"})
                restarted = TrackerStore(self.directory)

                self.assertEqual(restarted.read_card_history()["2026-01-02"], {"other": 7})
                self.assertIn("later", [row.get("notes") for row in restarted.list_transactions(0)])

    def test_a_repeat_after_an_interrupted_sale_records_once(self):
        (code,) = self.run_processes(_crash_during_sale, (self.directory, self.card_id, 2))
        self.assertEqual(code, CRASHED)

        self.store.sell_card(self.card_id, 1, 5, external_reference="order-1")

        self.assertEqual(len(self.sales()), 1)
        self.assertEqual(self.quantity(), 2)

    def test_an_unreadable_transaction_log_is_never_overwritten(self):
        self.store.transactions_path.write_text("{damaged", encoding="utf-8")

        with self.assertRaises(RuntimeError):
            self.store.sell_card(self.card_id, 1, 5, external_reference="order-1")

        self.assertEqual(self.store.transactions_path.read_text(encoding="utf-8"), "{damaged")
        self.assertEqual(self.quantity(), 3)


@unittest.skipIf(os.name == "nt", "directories cannot be synced on Windows")
class DurabilityTests(DataDirectoryTest):
    def test_every_replacement_and_removal_is_synced_in_order(self):
        events = []
        real = {name: getattr(os, name) for name in ("fsync", "replace", "unlink")}

        def fsync(descriptor):
            kind = "directory" if stat.S_ISDIR(os.fstat(descriptor).st_mode) else "file"
            events.append((f"sync {kind}", None))
            real["fsync"](descriptor)

        def replace(source, target):
            events.append(("replace", Path(target).name))
            real["replace"](source, target)

        def unlink(path, *args, **kwargs):
            if Path(path).name == ".pending-write.json":
                events.append(("remove journal", None))
            real["unlink"](path, *args, **kwargs)

        with patch("os.fsync", fsync), patch("os.replace", replace), patch("os.unlink", unlink):
            self.store.sell_card(self.card_id, 1, 5)

        replaced = [index for index, event in enumerate(events) if event[0] == "replace"]
        self.assertEqual(events[replaced[0]][1], ".pending-write.json")
        for index in replaced:
            self.assertEqual(events[index - 1][0], "sync file", events[index])
            self.assertEqual(events[index + 1][0], "sync directory", events[index])
        removed = events.index(("remove journal", None))
        self.assertGreater(removed, replaced[-1])
        self.assertEqual(events[removed + 1][0], "sync directory")


if __name__ == "__main__":
    unittest.main()
