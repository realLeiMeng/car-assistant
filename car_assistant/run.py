"""One daily run: fetch the listing, check it, record observations, find events,
deliver the report, then commit what the user was told (proposal 6, 7.1, 7.2)."""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable
from zoneinfo import ZoneInfo

from . import hillz, store
from .fetch import Fetcher, FetchError, robots_allows

# Event kinds, in report order.
NEW, BACK, PRICE_DROP, DELISTED, SOLD = "new", "back", "price_drop", "delisted", "sold"
NOW_PRICED, PRICE_WITHDRAWN = "now_priced", "price_withdrawn"


@dataclass
class Event:
    kind: str
    car: dict                     # snapshot of the vehicles row
    old_price: int | None = None
    new_price: int | None = None
    post: object = None           # posts.Post / posts.GoneReply, attached by the M2 builder


@dataclass
class RunResult:
    status: str                   # bootstrap | normal | accepted | suspicious | abnormal
    local_date: str
    car_count: int | None = None
    events: list[Event] = field(default_factory=list)
    alerts: list[str] = field(default_factory=list)
    held_back: bool = False       # delisted section withheld (sudden drop awaiting acceptance)
    delivered: bool = False
    send_failed: bool = False     # a send was attempted and raised (M4: alert + heartbeat /fail)
    picks: list = field(default_factory=list)        # daily picks: (vehicle key, posts.Post)
    sent_keys: set = field(default_factory=set)      # vehicle keys whose own email went out (set by deliver)


class NoBaseline(Exception):
    pass


class BaselineExists(Exception):
    pass


def _iso(dt: datetime) -> str:
    return dt.isoformat(timespec="seconds")


def _hours_between(earlier_iso: str, later: datetime) -> float:
    return (later - datetime.fromisoformat(earlier_iso)).total_seconds() / 3600


def car_label(car) -> str:
    """'2008 Toyota Alphard 2.4L' even when the model field repeats year and make."""
    year, make, model = car["year"], car["make"] or "", car["model"] or ""
    m = model
    for prefix in (str(year), make):
        if prefix and m.lower().startswith(prefix.lower() + " "):
            m = m[len(prefix) + 1:]
    m = m.split("|")[0].strip()
    return " ".join(str(p) for p in (year, make, m) if p)


# ---------------------------------------------------------------- identity


def _match(conn: sqlite3.Connection, lst: hillz.Listing, alerts: list[str]) -> sqlite3.Row | None:
    """Match on VIN or listing id, whichever matches (proposal 7.1)."""
    by_vin = conn.execute("SELECT * FROM vehicles WHERE vin = ?", (lst.vin,)).fetchone() if lst.vin else None
    by_id = conn.execute(
        "SELECT * FROM vehicles WHERE listing_id = ? ORDER BY key DESC LIMIT 1", (lst.listing_id,)
    ).fetchone()
    if by_vin and by_id and by_vin["key"] != by_id["key"]:
        alerts.append(
            f"VIN {lst.vin} and listing id {lst.listing_id} point to different cars "
            f"(keys {by_vin['key']} and {by_id['key']}); matched on VIN, please check"
        )
        return by_vin
    if by_vin:
        return by_vin
    if by_id:
        if by_id["vin"] and lst.vin and by_id["vin"] != lst.vin:
            alerts.append(
                f"listing {lst.listing_id}: VIN changed {by_id['vin']} -> {lst.vin}; treated as the same car"
            )
        return by_id
    return None


# ---------------------------------------------------------------- observations


