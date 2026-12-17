"""Parse Hillz dealer pages (listing and detail) from their embedded __NEXT_DATA__ JSON.

Facts come from the listing's vehiclesData3 (proposal 5.2). The per-car feature
catalogue on the listing is a generic list, not this car's features, and is never read.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass

NEXT_DATA_RE = re.compile(r'<script id="__NEXT_DATA__" type="application/json"[^>]*>(.*?)</script>', re.S)
ODOMETER_UNITS = {1: "mi", 2: "km"}


class PageAbnormal(Exception):
    """The page as a whole can't be trusted (proposal 7.2, page-level abnormal)."""


@dataclass
class Listing:
    listing_id: int
    vin: str | None
    stock_no: str | None
    slug: str | None
    year: int | None
    make: str | None
    model: str | None
    trim: str | None
    price: int | None          # None when price on request or no price
    call_for_price: bool
    odometer: int | None
    odometer_unit: str | None  # "km" or "mi"; None if the type is unknown


def extract_next_data(html: str) -> dict:
    m = NEXT_DATA_RE.search(html)
    if not m:
        raise PageAbnormal("no __NEXT_DATA__ on the page")
    try:
        return json.loads(m.group(1))
    except json.JSONDecodeError as e:
        raise PageAbnormal(f"__NEXT_DATA__ is not valid JSON: {e}") from e


def _text(value) -> str | None:
    if value is None:
        return None
    s = str(value).strip()
    return s or None


def _int(value) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return int(value)
    return None


def parse_listing(html: str) -> list[Listing]:
    """Return every listed car, or raise PageAbnormal if the page can't be trusted."""
    nd = extract_next_data(html)
    try:
        pp = nd["props"]["pageProps"]
        records = pp["vehiclesData3"]
        count = pp["advanceSearchData"]["vehiclesCount"]
    except (KeyError, TypeError) as e:
        raise PageAbnormal(f"listing page is missing a required key: {e}") from e
    if not isinstance(records, list) or not isinstance(count, int) or isinstance(count, bool):
        raise PageAbnormal("listing page has unexpected types for vehiclesData3 / vehiclesCount")
    if count == 0 or not records:
        raise PageAbnormal("listing shows 0 cars")
    if len(records) != count:
        raise PageAbnormal(
            f"vehiclesData3 has {len(records)} cars but vehiclesCount is {count} (cap or pagination?)"
        )

    slugs: dict[int, str] = {}
    for r in records:
        ids = r.get("fullIds") if isinstance(r, dict) else None
        if ids:
            for f in ids:
                if isinstance(f, dict) and isinstance(f.get("id"), int) and f.get("slug"):
                    slugs[f["id"]] = f["slug"]
            break

    listings: list[Listing] = []
    seen_ids: set[int] = set()
    for r in records:
        if not isinstance(r, dict) or not isinstance(r.get("id"), int):
            raise PageAbnormal("a vehicle record has no integer id")
        if r["id"] in seen_ids:
            raise PageAbnormal(f"listing id {r['id']} appears twice")
        seen_ids.add(r["id"])
        v = r.get("Vehicle") or {}
        site = r.get("vehicle_site_detail") or {}
        cfp = bool(site.get("call_for_price"))
        price = _int(r.get("sell_price"))
        if cfp or price is None or price <= 0:
            price = None
        vin = _text(v.get("vin_number"))
        listings.append(
            Listing(
                listing_id=r["id"],
                vin=vin.upper() if vin else None,
                stock_no=_text(r.get("stock_NO")),
                slug=slugs.get(r["id"]),
                year=_int(v.get("model_year")),
                make=_text(v.get("make")),
                model=_text(v.get("model")),
                trim=_text(v.get("trim")),
                price=price,
                call_for_price=cfp,
                odometer=_int(r.get("odometer")),
                odometer_unit=ODOMETER_UNITS.get(r.get("odometer_type")),
            )
        )
    return listings


def parse_detail(html: str) -> dict | None:
    """Return a detail page's vehicle record, or None if the page has none (404, error page, redesign)."""
    try:
        nd = extract_next_data(html)
    except PageAbnormal:
        return None
    data = ((nd.get("props") or {}).get("pageProps") or {}).get("data")
    return data if isinstance(data, dict) else None


def sold_evidence(detail: dict | None, listing_id: int) -> bool:
    """Positive evidence of a sale: the car's own record carries a sold date.

    A 404 or error page is never evidence (proposal 7.1). Whether Hillz keeps sold
    cars' records reachable at all is still open (proposal 5.4).
    """
    return bool(detail) and detail.get("id") == listing_id and bool(detail.get("sold_date"))
