"""Command line: python -m car_assistant [--bootstrap] [--accept-snapshot] [--dry-run] [--force-send] [--listing-file PATH]

Exit codes: 0 ok, 1 error or failed delivery, 2 abnormal run (nothing written), 3 another run in progress.
Any alert, abnormal run, failed delivery or crash emails Lei (email.alert_to), never the user."""
from __future__ import annotations

import argparse
import fcntl
import smtplib
import sqlite3
import sys
import traceback
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from . import alert, config, heartbeat, mailer, store
from .posts import Builder
from .fetch import HttpFetcher, Response
from .run import BaselineExists, NoBaseline, run


class OfflineFetcher:
    """Serves a saved listing page for /cars and 404 for everything else."""

    def __init__(self, listing_path: str):
        self.html = Path(listing_path).read_text(encoding="utf-8")

    def get(self, url: str) -> Response:
        return Response(200, self.html) if url.endswith("/cars") else Response(404, "")


EXIT_OK, EXIT_ERROR, EXIT_ABNORMAL, EXIT_LOCKED = 0, 1, 2, 3


def main(argv: list[str] | None = None, *, fetcher=None, smtp_factory=smtplib.SMTP_SSL,
         opener=urllib.request.urlopen, now: datetime | None = None) -> int:
    p = argparse.ArgumentParser(prog="car_assistant", description=__doc__)
    p.add_argument("--config", default="config.yaml", help="config file (defaults apply if missing)")
    p.add_argument("--bootstrap", action="store_true", help="first run: build the baseline only")
    p.add_argument("--accept-snapshot", action="store_true", help="accept today's lower car count as real")
    p.add_argument("--dry-run", action="store_true",
                   help="write the emails to data/preview/; send nothing, write nothing to the database")
    p.add_argument("--force-send", action="store_true", help="send even if today's email already went out")
    p.add_argument("--listing-file", help="use a saved listing page instead of fetching (no sold check, no photos)")
    p.add_argument("--no-photos", action="store_true", help="skip detail pages and photo downloads")
    args = p.parse_args(argv)

    cfg = config.load(args.config)
    now = now or datetime.now(timezone.utc)
    local_date = now.astimezone(ZoneInfo(cfg["schedule_tz"])).date().isoformat()

    # One run at a time (a manual run during the 07:00 run, or a slow run overlapping the next).
    lock_path = Path(cfg["paths"]["lock"])
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    lock = open(lock_path, "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print("error: another run is in progress; exiting", file=sys.stderr)
        return EXIT_LOCKED
    result, error, code = _run(args, cfg, now, fetcher, smtp_factory)   # lock released at exit

    for a in (result.alerts if result else []):
        print(f"ALERT: {a}", file=sys.stderr)
    if error:
        print(error, file=sys.stderr)
    if args.dry_run:
        print("(dry run: nothing was sent or written)", file=sys.stderr)
        return code

    # Alert email to Lei only; then the heartbeat (proposal 6, 8 M4).
    alert_failed = None
    if alert.needs_alert(result, error):
        try:
            alert.send(cfg, alert.compose(cfg, result, error, local_date), smtp_factory)
        except Exception as e:  # noqa: BLE001
            alert_failed = f"alert email failed: {e}"
            print(f"ERROR: {alert_failed}", file=sys.stderr)
    if not args.bootstrap:
        ok = error is None and result is not None and result.status != "abnormal" and not result.send_failed
        hb_error = heartbeat.ping(cfg["heartbeat_url"], ok and alert_failed is None, opener)
        if hb_error:
            print(f"ERROR: {hb_error}", file=sys.stderr)
    return code


def _run(args, cfg: dict, now: datetime, fetcher, smtp_factory):
    """(result, error text, exit code). Never raises: a crash becomes an alert."""
    try:
        return _run_inner(args, cfg, now, fetcher, smtp_factory)
    except (NoBaseline, BaselineExists) as e:
        return None, f"error: {e}", EXIT_ERROR
    except Exception:  # noqa: BLE001
        return None, traceback.format_exc(), EXIT_ERROR


def _run_inner(args, cfg: dict, now: datetime, fetcher, smtp_factory):
    conn = store.connect(cfg["paths"]["db"])
    if args.dry_run:
        mem = sqlite3.connect(":memory:")
        conn.backup(mem)
        conn.close()
        mem.row_factory = sqlite3.Row
        conn = mem

    if fetcher is None and args.listing_file:
        fetcher = OfflineFetcher(args.listing_file)
    elif fetcher is None:
        f = cfg["fetch"]
        fetcher = HttpFetcher(f["user_agent"], f["min_interval_s"], f["retries"], f["backoff_s"], f["timeout_s"])

    builder = Builder(cfg, fetcher, photos=not (args.no_photos or args.listing_file))
    general = builder.general_replies()

    def preview(result) -> None:
        """Every email as HTML in the preview folder, numbered in inbox order (overview first)."""
        out = Path(cfg["paths"]["preview"])
        out.mkdir(parents=True, exist_ok=True)
        for old in out.glob("*.html"):
            old.unlink()
        messages = list(reversed(mailer.build_all(result, cfg, general)))
        total = 0
        for i, (key, msg, att) in enumerate(messages):
            (out / f"{i:02d}.html").write_text(msg.get_body(("html",)).get_content(), encoding="utf-8")
            size = att.total if att else 0
            total += size
            print(f"{i:02d}.html  {msg['Subject']}" + (f"  ({len(att.files)} photos, {size / 1024 / 1024:.1f} MB)" if att else ""))
        resized = all(att.resized for _, _, att in messages if att)
        print(f"preview: {out}/ — {len(messages)} emails, {total / 1024 / 1024:.1f} MB of photos"
              f"{'' if resized else ' (not resized: Pillow missing)'}")

    deliver = preview if args.dry_run else mailer.make_deliver(cfg, general, smtp_factory=smtp_factory)

    result = run(
            conn,
            fetcher,
            cfg,
            now,
            bootstrap=args.bootstrap,
            accept_snapshot=args.accept_snapshot,
            deliver=None if args.bootstrap else deliver,
            verify=not args.listing_file,
            evidence_dir=None if args.dry_run else cfg["paths"]["evidence_dir"],
            build=None if args.bootstrap else builder,
            force_send=args.force_send or args.dry_run,   # a preview is always rendered
    )
    if result.status == "bootstrap":
        print(f"baseline built: {result.car_count} cars")
    elif result.delivered and not args.dry_run:
        print(f"sent: {result.local_date}, {len(result.events)} change(s), {len(result.picks)} pick(s)")
    else:
        cars = "no listing" if result.car_count is None else f"{result.car_count} cars"
        print(f"run: {result.status}, {cars}, {len(result.events)} change(s), no email sent")
    code = EXIT_ABNORMAL if result.status == "abnormal" else EXIT_ERROR if result.send_failed else EXIT_OK
    return result, None, code
