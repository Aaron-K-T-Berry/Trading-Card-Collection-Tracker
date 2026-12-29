"""Exercise the web refresh and sale endpoints with disposable, offline fixtures.

Run inside the application image with an empty TCG_TRACKER_DATA_DIR and --network none.
"""
import json
import os
import time
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

from tcg_tracker.pricing import comic_graded_price


def main():
    directory = Path(os.environ["TCG_TRACKER_DATA_DIR"])
    assert not directory.exists(), "The smoke test requires a new data directory"
    from app import app

    app.config["TESTING"] = True
    client = app.test_client()
    assert client.get("/health").get_json()["status"] == "ok"
    samples = [
        {"game": "MTG", "card_line": "Raw", "quantity": 2, "buy_price": 5},
        {"game": "PKM", "card_line": "Euro", "buy_price": 10},
        {"game": "PKM", "card_line": "Slab", "grader": "PSA", "grade": "10", "buy_price": 40},
        {"game": "CMC", "card_line": "Comic", "grader": "CGC", "grade": "9.8", "buy_price": 30},
        {"game": "PKM", "card_line": "Own", "grader": "PSA", "grade": "10", "graded_value": 90, "buy_price": 20},
    ]
    ids = []
    for sample in samples:
        response = client.post("/api/add-card", json=sample)
        assert response.status_code == 200, response.get_json()
        ids.append(response.get_json()["card_id"])

    def pokemon(name, finish):
        return {"game": "PKM", "name": name, "price": 10,
                "currency": "EUR" if name == "Euro" else "USD"}

    def graded(card):
        if card["game"] == "CMC":
            return comic_graded_price(card)
        return {"graded_market": 30, "graded_uri": "#"}

    rows = [{"base": "AUD", "quote": currency, "rate": rate, "date": date.today().isoformat()}
            for currency, rate in [("USD", 0.5), ("EUR", 0.4)]]
    with (patch("tcg_tracker.exchange._fetch", return_value=rows),
          patch("tcg_tracker.pricing.fetch_mtg", return_value={"game": "MTG", "name": "Raw", "price": 10, "currency": "USD"}),
          patch("tcg_tracker.pricing.fetch_pokemon", side_effect=pokemon),
          patch("tcg_tracker.pricing.fetch_comic", return_value={"game": "CMC", "name": "Comic", "price": 10, "currency": "USD", "grade_prices": {"9.8": 30}, "uri": "#"}),
          patch("tcg_tracker.pricing.fetch_graded_price", side_effect=graded),
          patch("tcg_tracker.pricing.REQUEST_DELAY_SECONDS", 0)):
        refresh(client)
        cards = [client.get(f"/api/cards/{card_id}").get_json() for card_id in ids]
        assert [card["value"] for card in cards] == [40, 25, 60, 60, 90], cards
        assert [card["profit_loss"] for card in cards] == [30, 15, 20, 30, 70], cards
        assert all(card["currency"] == "AUD" for card in cards)
        assert cards[3]["grade_prices"] == {"9.8": 60}
        dashboard = client.get("/").get_data(as_text=True)
        assert "A$275.00" in dashboard and "A$165.00" in dashboard
        print("Refresh: AUD values 40, 25, 60, 60, 90; total 275; unrealized profit 165")

        cache_path = directory / "exchange_rates.json"
        cache = json.loads(cache_path.read_text())
        cache["fetched_on"] = (date.today() - timedelta(days=1)).isoformat()
        cache_path.write_text(json.dumps(cache))
        with patch("tcg_tracker.exchange._fetch", side_effect=OSError("offline")):
            refresh(client)
        assert "Using cached exchange rates" in client.get("/").get_data(as_text=True)
        assert client.get(f"/api/cards/{ids[1]}").get_json()["value"] == 25
        print("Fallback: previous cached rates used and displayed")

    sale = client.post(f"/api/cards/{ids[0]}/sell", json={"quantity": 1, "unit_price": 30, "fees": 2, "shipping": 3})
    assert sale.status_code == 200, sale.get_json()
    assert sale.get_json()["realized_profit"] == 20, sale.get_json()
    assert "A$255.00" in client.get("/").get_data(as_text=True)
    print("Sale: AUD 20 realized profit; remaining collection AUD 255")


def refresh(client):
    response = client.post("/api/refresh")
    assert response.status_code == 202, response.get_json()
    for _ in range(200):
        status = client.get("/api/refresh/status").get_json()
        if status["state"] in ("complete", "error"):
            assert status["state"] == "complete", status
            assert status["result"]["failures"] == 0, status
            return
        time.sleep(0.05)
    raise AssertionError("Refresh timed out")


if __name__ == "__main__":
    main()
