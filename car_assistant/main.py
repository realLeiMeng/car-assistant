"""Command line: python -m car_assistant [--bootstrap] [--accept-snapshot] [--dry-run] [--force-send] [--listing-file PATH]"""
from __future__ import annotations

import argparse
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import config, mailer, store
from .posts import Builder
from .fetch import HttpFetcher, Response
from .run import BaselineExists, NoBaseline, run


class OfflineFetcher:
    """Serves a saved listing page for /cars and 404 for everything else."""

    def __init__(self, listing_path: str):
        self.html = Path(listing_path).read_text(encoding="utf-8")

    def get(self, url: str) -> Response:
        return Response(200, self.html) if url.endswith("/cars") else Response(404, "")


def main(argv: list[str] | None = None) -> int:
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
    conn = store.connect(cfg["paths"]["db"])
    if args.dry_run:
        mem = sqlite3.connect(":memory:")
        conn.backup(mem)
        conn.close()
        mem.row_factory = sqlite3.Row
        conn = mem

    if args.listing_file:
        fetcher = OfflineFetcher(args.listing_file)
    else:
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

    deliver = preview if args.dry_run else mailer.make_deliver(cfg, general)

    try:
        result = run(
            conn,
            fetcher,
            cfg,
            datetime.now(timezone.utc),
            bootstrap=args.bootstrap,
            accept_snapshot=args.accept_snapshot,
            deliver=None if args.bootstrap else deliver,
            verify=not args.listing_file,
            evidence_dir=None if args.dry_run else cfg["paths"]["evidence_dir"],
            build=None if args.bootstrap else builder,
            force_send=args.force_send or args.dry_run,   # a preview is always rendered
        )
    except (NoBaseline, BaselineExists) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1

    for a in result.alerts:
        print(f"ALERT: {a}", file=sys.stderr)
    if result.status == "bootstrap":
        print(f"baseline built: {result.car_count} cars")
    elif result.delivered and not args.dry_run:
        print(f"sent: {result.local_date}, {len(result.events)} change(s), {len(result.picks)} pick(s)")
    if args.dry_run:
        print("(dry run: nothing was sent or written)", file=sys.stderr)
    return 2 if result.status == "abnormal" else 0