def _observe_seen(conn, listings, now_iso, alerts) -> set[int]:
    seen: set[int] = set()
    for order, lst in enumerate(listings):
        row = _match(conn, lst, alerts)
        values = dict(
            vin=lst.vin, listing_id=lst.listing_id, stock_no=lst.stock_no, slug=lst.slug, year=lst.year,
            make=lst.make, model=lst.model, trim=lst.trim, price=lst.price, call_for_price=int(lst.call_for_price),
            odometer=lst.odometer, odometer_unit=lst.odometer_unit, list_order=order, last_seen=now_iso,
            facts_json=json.dumps(lst.facts, ensure_ascii=False) if lst.facts else None,
        )
        if row is None:
            cols = ", ".join(values) + ", first_seen, state"
            marks = ", ".join("?" for _ in values) + ", ?, 'active'"
            cur = conn.execute(f"INSERT INTO vehicles ({cols}) VALUES ({marks})", (*values.values(), now_iso))
            key = cur.lastrowid
            changed = True
        else:
            key = row["key"]
            if key in seen:
                alerts.append(f"listing {lst.listing_id} shares VIN {lst.vin} with another listing today; skipped")
                continue
            if row["state"] == SOLD:
                alerts.append(
                    f"{car_label(row)} was marked sold but is back on the listing; "
                    "the listing wins (back in stock), please check"
                )
            changed = row["price"] != lst.price or row["call_for_price"] != int(lst.call_for_price)
            sets = ", ".join(f"{k} = ?" for k in values)
            conn.execute(
                f"UPDATE vehicles SET {sets}, state = 'active', missing_since = NULL WHERE key = ?",
                (*values.values(), key),
            )
        if changed:
            conn.execute(
                "INSERT INTO price_history (vehicle_key, observed_at, price, call_for_price) VALUES (?, ?, ?, ?)",
                (key, now_iso, lst.price, int(lst.call_for_price)),
            )
        seen.add(key)
    return seen


def _observe_absent(conn, seen: set[int], now: datetime, min_hours: float) -> list[int]:
    """Absent once -> missing; absent again at least min_hours later -> delisted."""
    newly_delisted = []
    for row in conn.execute("SELECT key, state, missing_since FROM vehicles WHERE state IN ('active','missing')").fetchall():
        if row["key"] in seen:
            continue
        if row["state"] == "active":
            conn.execute("UPDATE vehicles SET state = 'missing', missing_since = ? WHERE key = ?", (_iso(now), row["key"]))
        elif _hours_between(row["missing_since"], now) >= min_hours:
            conn.execute("UPDATE vehicles SET state = 'delisted' WHERE key = ?", (row["key"],))
            newly_delisted.append(row["key"])
    return newly_delisted


# ---------------------------------------------------------------- sold verification


def _detail_ok(fetcher: Fetcher, url: str, listing_id: int) -> bool:
    try:
        resp = fetcher.get(url)
    except FetchError:
        return False
    detail = hillz.parse_detail(resp.text) if resp.status == 200 else None
    return bool(detail) and detail.get("id") == listing_id


def _verify_sold(conn, fetcher, base, candidates, seen, cfg, evidence_dir, local_date, alerts) -> None:
    """Upgrade delisted cars to sold only on positive evidence, after a control check."""
    n = cfg["diff"]["control_check_cars"]
    controls = conn.execute(
        f"SELECT listing_id, slug FROM vehicles WHERE key IN ({','.join('?' * len(seen))}) "
        "AND slug IS NOT NULL ORDER BY list_order LIMIT ?",
        (*seen, n),
    ).fetchall() if seen else []
    failed = [c["listing_id"] for c in controls if not _detail_ok(fetcher, base + c["slug"], c["listing_id"])]
    if not controls or failed:
        alerts.append(
            f"sold check skipped: control detail pages failed ({failed or 'none available'}); "
            f"{len(candidates)} car(s) labelled Delisted, not Sold"
        )
        return
    for key in candidates:
        car = store.get(conn, key)
        if not car["slug"]:
            continue
        try:
            resp = fetcher.get(base + car["slug"])
        except FetchError as e:
            alerts.append(f"{car_label(car)}: detail fetch failed ({e}); labelled Delisted")
            continue
        if evidence_dir:
            Path(evidence_dir).mkdir(parents=True, exist_ok=True)
            (Path(evidence_dir) / f"{car['listing_id']}-{local_date}.html").write_text(resp.text, encoding="utf-8")
        detail = hillz.parse_detail(resp.text) if resp.status == 200 else None
        if hillz.sold_evidence(detail, car["listing_id"]):
            conn.execute("UPDATE vehicles SET state = 'sold' WHERE key = ?", (key,))
        alerts.append(
            f"{car_label(car)} left the listing; its detail page returned {resp.status}"
            f"{' with a sold date' if detail and detail.get('sold_date') else ''}"
            f"{'; page saved for inspection (proposal 5.4)' if evidence_dir else ''}"
        )


