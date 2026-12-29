# Multi TCG Tracker

A self-hosted collection and price tracker for Magic: The Gathering, Yu-Gi-Oh!, and Pokemon cards, plus raw and graded comic books. It includes a responsive light/dark dashboard, collection management, portfolio analytics, wishlist targets, transactions, imports, and backups.

## Features

- Track MTG, Yu-Gi-Oh!, and Pokemon cards in one collection.
- Track raw and graded comic books (CGC, CBCS, PGX) with prices from PriceCharting, including Signature, Qualified, and Restored labels.
- View collection value, profit/loss, data freshness, and price history.
- Browse a responsive card gallery with card art, set, finish, condition, quantity, and value.
- Switch the collection between a detailed list (with per-card sparklines and latest price change) and an art-first binder view with pointer tilt and a foil sheen.
- Grade any card into a slab (PSA, BGS, CGC, SGC, TAG, ACE, or other) with its own label, cert number, and graded value.
- Search supported card databases and add cards from the web interface.
- Open any card for a larger image, per-card history, source details, editing, sales, or archival.
- Watch and manage wishlist targets with current prices, progress, alert controls, and deal indicators.
- Record purchases, partial or complete sales, fees, shipping, and realized profit/loss.
- Review daily movers, value allocation, concentration, provider failures, and suspicious history points.
- Preview and import common collection CSV exports without replacing existing cards.
- Download portable backups, restore safely, and keep rotating daily backups in `data/backups`.
- Refresh in the background with progress, API pacing, retry, rate-limit backoff, and a cross-process lock.
- Keep last-known values when individual lookups fail.
- Skip portfolio-history writes whenever a provider lookup fails.
- Track price source, currency, finish, freshness, and transparent condition-adjusted estimates.
- Convert provider prices to AUD using daily Frankfurter reference rates, with a cached fallback.
- Generate an Excel export and a standalone HTML report.
- Track per-card history, daily movers, gainers, and losers.
- Send optional Discord value and wishlist deal alerts.
- Run locally, with Docker Compose, or as a Portainer stack.

## Quick Start

Requirements: Python 3.12 (the pinned dependencies are tested on 3.12).

```powershell
git clone https://github.com/jbright471/Trading-Card-Collection-Tracker.git
cd Trading-Card-Collection-Tracker
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
New-Item -ItemType Directory -Force data
Copy-Item examples\my_cards.example.txt data\my_cards.txt
Copy-Item examples\wishlist.example.txt data\wishlist.txt
$env:TCG_TRACKER_DATA_DIR = "$PWD\data"
python app.py
```

