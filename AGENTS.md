# Agent guide

## Data files

The web workers and the scheduled refresh write the same files, so every writer
must share one lock. `tcg_tracker/files.py` explains how it works.

- Wrap each complete read-modify-write in `TrackerStore.transaction()`, or in
  `TrackerStore.locked()` when only one file is written or the writer calls
  `durable_write` itself.
- Inside a transaction, read and write through the store so that uncommitted
  changes are visible and are committed together.
- Do not replace a data file with a plain `open(..., "w")`. Use the store's
  writers or `durable_write`.
- Fetch from the network outside the lock, then re-read current data under the
  lock and merge into it.
- Add a regression test to `tests/test_concurrency.py` for a new writer.

## Checks

Run the tests, lint and security scan in a throwaway container. The source is
mounted read-only and copied, so nothing is written to the checkout.

```sh
docker build -t tracker:test .
docker run --rm --user root -v "$PWD":/src:ro -e PYTHONDONTWRITEBYTECODE=1 tracker:test sh -c '
  cp -r /src /work && cd /work &&
  pip install -q -r requirements-dev.txt &&
  python -m unittest discover -s tests &&
  ruff check --no-cache . &&
  bandit -q -r app.py tcg tcg_tracker'
```

Bandit reports a B310 warning for the URL request in `tcg_tracker/exchange.py`,
so the last command exits non-zero until that is resolved.
