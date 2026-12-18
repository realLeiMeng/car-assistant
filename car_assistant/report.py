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


def _indent(text: str, pad: str = "      ") -> list[str]:
    return [pad + line if line else "" for line in text.split("\n")]


def post_lines(post) -> list[str]:
    """Plain-text posts and replies for one car (also the text part of its own email)."""
    return [line[4:] if line.startswith("    ") else line for line in _post_block(post)]


def _post_block(post) -> list[str]:
    """Posts and replies under an event, indented."""
    out: list[str] = []
    if hasattr(post, "xhs"):
        out += ["    ── 小红书 Xiaohongshu ──", *_indent(post.xhs), "",
                "    ── Marketplace / Kijiji ──", *_indent(post.marketplace), "",
                "    Marketplace / Kijiji fields: " + " · ".join(post.checklist)]
        if post.photos:
            out.append(f"    Photos: {len(post.photos)} in {post.photos[0].parent}")
        out.append("    Replies:")
        for name, r in post.replies.items():
            out += [f"      [{name}]", *_indent(r["zh"], "        "), *_indent(r["en"], "        "),
                    *_indent("（意思：" + r["en_meaning"] + "）", "        ")]
        out.append("")
    elif hasattr(post, "reply"):
        r = post.reply
        out += ["    Reply if a customer asks about it:", *_indent(r["zh"], "        "), *_indent(r["en"], "        "),
                *_indent("（意思：" + r["en_meaning"] + "）", "        "), ""]
    return out


def render(result: RunResult, domain: str, general: dict | None = None, posts: bool = True) -> str:
    """Plain-text report. posts=False: the overview only (posts go in each car's own email)."""
    base = f"https://{domain}"
    has_posts = posts and any(e.post is not None for e in result.events)
    note = ("Event lines show the website price before the doc fee; posts and replies use the fee-inclusive total."
            if has_posts else "Prices are the website price, before the doc fee.")
    out = [subject(result), "", note, ""]

    def section(title: str, kinds: tuple[str, ...], fmt) -> None:
        items = [e for e in result.events if e.kind in kinds]
        if items:
            out.append(f"{title} ({len(items)})")
            for e in items:
                out.append(f"  - {fmt(e)}")
                if e.post is not None and (posts or not hasattr(e.post, "xhs")):
                    out.extend(_post_block(e.post))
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
    if general:
        out.append("General replies")
        for name, r in general.items():
            out += [f"  [{name}]", *_indent(r["zh"], "    "), *_indent(r["en"], "    "),
                    *_indent("（意思：" + r["en_meaning"] + "）", "    ")]
        out.append("")
    return "\n".join(out)
