"""Wishlist parsing & deal detection."""
import json
import os
import time
from contextlib import nullcontext
from datetime import datetime

from tcg.config import (
    REQUEST_DELAY,
    WISHLIST_ALERTED_FILE,
    WISHLIST_CACHE_FILE,
    WISHLIST_COOLDOWN_DAYS,
    WISHLIST_FILE,
)
from tcg_tracker.core import parse_collection_line
from tcg_tracker.exchange import convert_card
from tcg_tracker.files import durable_write
from tcg_tracker.pricing import fetch_entry, price_to_float


def parse_wishlist_entry(line):
    """Parse one wishlist.txt line. Returns dict or None if invalid/comment."""
    line = line.strip()
    if not line or line.startswith('#'):
        return None
    game = 'MTG'
    if line.upper().startswith('[YGO]'):
        game = 'YGO'
        line = line[5:].strip()
    elif line.upper().startswith('[PKM]'):
        game = 'PKM'
        line = line[5:].strip()
    elif line.upper().startswith('[CMC]'):
        game = 'CMC'
        line = line[5:].strip()
    if '|' not in line:
        return None
    card_part, target_part = line.split('|', 1)
    card_line = card_part.strip()
    target_str = target_part.strip().replace('$', '').strip()
    operator = '<'
    for op in ('<=', '>=', '<', '>'):
        if target_str.startswith(op):
            operator = op
            target_str = target_str[len(op):].strip()
            break
    try:
        return {
            'card_line': card_line,
            'game': game,
            'target_price': float(target_str),
            'operator': operator,
        }
    except ValueError:
        return None


def is_deal(price, op, target):
    """True iff `price` satisfies `op target`. Operators: <, <=, >, >=."""
    if op == '<':
        return price < target
    if op == '<=':
        return price <= target
    if op == '>':
        return price > target
    if op == '>=':
        return price >= target
    return False


def should_send_alert(card_key, alerted, cooldown_days=WISHLIST_COOLDOWN_DAYS):
    """True if card_key has never been alerted or cooldown has elapsed."""
    if card_key not in alerted:
        return True
    try:
        last = datetime.strptime(alerted[card_key], '%Y-%m-%d')
        return (datetime.now() - last).days >= cooldown_days
    except (ValueError, TypeError):
        return True


def _price_label(operator, target):
    return f"{operator} {target:.2f}"


def _load_alerted():
    if not os.path.exists(WISHLIST_ALERTED_FILE):
        return {}
    try:
        with open(WISHLIST_ALERTED_FILE) as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError) as e:
        print(f"Warning: could not read {WISHLIST_ALERTED_FILE}: {e}")
        return {}


def _read_entries():
    if not os.path.exists(WISHLIST_FILE):
        return []
    with open(WISHLIST_FILE, encoding='utf-8') as f:
        return [entry for entry in (parse_wishlist_entry(line) for line in f) if entry]


def _current_items(cache_items):
    """Drop targets removed while fetching and apply any edited ones."""
    current = {(entry['game'], entry['card_line']): entry for entry in _read_entries()}
    items = []
    for item in cache_items:
        entry = current.get((item['game'], item['card_line']))
        if entry is None:
            continue
        target, op, price = entry['target_price'], entry['operator'], item['current_price']
        items.append({
            **item,
            'target_price': target,
            'target_label': _price_label(op, target),
            'operator': op,
            'is_deal': price is not None and is_deal(price, op, target),
        })
    return items


def _save_wishlist_cache(items):
    payload = {
        'last_updated': datetime.now().strftime('%Y-%m-%d'),
        'items': items,
    }
    try:
        durable_write(WISHLIST_CACHE_FILE, json.dumps(payload, indent=2).encode('utf-8'))
        print(f"Updated {WISHLIST_CACHE_FILE}")
    except OSError as e:
        print(f"Error saving wishlist cache: {e}")


def process_wishlist(rates=None, rate_stale=False, lock=nullcontext):
    """Fetch prices for all wishlist entries, return list of deal dicts.

    lock is held while the result is merged into the files, not while fetching.
    """
    if not os.path.exists(WISHLIST_FILE):
        return []

    alerted = _load_alerted()
    entries = _read_entries()

    if not entries:
        return []

    print(f"Checking {len(entries)} wishlist card(s)...")
    today = datetime.now().strftime('%Y-%m-%d')
    wishlist_items = []
    cache_items = []
    new_alerts = {}

    for entry in entries:
        try:
            card_entry = parse_collection_line(entry['card_line'], entry['game'])
            data = fetch_entry(card_entry)
            if rates is not None:
                data = convert_card(data, rates, rate_stale)
        except Exception as exc:
            print(f"[{entry['game']}] Error fetching {entry['card_line']}: {exc}")
            data = None

        if not data:
            print(f"[Wishlist] Skipped (No data): {entry['card_line']}")
            cache_items.append({
                'game': entry['game'],
                'card_line': entry['card_line'],
                'name': entry['card_line'],
                'target_price': entry['target_price'],
                'target_label': _price_label(entry['operator'], entry['target_price']),
                'operator': entry['operator'],
                'current_price': None,
                'set': '',
                'image': '',
                'uri': '#',
                'is_deal': False,
            })
            time.sleep(REQUEST_DELAY)
            continue

        raw_price = data.get('unit_value') if data.get('unit_value') is not None else data.get('price')
        current_float = price_to_float(raw_price)
        current = current_float if current_float is not None else 'N/A'

        target, op = entry['target_price'], entry['operator']
        deal = False
        savings = 0.0
        if current != 'N/A':
            deal = is_deal(current, op, target)
            savings = round(abs(target - current), 2)
            extra = f" — SNIPER DEAL! Save ${savings:.2f}" if deal else ""
            print(f"[Wishlist] {data['name']}: ${current:.2f} vs target {op}${target:.2f}{extra}")
        else:
            print(f"[Wishlist] {data['name']}: N/A vs target {op}${target:.2f}")

        card_key = f"wishlist|{entry['game']}|{entry['card_line']}"
        cache_items.append({
            'game': entry['game'],
            'card_line': entry['card_line'],
            'name': data.get('name') or entry['card_line'],
            'target_price': target,
            'target_label': _price_label(op, target),
            'operator': op,
            'current_price': current if current != 'N/A' else None,
            'currency': data.get('currency', 'USD'),
            'set': data.get('set', ''),
            'image': data.get('image', ''),
            'uri': data.get('uri', '#'),
            'is_deal': deal,
        })
        wishlist_items.append({
            'data': data,
            'current_price': current,
            'target_price': target,
            'operator': op,
            'savings': savings,
            'is_deal': deal,
            'needs_alert': should_send_alert(card_key, alerted) if deal else False,
        })
        if deal:
            new_alerts[card_key] = today
        time.sleep(REQUEST_DELAY)

    with lock():
        _save_wishlist_cache(_current_items(cache_items))
        try:
            merged = {**_load_alerted(), **new_alerts}
            durable_write(WISHLIST_ALERTED_FILE, json.dumps(merged, indent=2).encode('utf-8'))
        except OSError as e:
            print(f"Error saving wishlist alert log: {e}")
    return wishlist_items