# ---------------------------------------------------------------- events and reporting


def pending_events(conn: sqlite3.Connection, min_drop: int) -> list[Event]:
    """Everything the user hasn't been told yet. Derived from stored state, so anything
    not delivered today is still pending tomorrow."""
    events: list[Event] = []
    rows = conn.execute("SELECT * FROM vehicles ORDER BY list_order, key").fetchall()
    for car in rows:
        c = dict(car)
        if car["state"] == "active":
            if not car["reported_known"]:
                events.append(Event(NEW, c, new_price=car["price"]))
            elif car["reported_state"] in (DELISTED, SOLD):
                events.append(Event(BACK, c, new_price=car["price"]))
            elif car["reported_state"] == "active":
                told, now = car["reported_price"], car["price"]
                if told is not None and now is not None and told - now >= min_drop:
                    events.append(Event(PRICE_DROP, c, old_price=told, new_price=now))
                elif told is None and now is not None:
                    # call-for-price turned off, or a price appeared (proposal 7.1 "now priced")
                    events.append(Event(NOW_PRICED, c, new_price=now))
                elif told is not None and now is None:
                    # her post shows a price the website no longer shows (proposal 7.1 "price withdrawn")
                    events.append(Event(PRICE_WITHDRAWN, c, old_price=told))
        elif car["state"] in (DELISTED, SOLD) and car["reported_known"] and car["reported_state"] == "active":
            # Only cars she was told about (proposal 7.2).
            events.append(Event(car["state"], c))
    order = {NEW: 0, BACK: 1, PRICE_DROP: 2, NOW_PRICED: 3, PRICE_WITHDRAWN: 4, SOLD: 5, DELISTED: 5}
    return sorted(events, key=lambda e: order[e.kind])


def _commit_reported(conn, events: list[Event], now_iso: str, local_date: str, result: RunResult | None = None,
                     complete: bool = True) -> None:
    """Record what the user was told. complete=False: only cars whose own email went out
    before a failure; no "sent for date" record, so the rest is sent again."""
    if not complete:
        sent = result.sent_keys if result else set()
        events = [e for e in events if e.car["key"] in sent]
    for e in events:
        key = e.car["key"]
        if e.kind in (NEW, BACK):
            conn.execute(
                "UPDATE vehicles SET reported_known = 1, reported_state = 'active', reported_price = ? WHERE key = ?",
                (e.car["price"], key),
            )
        elif e.kind in (PRICE_DROP, NOW_PRICED, PRICE_WITHDRAWN):
            conn.execute("UPDATE vehicles SET reported_price = ? WHERE key = ?", (e.car["price"], key))
        else:
            conn.execute("UPDATE vehicles SET reported_state = ? WHERE key = ?", (e.kind, key))
        leadin = getattr(e.post, "leadin_id", None)
        if leadin:
            conn.execute("UPDATE vehicles SET last_leadin = ? WHERE key = ?", (leadin, key))
    if result is not None:
        for key, _ in result.picks:   # rotation advances only with a successful send
            if complete or key in result.sent_keys:
                conn.execute("UPDATE vehicles SET last_picked = ? WHERE key = ?", (local_date, key))
    if not complete:
        return
    conn.execute(
        "INSERT INTO sends (sent_at, local_date, event_count) VALUES (?, ?, ?)", (now_iso, local_date, len(events))
    )


# ---------------------------------------------------------------- the run


