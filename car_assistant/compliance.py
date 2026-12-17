"""Checks that decide whether a car may be posted, plus the price line (proposal 7.3, 7.4).

Empty-value checks live here, not in templates: a missing key is easy to catch, but null,
"" and placeholders (odometer 0, year 0, price $1) must be caught explicitly."""
from __future__ import annotations

import re

from .vehicle import Car


def identifier(car: Car) -> tuple[str, str] | None:
    """('stock', no) or ('vin', vin); a VIN counts only if the website shows it (7.3)."""
    if car.stock_no:
        return "stock", car.stock_no
    if car.vin and car.vin_shown:
        return "vin", car.vin
    return None


def problems(car: Car, cfg: dict) -> list[str]:
    """Reasons to leave the car out of the email. Empty list = OK to post."""
    out = []
    for label, value in (("year", car.year), ("make", car.make), ("model", car.model), ("mileage", car.odometer)):
        if not value:
            out.append(f"required field {label} is empty")
    if car.odometer and not car.odometer_unit:
        out.append("mileage unit (odometer_type) is unknown")
    if identifier(car) is None:
        out.append("no stock # and no VIN shown on the website")
    if not car.call_for_price and car.price is None:
        out.append("priced car without a valid price")
    status = (car.title_status or "").strip().lower()
    if status in ("", "clean"):
        rx = re.compile(cfg["fields"]["title_conflict_regex"], re.I)
        hit = rx.search(car.raw_title) or rx.search(car.description)
        if hit:
            out.append(f"text mentions '{hit.group()}' but title status is {car.title_status or 'empty'}")
    return out


# ---------------------------------------------------------------- price line (7.4)


def total(car: Car, cfg: dict) -> int | None:
    return car.price + cfg["dealer"]["doc_fee"] if car.price is not None else None


def price_line(car: Car, cfg: dict, lang: str) -> str | None:
    """None for price-on-request cars: no price line at all."""
    if car.price is None:
        return None
    fee = cfg["dealer"]["doc_fee"]
    tail = "+ 税和牌照费" if lang == "zh" else "+ tax & licensing"
    if cfg["dealer"]["price_style"] == "plus_fees":
        return f"${car.price:,} + ${fee:,} doc fee {tail}"
    if lang == "zh":   # proposal 7.4: $47,694（含 $699 doc fee）+ 税和牌照费
        return f"${car.price + fee:,}（含 ${fee:,} doc fee）{tail}"
    return f"${car.price + fee:,} (incl. ${fee:,} doc fee) {tail}"


def price_band_zh(t: int | None) -> str | None:
    """Price band for the Chinese title, from the fee-inclusive total."""
    if t is None:
        return None
    if t < 10000:
        return "1万以下"
    n = t // 10000
    return "10万以上" if n >= 10 else f"{n}–{n + 1}万"


# ---------------------------------------------------------------- whole-listing checks


def listing_alerts(all_facts: list[dict], cfg: dict) -> list[str]:
    """Doc fee in descriptions (7.4) and cash/finance price fields (7.4), across all listed cars."""
    alerts = []
    rx = re.compile(cfg["dealer"]["doc_fee_regex"], re.I)
    fee = cfg["dealer"]["doc_fee"]
    found = 0
    for f in all_facts:
        for m in rx.finditer(f.get("description") or ""):
            value = int(next(g for g in m.groups() if g).replace(",", ""))
            found += 1
            if value != fee:
                alerts.append(f"{f.get('year')} {f.get('make')} {f.get('model')}: description says doc fee ${value}, config says ${fee}")
    if all_facts and not found:
        alerts.append("no car's description mentions the doc fee any more; has the description template changed?")
    for f in all_facts:
        if f.get("special_price") not in (0, None) or f.get("cash_price") not in (0, None):
            alerts.append(
                f"{f.get('year')} {f.get('make')} {f.get('model')}: special_price/cash_price is set "
                f"({f.get('special_price')}/{f.get('cash_price')}); cash vs finance price rule (7.4) needs a look"
            )
    return alerts
