# car-assistant

Daily inventory helper for a used-car salesperson. Design: [proposal 0001](docs/proposals/0001-car-assistant.en.md) ([中文](docs/proposals/0001-car-assistant.zh.md)).

## Status

M1 (scrape and diff), M1.5 (rare cases) and M2 (posts and replies) are in place. The report,
with each car's Xiaohongshu and Marketplace / Kijiji posts and canned replies, is printed to
stdout; email arrives in M3. Post wording lives in `templates/` (mapping table, hashtag
whitelist, replies, lead-ins, claim list), reviewed by Lei.

## Usage

Python 3.11+ and PyYAML; no other dependencies.

```sh
cp config.example.yaml config.yaml      # optional; defaults apply without it
python3 -m car_assistant --bootstrap    # first run: baseline only
python3 -m car_assistant                # daily run: prints the report, records what was reported
python3 -m car_assistant --dry-run      # same, but writes nothing to the database
python3 -m car_assistant --accept-snapshot          # accept a sudden drop in car count as real
python3 -m car_assistant --listing-file saved.html  # offline, from a saved listing page
python3 -m car_assistant --no-photos                # skip detail pages and photo downloads
```

Alerts go to stderr prefixed `ALERT:`. Exit code 2 means an abnormal run (nothing written).

## Tests

```sh
python3 -m unittest discover -s tests -t .
```

`tests/fixtures/` holds the real Motor One pages saved during the M0.5 checks (2026-12-17).