Open [http://localhost:8084](http://localhost:8084). Windows users can also run `Run Web App.bat` after installing the requirements.

The dashboard works with an empty `data` folder, so copying the examples is optional.

## Collection Format

The recommended collection file is `data/my_cards.txt`. Lines without a game prefix are treated as MTG cards.

```text
Lightning Bolt #150
2x Sol Ring (Foil) | 1.50
[YGO] Dark Magician
[PKM] Pikachu #base1-58
```

Supported modifiers:

- `2x` sets quantity.
- `(Foil)` or `(Etched)` sets finish.
- `[LP]`, `[MP]`, or another condition follows the card name.
- `{PSA 10}` marks a graded card. `{PSA 10 #12345678 = 120.00}` adds a cert number and graded value; use `GRADED` when the company is unknown.
- `| 1.50` records the per-card purchase price.
- `[MTG]`, `[YGO]`, `[PKM]`, or `[CMC]` (comics) selects a game in the unified file.

Condition valuations are estimates based on the provider market price: M 105%, NM 100%, LP 85%, MP 70%, HP 50%, and damaged 30%. The card detail drawer shows both the provider market price and the adjusted estimate.

For compatibility, the web app also reads separate `mtg_cards.txt`, `ygo_cards.txt`, and `pkm_cards.txt` files when `my_cards.txt` does not exist.

## Comic Books

Comics are priced from [PriceCharting](https://www.pricecharting.com), where every printing and variant (newsstand, reprints, facsimiles, foils) has its own page. PriceCharting does not answer the tracker's searches, so on the **Add Card** page choose **Comics**, find the exact issue on PriceCharting, and paste its address. Typing a title instead gives you a link that opens PriceCharting's own search.

A comic line ends with its PriceCharting page after `#`:

```text
[CMC] Amazing Spider-Man #300 (1988) # amazing-spider-man/amazing-spider-man-300-1988 {CGC 9.8 #1234567} | 1800.00
[CMC] Amazing Spider-Man [Newsstand] #300 (1988) # amazing-spider-man/amazing-spider-man-newsstand-300-1988
[CMC] Amazing Spider-Man #300 (1988) # amazing-spider-man/amazing-spider-man-300-1988 {CBCS 9.6 SIGNATURE = 900.00}
```

- Comic slabs use CGC, CBCS, PGX, or `GRADED`, on the 0.5-10.0 comic scale.
- Add `SIGNATURE`, `QUALIFIED`, or `RESTORED` after the grade for those label types; no word means a Universal label.
- Raw comics use PriceCharting's ungraded price.
- Slabs use the price for their grade. PriceCharting lists only some grades (for example 9.8, 9.6, 9.4, 9.2, 9.0, 8.0); an unlisted grade uses the next lower listed one and is marked **Nearest grade**. Grades below the lowest listed one fall back to the ungraded price.
- PriceCharting does not split prices by label type, so Signature, Qualified, and Restored slabs get the Universal price, marked **Universal price**, until you enter your own value.
- The card drawer lists PriceCharting's price for every grade it shows, and CGC cert numbers link to CGC's verification page.

## Wishlist Format

Create `data/wishlist.txt` with one target per line:

```text
Lightning Bolt #150 | < 2.00
[YGO] Dark Magician | <= 10.00
[PKM] Pikachu #base1-58 | < 20.00
```

Supported operators are `<`, `<=`, `>`, and `>=`. Targets can also be added, edited, muted, and removed from the dashboard.

## Collection Management

Select any tracked card to open its detail drawer. From there you can:

- Edit quantity, condition, finish, name/ID, and purchase price.
- Review per-card price history and provider metadata.
- Record a partial or complete sale with fees and shipping.
- Archive a card without recording a sale or permanently delete it.
- Open **Got It Graded?** to seal a card in a slab, including one copy out of a stack. **Crack it out** reverses it.

A new card, or one whose name/ID or finish changes, has no price until it is refreshed. The same applies to any line you change by hand in a collection file, including its quantity, condition or purchase price.

Pokemon slabs are priced automatically for their exact company and grade from [PriceCharting](https://www.pricecharting.com), when you seal them and on every refresh. Comic slabs are priced from PriceCharting too; see **Comic Books** above. Grades below 10 use PriceCharting's all-company price for that grade. Enter your own value to override the lookup; **See recent sold prices** opens matching sold listings. Magic and Yu-Gi-Oh! slabs, and cards or grades PriceCharting does not list, need your own value; until then they use the ungraded market price and are marked **Ungraded price**.

PriceCharting's terms allow personal use of its prices with a visible link. Do not expose them through a public deployment without its permission.

Sales and purchases appear under **Data > Activity**. Realized and unrealized profit remain separate.

Scripts can record sales and returns over HTTP:

- `POST /api/cards/<card_id>/sell` takes `quantity`, `unit_price`, and optionally `fees`, `shipping`, `notes`, and `external_reference`. Repeating a reference for the same card returns the original sale without recording it again, so use a distinct reference for each card sold.
- `POST /api/transactions/<transaction_id>/return` takes `quantity`, `refund_amount`, and optionally `notes`. It restores the card with its purchase price, even if its line was removed, and logs a refund. It has no repeat protection: after a lost response, check the transaction list before retrying.

With a PIN set, these need the same unlocked session and security token as the web interface.

### How data is protected

The web app and the scheduled refresh take an operating-system lock on the data folder (`.data.lock`) while they change files. A change spanning several files is first written to `.pending-write.json`, so one interrupted by a crash or power cut is completed by the next process to use the folder. Keep the data folder on a local disk and run every writer on the same machine, because network shares may not honour the lock. Text editors do not take it: stop the app before editing data files by hand. On Windows, file contents are flushed to disk but folder entries cannot be, so protection against power loss is weaker there.

## Import And Backup

The **Data > Import & Backup** view previews CSV rows before importing them. It recognizes common headings such as card name, product line, collector number, set code, quantity, printing, condition, price paid, grader, grade, cert number, and graded value. For comics, use `Comics` as the game and put the PriceCharting page in the name, as in `Amazing Spider-Man #300 (1988) # amazing-spider-man/amazing-spider-man-300-1988`.

The backup ZIP contains collection and wishlist files, histories, transactions, caches, and preferences. It does not contain environment variables, webhook URLs, PINs, or other secrets. A daily rotating backup is also written under the mounted `data/backups` directory.

## Docker And Portainer

Create the local data directory, then start the stack:

```powershell
New-Item -ItemType Directory -Force data
docker compose up -d --build
```

The stack publishes port `8084`, mounts `./data` at `/data`, and includes a health check. In Portainer, deploy `compose.yml` as a Git-backed stack or paste its contents into the web editor.

Your Docker host must allow container user `1000` to write to the mounted `data` directory. See [docs/PORTAINER.md](docs/PORTAINER.md) for deployment and scheduling details.

### Fork image and upstream updates

This fork publishes `ghcr.io/aaron-k-t-berry/trading-card-collection-tracker`
from CI on pushes to `main`. Each image has a commit-SHA tag and a rolling `main` tag. Registry
tags can be moved; use a digest for an immutable reference. After CI publishes it, pull a specific SHA tag and set
`image:` in your stack to that reference (or use its registry digest). Keep
`./data:/data` and the existing environment settings. The package may need to
be made public or the host authenticated to GHCR before it can pull.

To update from [upstream](https://github.com/jbright471/Trading-Card-Collection-Tracker):

1. Fetch upstream into a local remote and merge its chosen commit into a branch
   based on this fork's `main`; review conflicts and changes to deployment files.
2. Review and deliberately update the Python base digest and pinned dependencies
   when needed. Run `python -m unittest discover -s tests` with the pinned
   requirements installed, and open a PR to run CI's tests and image build.
3. After review and merge, select the new published commit-SHA image and verify
   it on a stock instance with persistent data and `/health` before rollout.
   Back up existing data before upgrading an instance with a collection.

## Refresh Options

The `Refresh Prices` button updates the web dashboard, collection history, and wishlist cache.

The full scheduled refresh also creates the Excel and standalone HTML reports, per-card history, movers, and optional Discord alerts:

```powershell
$env:TCG_TRACKER_DATA_DIR = "$PWD\data"
python price_tracker.py
```

For Docker:

```text
docker exec tcg-tracker python price_tracker.py
```

Run that command from cron, Task Scheduler, or another scheduler at the interval you prefer. A daily run is usually enough for a personal collection.

## Configuration

Copy `.env.example` to `.env` when using Docker Compose, or set the same values in your environment or Portainer stack.

Important settings:

| Variable | Default | Purpose |
| --- | --- | --- |
| `TCG_TRACKER_DATA_DIR` | `.` | Location for collection and generated data. |
| `DISCORD_WEBHOOK_URL` | empty | Enables optional Discord alerts. |
| `ALERT_THRESHOLD_PERCENT` | `10.0` | Minimum percentage change that triggers a collection alert. |
| `REQUEST_DELAY` | `0.75` | Delay between card lookups. |
| `SCRYFALL_MIN_INTERVAL_SECONDS` | `0.65` | Minimum spacing between Scryfall requests. |
| `HTTP_MAX_RETRIES` | `4` | Retries for rate-limited requests. |
| `WISHLIST_COOLDOWN_DAYS` | `7` | Days between repeat deal alerts. |
| `HISTORY_RETENTION_DAYS` | `90` | Collection history retention window. |
| `TCG_TRACKER_PIN` | empty | Optional PIN required for collection-changing actions and private downloads. |
| `TCG_TRACKER_SECRET_KEY` | derived locally | Stable session key; set a long random value when using a PIN with multiple containers. |

## Data Privacy

Collection files, wishlist files, caches, exports, charts, and generated reports are ignored by Git. Only harmless example files are included in this repository. Docker also excludes local collection data from the image build context.

An optional PIN protects collection-changing actions and private downloads. It is still best to keep the app on a trusted local network or access it through an authenticated reverse proxy or VPN; do not publish it directly to the internet.

## Project Layout

| Path | Purpose |
| --- | --- |
| `app.py` | Main Flask web application. |
| `tcg_tracker/` | Dashboard storage, parsing, search, and refresh logic. |
| `tcg/` | Scheduled report, history, wishlist, and notification pipeline. |
| `templates/`, `static/` | Responsive dashboard, card manager, data tools, and add-card interface. |
| `examples/` | Safe starter collection and wishlist files. |
| `tests/` | Offline unit and route tests. |
| `Dockerfile`, `compose.yml` | Docker and Portainer deployment. |

Price data comes from Scryfall, YGOPRODeck, TCGdex, and PriceCharting (graded Pokemon cards). Availability and market coverage depend on those services.

## License

The code is available under the [MIT License](LICENSE). Card data, prices, and images belong to their providers and follow their own terms.

### Currency and historical data

Collection and wishlist refreshes convert USD and EUR market prices, including graded prices, to AUD. Buy prices, own graded values, wishlist targets, sale prices, fees and shipping are entered in AUD. The latest validated rates are cached in `exchange_rates.json`; if the service is unavailable the last valid rates are used. If no rates are available, refresh fails instead of treating foreign amounts as AUD.

Existing collection lines and transactions are treated as AUD amounts; review any that were entered in another currency. Old USD or mixed-currency history remains in its original files and is not combined with the new AUD history. Refresh prices to populate the AUD totals and history.

Magic printings can be identified as `Card name # set-code/collector-number` (for example `Card name # mh3/241`). Search on Add shows all available printings. To confirm an existing printing, edit its collection line to add the set code; its price history is retained. Existing number-only lines continue to work. CSV imports accept a `Set Code` column alongside `Collector Number`.
