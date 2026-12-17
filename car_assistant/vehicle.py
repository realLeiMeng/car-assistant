"""One car, ready for posting: title parsing, field normalization, mapping to Chinese,
and the suffix cross-checks (proposal 7.3). Facts come only from the listing record."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

TEMPLATE_FILES = ("mapping", "hashtags", "replies", "leadins", "claims")
ALL_WHEEL = {"AWD", "4WD", "4X4"}
DRIVETRAINS = ALL_WHEEL | {"FWD", "RWD"}


def load_templates(directory: str | Path) -> dict:
    t = {}
    for name in TEMPLATE_FILES:
        with open(Path(directory) / f"{name}.yaml", encoding="utf-8") as f:
            t[name] = yaml.safe_load(f)
    tags = t["hashtags"]
    allowed = set(tags["area"]) | {x for v in tags["category"].values() for x in v} | set(tags["make"].values())
    allowed |= {d["tag"] for d in tags["derived"]}
    refused = allowed & set(tags["never"])
    if refused:
        raise ValueError(f"hashtags.yaml whitelists tags from its own never list: {sorted(refused)}")
    return t


def _key(s: str) -> str:
    return re.sub(r"\s+", " ", s.strip()).lower()


class Mapper:
    """Field values -> Chinese from templates/mapping.yaml. Unmapped values stay English and are collected."""

    def __init__(self, mapping: dict):
        self.m = mapping
        self.tables = {
            kind: {_key(k): v for k, v in (mapping.get(kind) or {}).items()}
            for kind in ("colour", "transmission", "drivetrain", "body", "fuel", "title_status")
        }
        self.makes = {re.sub(r"[\s-]", "", m.lower()): m for m in mapping.get("make") or []}
        self.suffix = [(re.compile(e["match"], re.I), e["zh"], bool(e.get("title"))) for e in mapping.get("suffix") or []]
        self.patterns = [
            (re.compile(e["match"], re.I), e["zh"], bool(e.get("title"))) for e in mapping.get("suffix_patterns") or []
        ]
        self.keep_english = {_key(s) for s in mapping.get("suffix_keep_english") or []}
        self.unmapped: set[tuple[str, str]] = set()

    def field(self, kind: str, value: str | None) -> str | None:
        if not value:
            return None
        zh = self.tables[kind].get(_key(value))
        if zh is None:
            self.unmapped.add((kind, value))
        return zh

    def make(self, raw: str | None) -> str | None:
        if not raw:
            return None
        canon = self.makes.get(re.sub(r"[\s-]", "", raw.lower()))
        if canon is None:
            self.unmapped.add(("make", raw))
            return raw
        return canon

    def segment(self, seg: str, alert: bool = True) -> tuple[str | None, bool]:
        """(Chinese, may go in the title) for one suffix segment; (None, False) if unmapped."""
        for rx, zh, title in self.suffix:
            if rx.fullmatch(seg.strip()):
                return zh, title
        for rx, zh, title in self.patterns:
            m = rx.fullmatch(seg.strip())
            if m:
                return self._fill(zh, m), title
        if alert and _key(seg) not in self.keep_english:
            self.unmapped.add(("suffix", seg))
        return None, False

    def _fill(self, template: str, m: re.Match) -> str:
        def sub(x: re.Match) -> str:
            spec = x.group(1)
            if spec.startswith("colour:"):
                value = m.group(int(spec.split(":")[1]))
                return self.tables["colour"].get(_key(value), value)
            return m.group(int(spec))
        return re.sub(r"\{([^}]+)\}", sub, template)


# ---------------------------------------------------------------- title parsing (7.3)


def _phrase(text: str) -> str:
    """Regex for a phrase where spaces and hyphens are interchangeable (Mercedes Benz / Mercedes-Benz)."""
    return r"[\s-]+".join(re.escape(p) for p in re.split(r"[\s-]+", text.strip()) if p)


def _strip_prefix(text: str, *prefixes: str | None) -> str:
    for p in prefixes:
        if p:
            m = re.match(rf"\s*{_phrase(str(p))}(?:\s+|$)", text, re.I)
            if m:
                text = text[m.end():]
    return text


def clean_segment(seg: str) -> str:
    """Trim; strip a stray leading lowercase letter + space ("v Twin Sunroofs").
    Lowercase only: "M PACKAGE" (BMW) must survive."""
    seg = seg.strip()
    return re.sub(r"^[a-z]\s+", "", seg).strip()


def split_title(year, make: str | None, model: str | None, trim: str | None) -> tuple[str, str | None, list[str]]:
    """(model name, trim, suffix segments). The English title uses neither trim nor segments (7.3):
    the trim is the text before the first "|" in the trim field, cleaned like a segment."""
    model_parts = (model or "").split("|")
    name = _strip_prefix(model_parts[0], year, make).strip()
    trim_parts = (trim or "").split("|")
    head = _strip_prefix(trim_parts[0], year, make)
    head = _strip_prefix(head, name) if re.match(rf"\s*{_phrase(str(year))}\s", trim_parts[0] or "") else head
    head = clean_segment(head)
    head = head if len(head) > 1 else None
    segments, seen = [], {_key(head)} if head else set()
    for raw in model_parts[1:] + trim_parts[1:]:
        seg = clean_segment(raw)
        if len(seg) <= 1 or _key(seg) in seen:
            continue
        seen.add(_key(seg))
        segments.append(seg)
    return name, head, segments


# ---------------------------------------------------------------- the car


@dataclass
class Car:
    listing_id: int
    slug: str | None
    year: int | None
    make: str | None
    model: str               # model name only, without year, make or suffix
    trim: str | None         # dealer's trim text (a product name: never mapped, never alerted)
    segments: list[str]      # dealer suffix text after cross-checks, verbatim
    odometer: int | None
    odometer_unit: str | None
    vin: str | None
    vin_shown: bool
    stock_no: str | None
    price: int | None        # website price before the doc fee; None = price on request / invalid
    call_for_price: bool
    exterior_colour: str | None
    interior_colour: str | None
    transmission: str | None
    drivetrain: str | None
    body: str | None
    fuel: str | None
    seats: int | None
    title_status: str | None
    carfax_link: str | None
    description: str
    raw_title: str           # model + trim as the dealership wrote them, for the conflict check
    no_accident: str | None  # the dealership's own wording, verbatim
    alerts: list[str] = field(default_factory=list)

    @property
    def label(self) -> str:
        return " ".join(str(p) for p in (self.year, self.make, self.model) if p)


def transmission_kind(name: str | None) -> str | None:
    if not name:
        return None
    n = name.lower()
    return "Manual" if "manual" in n else "Automatic" if "automatic" in n or "auto" in n else None


def _colour_eq(a: str | None, b: str) -> bool:
    norm = lambda s: (s or "").lower().replace("grey", "gray")  # noqa: E731
    return norm(a) == norm(b)


def _cross_check(car: Car) -> None:
    """Suffix facts against fields: on a mismatch the field wins, the segment is dropped, Lei is alerted."""
    kept = []
    for seg in car.segments:
        s = seg.lower()
        problem = None
        km = re.search(r"([\d,]+)\s*km\b", s)
        colours = re.fullmatch(r"(\w+) on (\w+)", s)
        if km:
            n = int(km.group(1).replace(",", ""))
            if car.odometer_unit != "km" or n != car.odometer:
                problem = f"says {n} km, odometer field is {car.odometer} {car.odometer_unit}"
        elif colours:
            if not (_colour_eq(car.exterior_colour, colours.group(1)) and _colour_eq(car.interior_colour, colours.group(2))):
                problem = f"colour fields are {car.exterior_colour} / {car.interior_colour}"
        elif s in ("automatic", "manual"):
            if transmission_kind(car.transmission) != s.capitalize():
                problem = f"transmission field is {car.transmission}"
        elif re.fullmatch(r"((quattro|4matic|xdrive)\s+)?(awd|4x4|4wd|fwd|rwd)", s):
            d = s.split()[-1].upper()
            same = (d in ALL_WHEEL and car.drivetrain in ALL_WHEEL) or d == car.drivetrain
            if not same:
                problem = f"drivetrain field is {car.drivetrain}"
        elif s == "clean title" and car.title_status != "Clean":
            problem = f"title status field is {car.title_status}"
        if problem:
            car.alerts.append(f"{car.label}: dealer text '{seg}' disagrees with the data ({problem}); left out")
        else:
            kept.append(seg)
    car.segments = kept


def build_car(listing_id: int, slug: str | None, facts: dict, mapper: Mapper, cfg: dict) -> Car:
    f = facts
    make = mapper.make(f.get("make"))
    name, trim, segments = split_title(f.get("year"), f.get("make"), f.get("model"), f.get("trim"))
    alerts: list[str] = []

    lo, hi = cfg["fields"]["min_valid_price"], cfg["fields"]["max_valid_price"]
    price = f.get("sell_price")
    if f.get("call_for_price") or price is None or not lo <= price <= hi:
        price = None

    drive = (f.get("drivetrain") or "").strip().upper() or None
    if drive and drive not in DRIVETRAINS:
        drive = None   # e.g. "automatic" in the drivetrain field (7.3): treated as empty

    trans = f.get("transmission")
    alt = transmission_kind(f.get("transmission_text"))
    if trans and alt and transmission_kind(trans) != alt:
        alerts.append(f"{listing_id}: transmission fields disagree ({trans} / {f.get('transmission_text')}); left out")
        trans = None

    fuel = f.get("fuel")
    if fuel and _key(fuel) == "gasoline fuel":
        fuel = "Gasoline"

    rx = re.compile(cfg["fields"]["no_accident_suffix_regex"], re.I)
    no_accident = next((s for s in segments if rx.search(s)), None)

    car = Car(
        listing_id=listing_id, slug=slug, year=f.get("year") or None, make=make, model=name, trim=trim,
        segments=segments, odometer=f.get("odometer") or None, odometer_unit=f.get("odometer_unit"),
        vin=f.get("vin"), vin_shown=bool(f.get("vin_shown")), stock_no=f.get("stock_no"),
        price=price, call_for_price=bool(f.get("call_for_price")),
        exterior_colour=f.get("exterior_colour"), interior_colour=f.get("interior_colour"),
        transmission=trans, drivetrain=drive, body=f.get("body"), fuel=fuel, seats=f.get("seats"),
        title_status=f.get("title_status"), carfax_link=f.get("carfax_link"),
        description=f.get("description") or "",
        raw_title=" | ".join(x for x in (f.get("model"), f.get("trim")) if x),
        no_accident=no_accident, alerts=alerts,
    )
    _cross_check(car)
    return car
