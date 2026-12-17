"""The daily email (proposal 7.7): HTML for phones, posts in copy-friendly blocks, photos as
attachments under the size cap, sent over Gmail SMTP with an app password."""
from __future__ import annotations

import io
import os
import smtplib
import stat
from dataclasses import dataclass, field
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from . import report
from .run import BACK, DELISTED, NEW, NOW_PRICED, PRICE_DROP, PRICE_WITHDRAWN, SOLD, RunResult, car_label

POSTED = (NEW, BACK, PRICE_DROP, NOW_PRICED)

SECTIONS = [
    (NEW, "新到车辆", "请发新帖。"),
    (BACK, "重新上架", "之前下架的车又回来了，请重新发帖。"),
    (PRICE_DROP, "降价", "请把帖子里的价格改成新价格（帖子只写新价格）。"),
    (NOW_PRICED, "新标价", "这些车之前没有标价，现在有了，请在帖子里加上价格。"),
    (PRICE_WITHDRAWN, "撤价", "车行网站不再显示这些车的价格，请把帖子里的价格删掉。"),
]


# ---------------------------------------------------------------- photos and the size cap


def photo_bytes(path: Path, long_edge: int) -> tuple[bytes, bool]:
    """(JPEG bytes, resized?). Resizing needs Pillow; without it the original is sent."""
    try:
        from PIL import Image, ImageOps  # type: ignore
    except ImportError:
        return path.read_bytes(), False
    with Image.open(path) as im:
        im = ImageOps.exif_transpose(im)
        im.thumbnail((long_edge, long_edge))
        buf = io.BytesIO()
        im.convert("RGB").save(buf, "JPEG", quality=85, optimize=True)
        return buf.getvalue(), True


@dataclass
class Plan:
    files: list[tuple[str, bytes]] = field(default_factory=list)
    names: dict = field(default_factory=dict)       # group id -> attached file names
    notes: dict = field(default_factory=dict)       # group id -> note shown in the email
    owed: set = field(default_factory=set)          # vehicle keys whose photos were cut
    sent: set = field(default_factory=set)          # owed keys fully sent
    resized: bool = True
    total: int = 0


def _stem(car) -> str:
    return car.get("stock_no") or str(car.get("listing_id"))


def plan_attachments(result: RunResult, cfg: dict) -> Plan:
    """Event cars first (9 photos), then yesterday's owed photos, then picks (3). Total stays
    under max_attach_mb; an event car that doesn't fit gets only its cover and is owed the rest."""
    plan = Plan()
    cap = int(cfg["posts"]["max_attach_mb"] * 1024 * 1024)
    edge = cfg["posts"]["photo_long_edge"]

    def add(group, stem, paths, first_n, key=None, owe=False, owed_group=False) -> None:
        blobs = []
        for i, p in enumerate(paths, first_n):
            data, resized = photo_bytes(p, edge)
            plan.resized &= resized
            blobs.append((f"{stem}_{i}.jpg", data))
        size = sum(len(b) for _, b in blobs)
        if plan.total + size <= cap:
            chosen = blobs
            if owed_group:
                plan.sent.add(key)
        else:
            chosen = blobs[:1] if not owed_group and blobs and plan.total + len(blobs[0][1]) <= cap else []
            if owe or owed_group:
                plan.owed.add(key)
                plan.notes[group] = "附件放不下，其余照片明天补发。" if chosen else "附件放不下，照片明天补发。"
            else:
                plan.notes[group] = "附件放不下，这台只附封面照片。" if chosen else "附件放不下，这台没有附照片。"
        plan.files += chosen
        plan.total += sum(len(b) for _, b in chosen)
        plan.names[group] = [n for n, _ in chosen]

    for i, e in enumerate(result.events):
        if e.kind in POSTED and getattr(e.post, "photos", None):
            add(("event", i), _stem(e.car), e.post.photos, 1, key=e.car["key"], owe=True)
    for key, label, stem, paths in result.owed:
        if paths:
            add(("owed", key), stem, paths, 2, key=key, owed_group=True)
    for key, post in result.picks:
        if post.photos:
            add(("pick", key), post.stem, post.photos, 1)
    return plan


# ---------------------------------------------------------------- rendering


def _headline(e, cfg) -> str:
    car = e.car
    fee = cfg["dealer"]["doc_fee"]
    km = f"{car['odometer']:,} {'英里' if car['odometer_unit'] == 'mi' else '公里'}" if car["odometer"] else ""
    label = getattr(e.post, "label", "") or car_label(car)   # normalized make when a post exists
    parts = [label, km, f"库存编号 {car['stock_no']}" if car["stock_no"] else ""]
    if e.kind == PRICE_DROP:
        parts.append(f"${e.old_price + fee:,} → ${e.new_price + fee:,}（含 doc fee）")
    elif e.kind == PRICE_WITHDRAWN:
        parts.append(f"原价 ${e.old_price + fee:,}（含 doc fee）")
    return " · ".join(p for p in parts if p)


