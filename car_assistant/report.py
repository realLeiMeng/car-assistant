"""Plain-text daily report. Stand-in for the M3 email: same sections, no posts yet."""
from __future__ import annotations

from .run import BACK, DELISTED, NEW, NOW_PRICED, PRICE_DROP, PRICE_WITHDRAWN, SOLD, RunResult, car_label


def _money(v: int | None) -> str:
    return f"${v:,}" if v is not None else "price on request"


def _line(car: dict, base: str) -> str:
    km = f"{car['odometer']:,} {car['odometer_unit'] or '?'}" if car["odometer"] is not None else "mileage ?"
    url = f" · {base}{car['slug']}" if car["slug"] else ""
    return f"{car_label(car)} · {km} · stock {car['stock_no'] or '?'}{url}"


def subject(result: RunResult) -> str:
    n = {k: sum(e.kind == k for e in result.events) for k in (NEW, BACK, PRICE_DROP, NOW_PRICED, PRICE_WITHDRAWN, DELISTED, SOLD)}
    mm_dd = result.local_date[5:].replace("-", "/")
    parts = [f"新到 {n[NEW]} 台", f"降价 {n[PRICE_DROP]} 台"]
    if n[BACK]:
        parts.append(f"重新上架 {n[BACK]} 台")
    if n[NOW_PRICED]:
        parts.append(f"新标价 {n[NOW_PRICED]} 台")
    if n[PRICE_WITHDRAWN]:
        parts.append(f"撤价 {n[PRICE_WITHDRAWN]} 台")
    gone = n[DELISTED] + n[SOLD]
    parts.append(f"下架 {gone} 台" + (f"（其中已售 {n[SOLD]} 台）" if n[SOLD] else ""))
    return f"【今日车源 {mm_dd}】" + " · ".join(parts)


def render(result: RunResult, domain: str) -> str:
    base = f"https://{domain}"
    out = [subject(result), "", "Prices are the website price, before the doc fee (posts come in M2).", ""]

    def section(title: str, kinds: tuple[str, ...], fmt) -> None:
        items = [e for e in result.events if e.kind in kinds]
        if items:
            out.append(f"{title} ({len(items)})")
            out.extend(f"  - {fmt(e)}" for e in items)
            out.append("")

    section("New", (NEW,), lambda e: f"{_line(e.car, base)} · {_money(e.new_price)}")
    section("Back in stock — please repost", (BACK,), lambda e: f"{_line(e.car, base)} · {_money(e.new_price)}")
    section("Price drops", (PRICE_DROP,), lambda e: f"{_line(e.car, base)} · {_money(e.old_price)} → {_money(e.new_price)}")
    section("Now priced", (NOW_PRICED,), lambda e: f"{_line(e.car, base)} · {_money(e.new_price)}")
    section(
        "Price withdrawn on the website — please remove the price from your post",
        (PRICE_WITHDRAWN,),
        lambda e: f"{_line(e.car, base)} · was {_money(e.old_price)}",
    )
    section(
        "Delisted on the website — please delete posts",
        (SOLD, DELISTED),
        lambda e: f"[{'Sold' if e.kind == SOLD else 'Delisted'}] {_line(e.car, base)}",
    )
    if result.held_back:
        out += ["Some cars are missing from today's listing; the delisted section is held back until Lei checks.", ""]
    if not result.events:
        out += ["No changes today.", ""]
    return "\n".join(out)
