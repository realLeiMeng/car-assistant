"""Command line: python -m car_assistant [--bootstrap] [--accept-snapshot] [--dry-run] [--listing-file PATH]"""
from __future__ import annotations

import argparse
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import config, report, store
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
    p.add_argument("--dry-run", action="store_true", help="print the report; write nothing to the database")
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

    builder = Builder(cfg, fetcher, photos=not (args.no_photos or args.listing_file or args.dry_run))

    def deliver(result) -> None:
        # Stand-in for the M3 email: print the report.
        print(report.render(result, cfg["dealer"]["domain"], builder.general_replies()))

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
        )
    except (NoBaseline, BaselineExists) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1

    for a in result.alerts:
        print(f"ALERT: {a}", file=sys.stderr)
    if result.status == "bootstrap":
        print(f"baseline built: {result.car_count} cars")
    if args.dry_run:
        print("(dry run: nothing was written)", file=sys.stderr)
    return 2 if result.status == "abnormal" else 0