def render_html(result: RunResult, cfg: dict, general: dict, plan: Plan) -> str:
    env = Environment(
        loader=FileSystemLoader(cfg["paths"]["templates_dir"]),
        autoescape=select_autoescape(["html", "j2"]),
        undefined=StrictUndefined,
    )
    base = f"https://{cfg['dealer']['domain']}"
    sections = []
    for kind, title, note in SECTIONS:
        items = []
        for i, e in enumerate(result.events):
            if e.kind == kind:
                items.append({
                    "headline": _headline(e, cfg),
                    "url": base + e.car["slug"] if e.car["slug"] else "",
                    "post": e.post if hasattr(e.post, "xhs") else None,
                    "photos": plan.names.get(("event", i), []),
                    "photo_note": plan.notes.get(("event", i), ""),
                })
        if items:
            sections.append({"title": title, "note": note, "cars": items})
    picks = [{"headline": post.label, "post": post, "photos": plan.names.get(("pick", key), []),
              "photo_note": plan.notes.get(("pick", key), "")} for key, post in result.picks]
    owed = [{"label": label, "photos": plan.names.get(("owed", key), []),
             "photo_note": plan.notes.get(("owed", key), "")} for key, label, _, paths in result.owed if paths]
    gone = [{
        "sold": e.kind == SOLD,
        "headline": _headline(e, cfg),
        "reply": e.post.reply if hasattr(e.post, "reply") else None,
    } for e in result.events if e.kind in (DELISTED, SOLD)]
    return env.get_template("email.html.j2").render(
        subject=report.subject(result), sections=sections, picks=picks, owed=owed, gone=gone,
        held_back=result.held_back, general=general, no_changes=not result.events,
    )


def build_message(result: RunResult, cfg: dict, general: dict) -> tuple[EmailMessage, Plan]:
    plan = plan_attachments(result, cfg)
    msg = EmailMessage()
    msg["Subject"] = report.subject(result)
    msg["From"] = cfg["email"]["from"]
    msg["To"] = ", ".join(cfg["email"]["to"])
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid()
    msg.set_content(report.render(result, cfg["dealer"]["domain"], general))
    msg.add_alternative(render_html(result, cfg, general, plan), subtype="html")
    for name, data in plan.files:
        msg.add_attachment(data, maintype="image", subtype="jpeg", filename=name)
    return msg, plan


# ---------------------------------------------------------------- sending


def load_env(path: str | Path) -> tuple[dict, list[str]]:
    """KEY=VALUE lines from .env, plus a warning if others can read it (proposal: mode 600)."""
    p = Path(path)
    if not p.exists():
        return {}, []
    warnings = []
    if p.stat().st_mode & (stat.S_IRWXG | stat.S_IRWXO):
        warnings.append(f"{p} is readable by other users; run: chmod 600 {p}")
    values = {}
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            values[k.strip()] = v.strip().strip('"').strip("'")
    return values, warnings


def send(msg: EmailMessage, cfg: dict, password: str, smtp_factory=smtplib.SMTP_SSL) -> None:
    e = cfg["email"]
    with smtp_factory(e["smtp_host"], e["smtp_port"], timeout=60) as smtp:
        smtp.login(e["from"], password)
        smtp.send_message(msg)


def make_deliver(cfg: dict, general: dict, smtp_factory=smtplib.SMTP_SSL):
    """deliver(result) for run(): raises on any problem, so nothing is committed."""
    env, warnings = load_env(cfg["paths"]["env"])
    password = os.environ.get("GMAIL_APP_PASSWORD") or env.get("GMAIL_APP_PASSWORD")
    password = password.replace(" ", "") if password else password   # Google shows it in groups of 4

    def deliver(result: RunResult) -> None:
        result.alerts.extend(warnings)
        if not cfg["email"]["to"] or not cfg["email"]["from"]:
            raise RuntimeError("email.to / email.from not set in config.yaml")
        if not password:
            raise RuntimeError(f"GMAIL_APP_PASSWORD not found in {cfg['paths']['env']} or the environment")
        msg, plan = build_message(result, cfg, general)
        if not plan.resized:
            result.alerts.append("photos sent at full size: install Pillow (python3-pil) to resize them")
        send(msg, cfg, password, smtp_factory)
        result.photos_owed, result.photos_sent = plan.owed, plan.sent

    return deliver