def run(
    conn: sqlite3.Connection,
    fetcher: Fetcher,
    cfg: dict,
    now: datetime,
    *,
    bootstrap: bool = False,
    accept_snapshot: bool = False,
    deliver: Callable[[RunResult], None] | None = None,
    verify: bool = True,
    evidence_dir: str | None = None,
    build: Callable[[sqlite3.Connection, RunResult], None] | None = None,
    force_send: bool = False,
) -> RunResult:
    now_iso = _iso(now)
    local_date = now.astimezone(ZoneInfo(cfg["schedule_tz"])).date().isoformat()
    result = RunResult(status="abnormal", local_date=local_date)
    alerts = result.alerts
    base = f"https://{cfg['dealer']['domain']}"

    if not bootstrap and store.vehicle_count(conn) == 0:
        raise NoBaseline("no baseline yet: run with --bootstrap first")
    if bootstrap and store.vehicle_count(conn) > 0:
        raise BaselineExists("a baseline already exists; --bootstrap is only for the first run")

    # 1. Fetch and parse; any page-level problem voids the run (writes nothing but the run log).
    def abnormal(reason: str) -> RunResult:
        alerts.append(f"abnormal run, nothing written, no email: {reason}")
        with conn:
            store.log_run(conn, now_iso, "abnormal", None, reason)
        return result

    allowed, note = robots_allows(fetcher, base, cfg["fetch"]["user_agent"], ["/cars", "/cars/used/"])
    if not allowed:
        return abnormal(note)
    try:
        resp = fetcher.get(f"{base}/cars")
    except FetchError as e:
        return abnormal(f"listing fetch failed: {e}")
    if resp.status != 200:
        return abnormal(f"listing returned HTTP {resp.status}")
    try:
        listings = hillz.parse_listing(resp.text)
    except hillz.PageAbnormal as e:
        return abnormal(str(e))

    lo, hi = cfg["fields"]["min_valid_price"], cfg["fields"]["max_valid_price"]
    for lst in listings:
        if lst.price is not None and not lo <= lst.price <= hi:
            alerts.append(f"listing {lst.listing_id}: price {lst.price} looks like a placeholder; treated as no price")
            lst.price = None
    result.car_count = count = len(listings)

    # 2. Bootstrap: baseline only; every car counts as already known.
    if bootstrap:
        with conn:
            _observe_seen(conn, listings, now_iso, alerts)
            conn.execute(
                "UPDATE vehicles SET reported_known = 1, reported_state = 'active', reported_price = price"
            )
            store.log_run(conn, now_iso, "bootstrap", count)
        result.status = "bootstrap"
        return result

    # 3. Sudden drop: suspicious unless Lei accepts it (proposal 7.2).
    last = store.last_baseline_count(conn)
    d = cfg["diff"]
    suspicious = count < d["abnormal_min_count"] or (last is not None and count < last * (1 - d["abnormal_drop_ratio"]))
    if suspicious and not accept_snapshot:
        result.status = "suspicious"
        result.held_back = True
        alerts.append(
            f"sudden drop: {count} cars today vs {last} last time; delisted section held back. "
            "Run with --accept-snapshot once satisfied."
        )
    else:
        result.status = "accepted" if suspicious else "normal"

    # 4. Observations, written whether or not the email goes out.
    with conn:
        seen = _observe_seen(conn, listings, now_iso, alerts)
        newly_delisted = [] if result.held_back else _observe_absent(conn, seen, now, d["min_hours_between_runs"])
        store.log_run(conn, now_iso, result.status, count)
    if newly_delisted and verify:
        with conn:
            _verify_sold(conn, fetcher, base, newly_delisted, seen, cfg, evidence_dir, local_date, alerts)

    # 5. Events, delivery, and the reported state only after a successful delivery.
    events = pending_events(conn, d["min_price_drop"])
    if result.held_back:
        events = [e for e in events if e.kind not in (DELISTED, SOLD)]
    result.events = events
    if deliver is None:
        return result
    if not events and not cfg.get("email", {}).get("send_when_no_change", True):
        return result
    if store.sent_on(conn, local_date) and not force_send:
        # Same-day rerun (proposal 7.2): observations are written, nothing is sent, events stay pending.
        alerts.append(f"an email was already sent for {local_date}; not sending again (use --force-send)")
        return result
    if build is not None:   # posts, replies, picks; cars failing compliance are left out and stay pending
        build(conn, result)
    try:
        deliver(result)
    except Exception as e:  # noqa: BLE001 - any delivery failure leaves events pending
        alerts.append(f"delivery failed, unsent changes stay pending for the next run: {e}")
        result.send_failed = True
        if result.sent_keys:   # per-car emails that did go out are not sent twice
            with conn:
                _commit_reported(conn, result.events, now_iso, local_date, result, complete=False)
        return result
    with conn:
        _commit_reported(conn, result.events, now_iso, local_date, result)
    result.delivered = True
    return result
