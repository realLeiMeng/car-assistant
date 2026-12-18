# car-assistant

Daily inventory helper for a used-car salesperson. Design: [proposal 0001](docs/proposals/0001-car-assistant.en.md) ([中文](docs/proposals/0001-car-assistant.zh.md)).

## Status

M1 (scrape and diff), M1.5 (rare cases), M2 (posts and replies) and M3 (daily email) are in
place. Each day brings one email per car to post (new, back in stock, price drop, now priced,
and 3 daily picks) with ready-to-copy Xiaohongshu and Marketplace / Kijiji posts, canned
replies and that car's photos, plus one overview email with the counts, the posting schedule,
delisted cars and general replies. Wording lives in
`templates/` (mapping table, hashtag whitelist, replies, lead-ins, claim list, email layout),
reviewed by Lei. M4 adds the 07:00 systemd timer, alert emails to Lei and an external heartbeat.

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

Alerts go to stderr prefixed `ALERT:` and, outside `--dry-run`, by email to `email.alert_to`
(Lei only; never the user): any alert, an abnormal run, a failed send or a crash. If
`heartbeat_url` is set, a successful run pings it and a failed one pings `<url>/fail`; the
heartbeat service also notices a missing ping, which covers the VM or Gmail being down.

Exit codes: 0 ok, 1 error or failed send, 2 abnormal run (nothing written), 3 another run in progress.

## Running daily (M4)

`deploy/install.sh` installs the committed code to `/opt/car-assistant`, creates the
`car-assistant` system user with its state (config, `.env`, database, photos) in
`/var/lib/car-assistant`, and installs a systemd timer for 07:00 America/Vancouver
(`Persistent=true`: a run missed while the VM was off happens at boot). Logs go to journald.

```sh
deploy/install.sh --config config.yaml --env .env   # first install; paths in config.yaml must be relative
car-assistant --bootstrap                           # baseline, as the service user
car-assistant --dry-run                             # check the emails in /var/lib/car-assistant/data/preview/
deploy/install.sh --enable                          # start the daily timer
systemctl list-timers car-assistant.timer           # next run
journalctl -u car-assistant.service --since today   # today's log
git pull && deploy/install.sh                       # deploy an update
```

For the heartbeat, create a check on healthchecks.io (period 1 day, grace about 2 hours) and
put its ping URL in `heartbeat_url`.

## Tests

```sh
python3 -m unittest discover -s tests -t .
```

`tests/fixtures/` holds the real Motor One pages saved during the M0.5 checks (2026-12-17).
