"""Test helpers: build listing pages from the real fixture and fake the network."""
from __future__ import annotations

import copy
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from car_assistant import config, store
from car_assistant.fetch import Response
from car_assistant.hillz import extract_next_data

FIXTURES = Path(__file__).parent / "fixtures"
LISTING_FIXTURE = FIXTURES / "motorone_cars_2026-12-17.html"
BASE = "https://motorone.ca"
# 2026-12-17 in Vancouver (08:00 local: BC has been on permanent UTC-7 since 2026-11-01).
DAY0 = datetime(2026, 12, 17, 15, 0, tzinfo=timezone.utc)

_NEXT_DATA = extract_next_data(LISTING_FIXTURE.read_text(encoding="utf-8"))


def day(n: float) -> datetime:
    return DAY0 + timedelta(days=n)


def records() -> list[dict]:
    """A fresh deep copy of the 50 real vehiclesData3 records."""
    return copy.deepcopy(_NEXT_DATA["props"]["pageProps"]["vehiclesData3"])


def slug_for(rec: dict) -> str:
    return f"/cars/used/test-{rec['id']}"


def listing_html(recs: list[dict]) -> str:
    """A minimal listing page carrying these records, consistent counts and slugs."""
    recs = copy.deepcopy(recs)
    if recs:
        recs[0]["fullIds"] = [{"id": r["id"], "slug": slug_for(r)} for r in recs]
        for r in recs[1:]:
            r.pop("fullIds", None)
    nd = {"props": {"pageProps": {"vehiclesData3": recs, "advanceSearchData": {"vehiclesCount": len(recs)}}}}
    return f'<html><script id="__NEXT_DATA__" type="application/json">{json.dumps(nd)}</script></html>'


def detail_html(listing_id: int, sold_date: str | None = None) -> str:
    nd = {"props": {"pageProps": {"data": {"id": listing_id, "sold_date": sold_date}}}}
    return f'<script id="__NEXT_DATA__" type="application/json">{json.dumps(nd)}</script>'


def new_record(template: dict, listing_id: int, vin: str, price: int = 25995) -> dict:
    r = copy.deepcopy(template)
    r["id"] = listing_id
    r["sell_price"] = price
    r["Vehicle"]["vin_number"] = vin
    r["stock_NO"] = f"T{listing_id}"
    r["vehicle_site_detail"]["call_for_price"] = False
    return r


class FakeFetcher:
    """Listing page from self.listing; detail pages valid by default; overrides by path."""

    def __init__(self, recs: list[dict]):
        self.set(recs)
        self.detail_override: dict[str, Response] = {}
        self.detail_default: Response | None = None   # e.g. Response(404, "") for every detail page
        self.calls: list[str] = []

    def set(self, recs: list[dict]) -> None:
        self.recs = recs
        self.listing = listing_html(recs)
        self._ids = {slug_for(r): r["id"] for r in recs}

    def get(self, url: str) -> Response:
        self.calls.append(url)
        path = url.removeprefix(BASE)
        if path == "/robots.txt":
            return Response(404, "")
        if path == "/cars":
            return Response(200, self.listing)
        if path in self.detail_override:
            return self.detail_override[path]
        if self.detail_default is not None:
            return self.detail_default
        listing_id = int(path.rsplit("-", 1)[1])
        return Response(200, detail_html(listing_id))


def cfg() -> dict:
    return config.load(None)


def db():
    return store.connect(":memory:")
