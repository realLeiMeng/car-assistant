# car-assistant

Daily inventory helper for a used-car salesperson. Design: [proposal 0001](docs/proposals/0001-car-assistant.en.md) ([中文](docs/proposals/0001-car-assistant.zh.md)).

## Status

M1 (scrape and diff), M1.5 (rare cases), M2 (posts and replies) and M3 (daily email) are in
place. Each day brings one email per car to post (new, back in stock, price drop, now priced,
and 3 daily picks) with ready-to-copy Xiaohongshu and Marketplace / Kijiji posts, canned
replies and that car's photos, plus one overview email with the counts, the posting schedule,
delisted cars and general replies. Wording lives in
`templates/` (mapping table, hashtag whitelist, replies, lead-ins, claim list, email layout),
reviewed by Lei. Scheduling and alert emails come in M4.

Sending needs `email.to` / `email.from` in `config.yaml` and `GMAIL_APP_PASSWORD=...` in
`.env` (`chmod 600 .env`). Photos are resized to 1280px when Pillow is installed
(`sudo apt install python3-pil`). Claim scanning converts traditional Chinese with the
`opencc` tool (`sudo apt install opencc`) when present.

## Usage

Python 3.11+ and PyYAML; no other dependencies.

```sh
cp config.example.yaml config.yaml      # optional; defaults apply without it
python3 -m car_assistant --bootstrap    # first run: baseline only
python3 -m car_assistant                # daily run: emails the report, records what was reported
python3 -m car_assistant --dry-run      # writes data/preview/*.html; sends and records nothing
python3 -m car_assistant --force-send   # send again today (e.g. after fixing the mapping table)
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
