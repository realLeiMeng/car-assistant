"""The daily emails (proposal 7.7, changed by Lei on 2026-12-17: one email per car).

Each car that needs posting (new, back in stock, price drop, now priced, daily pick) gets its
own email: posts in copy-friendly blocks, replies, and that car's photos as attachments. One
overview email (the subject with today's counts, the posting schedule, price withdrawn,
delisted cars and their replies, general replies) goes last, so it sits on top of the inbox.
Sent over Gmail SMTP with an app password."""
from __future__ import annotations

import io
import os
import smtplib
import stat
import time
from dataclasses import dataclass, field
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape
from markupsafe import Markup, escape

from . import report
from .run import BACK, DELISTED, NEW, NOW_PRICED, PRICE_DROP, PRICE_WITHDRAWN, SOLD, RunResult, car_label

POSTED = (NEW, BACK, PRICE_DROP, NOW_PRICED)
PICK = "pick"

# kind -> (short tag for the subject, section title, what to do)
KINDS = {
    NEW: ("新到", "新到车辆", "请发新帖。"),
    BACK: ("重新上架", "重新上架", "之前下架的车又回来了，请重新发帖。"),
    PRICE_DROP: ("降价", "降价", "请把帖子里的价格改成新价格（帖子只写新价格）。"),
    NOW_PRICED: ("新标价", "新标价", "这台车之前没有标价，现在有了，请在帖子里加上价格。"),
    PICK: ("今日推荐", "今日推荐", "在库时间比较长的车，轮流推荐。有空的话可以再发一次。"),
    PRICE_WITHDRAWN: ("撤价", "撤价", "车行网站不再显示这些车的价格，请把帖子里的价格删掉。"),
}


# ---------------------------------------------------------------- photos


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
class Attachments:
    files: list[tuple[str, bytes]] = field(default_factory=list)
    note: str = ""
    resized: bool = True

    @property
    def names(self) -> list[str]:
        return [n for n, _ in self.files]

    @property
    def total(self) -> int:
        return sum(len(b) for _, b in self.files)


def attach_photos(paths: list[Path], stem: str, cfg: dict) -> Attachments:
    """<stem>_<n>.jpg in order, while they fit under max_attach_mb (one car per email, so
    9 resized photos, about 3 MB, always fit; the cap only matters without Pillow)."""
    out = Attachments()
    cap = int(cfg["posts"]["max_attach_mb"] * 1024 * 1024)
    for i, p in enumerate(paths, 1):
        data, resized = photo_bytes(p, cfg["posts"]["photo_long_edge"])
        out.resized &= resized
        if out.total + len(data) > cap:
            out.note = f"附件放不下，只附了前 {i - 1} 张。其余照片请从车行网页保存。"
            break
        out.files.append((f"{stem}_{i}.jpg", data))
    return out


# ---------------------------------------------------------------- one email per car


@dataclass
class CarMail:
    key: int
    kind: str                      # NEW / BACK / PRICE_DROP / NOW_PRICED / PICK
    headline: str
    url: str
    post: object                   # posts.Post
    price_change: str = ""


def as_lines(text: str) -> Markup:
    """Each line as its own <div>; blank lines as <div><br></div>. Mail apps may ignore
    newlines inside a pre-wrap block, so line breaks never depend on them (Lei, 2026-12-17)."""
    return Markup("".join(f"<div>{escape(line)}</div>" if line.strip() else "<div><br></div>"
                          for line in str(text).split("\n")))


def _env(cfg: dict) -> Environment:
    env = Environment(
        loader=FileSystemLoader(cfg["paths"]["templates_dir"]),
        autoescape=select_autoescape(["html", "j2"]),
        undefined=StrictUndefined,
    )
    env.filters["lines"] = as_lines
    return env


def _mm_dd(result: RunResult) -> str:
    return result.local_date[5:].replace("-", "/")


def _headline(e, cfg) -> str:
    car = e.car
    fee = cfg["dealer"]["doc_fee"]
    km = f"{car['odometer']:,} {'英里' if car['odometer_unit'] == 'mi' else '公里'}" if car["odometer"] else ""
    label = getattr(e.post, "label", "") or car_label(car)   # normalized make when a post exists
    parts = [label, km, f"库存编号 {car['stock_no']}" if car["stock_no"] else ""]
    if e.kind == PRICE_WITHDRAWN:
        parts.append(f"原价 ${e.old_price + fee:,}（含 doc fee）")
    return " · ".join(p for p in parts if p)


def car_mails(result: RunResult, cfg: dict) -> list[CarMail]:
    """In report order: new, back, drops, now priced, then picks."""
    base = f"https://{cfg['dealer']['domain']}"
    fee = cfg["dealer"]["doc_fee"]
    out = []
    for kind in POSTED:
        for e in result.events:
            if e.kind == kind and hasattr(e.post, "xhs"):
                change = (f"${e.old_price + fee:,} → ${e.new_price + fee:,}（含 doc fee）"
                          if kind == PRICE_DROP else "")
                out.append(CarMail(e.car["key"], kind, _headline(e, cfg),
                                   base + e.car["slug"] if e.car["slug"] else "", e.post, change))
    for key, post in result.picks:
        out.append(CarMail(key, PICK, post.label, post.url, post))
    return out


def _new_message(cfg: dict, subject: str) -> EmailMessage:
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = cfg["email"]["from"]
    msg["To"] = ", ".join(cfg["email"]["to"])
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid()
    return msg


def car_subject(cm: CarMail, result: RunResult) -> str:
    stock = f" · {cm.post.stem}" if cm.post.stem else ""
    return f"【{KINDS[cm.kind][0]} {_mm_dd(result)}】{cm.post.label}{stock}"


def build_car_message(cm: CarMail, result: RunResult, cfg: dict) -> tuple[EmailMessage, Attachments]:
    att = attach_photos(cm.post.photos, cm.post.stem, cfg)
    tag, title, note = KINDS[cm.kind]
    msg = _new_message(cfg, car_subject(cm, result))
    msg.set_content("\n".join([cm.headline, cm.price_change, cm.url, "", *report.post_lines(cm.post)]))
    msg.add_alternative(_env(cfg).get_template("email_car.html.j2").render(
        subject=msg["Subject"], title=title, note=note, headline=cm.headline, url=cm.url,
        price_change=cm.price_change, post=cm.post, photos=att.names, photo_note=att.note,
    ), subtype="html")
    for name, data in att.files:
        msg.add_attachment(data, maintype="image", subtype="jpeg", filename=name)
    return msg, att


# ---------------------------------------------------------------- the overview email


def render_overview(result: RunResult, cfg: dict, general: dict) -> str:
    cars = car_mails(result, cfg)
    sections = []
    for kind in (*POSTED, PICK):
        items = [c for c in cars if c.kind == kind]
        if items:
            tag, title, note = KINDS[kind]
            sections.append({"title": title, "note": note,
                             "cars": [{"headline": c.headline, "price_change": c.price_change} for c in items]})
    withdrawn = [_headline(e, cfg) for e in result.events if e.kind == PRICE_WITHDRAWN]
    gone = [{
        "sold": e.kind == SOLD,
        "headline": _headline(e, cfg),
        "reply": e.post.reply if hasattr(e.post, "reply") else None,
    } for e in result.events if e.kind in (DELISTED, SOLD)]
    return _env(cfg).get_template("email.html.j2").render(
        subject=report.subject(result), sections=sections, withdrawn=withdrawn, withdrawn_note=KINDS[PRICE_WITHDRAWN][2],
        gone=gone, held_back=result.held_back, general=general, no_changes=not result.events,
        car_count=len(cars),
    )


def build_overview(result: RunResult, cfg: dict, general: dict) -> EmailMessage:
    msg = _new_message(cfg, report.subject(result))
    msg.set_content(report.render(result, cfg["dealer"]["domain"], general, posts=False))
    msg.add_alternative(render_overview(result, cfg, general), subtype="html")
    return msg


def build_all(result: RunResult, cfg: dict, general: dict) -> list[tuple[int | None, EmailMessage, Attachments | None]]:
    """(vehicle key or None, message, attachments) in sending order: cars last-to-first, then the
    overview, so the inbox (newest on top) reads overview, then cars in report order."""
    out = []
    for cm in reversed(car_mails(result, cfg)):
        msg, att = build_car_message(cm, result, cfg)
        out.append((cm.key, msg, att))
    out.append((None, build_overview(result, cfg, general), None))
    return out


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


def smtp_password(cfg: dict) -> tuple[str | None, list[str]]:
    """The Gmail app password from the environment or .env, plus any .env permission warning."""
    env, warnings = load_env(cfg["paths"]["env"])
    password = os.environ.get("GMAIL_APP_PASSWORD") or env.get("GMAIL_APP_PASSWORD")
    return (password.replace(" ", "") if password else None), warnings   # Google shows it in groups of 4


def make_deliver(cfg: dict, general: dict, smtp_factory=smtplib.SMTP_SSL, pause: float = 1.0, sleep=time.sleep):
    """deliver(result) for run(). Records each car whose email went out in result.sent_keys;
    raises on any failure, so the overview and the "sent for date" record wait for a retry."""
    password, warnings = smtp_password(cfg)

    def deliver(result: RunResult) -> None:
        result.alerts.extend(warnings)
        if not cfg["email"]["to"] or not cfg["email"]["from"]:
            raise RuntimeError("email.to / email.from not set in config.yaml")
        if not password:
            raise RuntimeError(f"GMAIL_APP_PASSWORD not found in {cfg['paths']['env']} or the environment")
        messages = build_all(result, cfg, general)
        if not all(att.resized for _, _, att in messages if att):
            result.alerts.append("photos sent at full size: install Pillow (python3-pil) to resize them")
        e = cfg["email"]
        with smtp_factory(e["smtp_host"], e["smtp_port"], timeout=60) as smtp:
            smtp.login(e["from"], password)
            for i, (key, msg, _) in enumerate(messages):
                if i:
                    sleep(pause)   # keeps the inbox order; Gmail sorts by arrival
                smtp.send_message(msg)
                if key is not None:
                    result.sent_keys.add(key)

    return deliver
