"""Configuration: built-in defaults, overlaid with config.yaml when present."""
from __future__ import annotations

import copy
from pathlib import Path

import yaml

DEFAULTS: dict = {
    "dealer": {
        "domain": "motorone.ca",
        "name": "Motor One Auto Sales",
        "address": "128-8571 Alexandra Rd, Richmond, BC V6X 1C3",
        "dl_number": "41711",            # Dealer # published on the dealership's own website
        "doc_fee": 699,
        "doc_fee_regex": r"Doc Fee:\s*\$([\d,]+)|\$([\d,]+)\s*documentation fee",
        "hours": {"mon_sat": "10:00–18:00", "sun": "11:00–17:00"},
        "price_style": "all_in",         # all_in | plus_fees (proposal 7.4; manager to confirm)
        "finance_url": "",               # dealership finance application; empty -> fallback reply
        "image_base": "https://hillzcdn.ca",
    },
    "salesperson": {"name_zh": "", "name_en": "", "phone_text": ""},
    "call_contact": {"name": "", "phone": ""},
    "contact_cta": {
        "en": "Message me here · Text/WhatsApp: {phone_text} · Call: {call_name} {call_phone}",
        "en_single": "Message me here · Text/WhatsApp: {phone_text}",   # no colleague: steer to text (7.3)
        "en_no_phone": "Message me here",
        "xhs": "私信咨询",
    },
    "posts": {
        "area_zh": "大温",                # first word of the Chinese title
        "max_photos": 9,
        "title_selling_points": 2,       # at most this many suffix words in the Chinese title
        "xhs_title_max": 20,             # Xiaohongshu title limit (every character counted as 1)
        "alternatives": 3,               # in-stock suggestions in the "car is gone" reply
        "daily_picks": 3,
        "max_photos_pick": 3,
        "photo_long_edge": 1280,         # resized when Pillow is installed
        "max_attach_mb": 17,             # ~23MB after base64, under Gmail's 25MB
    },
    "email": {
        "to": [],                        # Lei only until M4's three clean days, then the user too
        "alert_to": [],                  # Lei only: alerts never go to the user
        "from": "",                      # the dedicated Gmail address
        "smtp_host": "smtp.gmail.com",
        "smtp_port": 465,                # SSL; password from GMAIL_APP_PASSWORD in .env
        "send_when_no_change": True,
    },
    "site": {
        "category_priority": ["Electric", "Luxury", "Family SUVs & 7-Seaters", "Under $10k", "General"],
        # prices always use the fee-inclusive total; Family matches SUVs or cars with min_seats or more
        "categories": [
            {"zh": "一万以下代步车", "en": "Under $10k", "max_total": 10000, "leadins": "commuter"},
            {"zh": "家用 SUV 和七座", "en": "Family SUVs & 7-Seaters", "body_types": ["SUV"], "min_seats": 7,
             "leadins": "family"},
            {"zh": "电车", "en": "Electric", "fuel_types": ["Electric"], "leadins": "electric"},
            {"zh": "豪华车", "en": "Luxury", "makes": ["Mercedes-Benz", "BMW", "Audi", "Lexus", "Porsche",
             "Land Rover", "Tesla", "Bentley"], "min_total": 50000, "leadins": "luxury"},
        ],
    },
    "fetch": {
        # Generic, honest client name; never put personal details here.
        "user_agent": "Mozilla/5.0 (compatible; inventory-check/0.1)",
        "min_interval_s": 1.5,   # spacing between any two requests
        "retries": 3,            # retries after the first attempt, on 5xx and network errors only
        "backoff_s": 2.0,        # sleep backoff_s ** attempt between retries
        "timeout_s": 30,
    },
    "diff": {
        "min_price_drop": 100,
        "abnormal_min_count": 10,
        "abnormal_drop_ratio": 0.3,
        "min_hours_between_runs": 20,
        "control_check_cars": 3,
    },
    "fields": {
        "min_valid_price": 500,
        "max_valid_price": 500000,
        "title_conflict_regex": r"\brebuilt\b|\bsalvage\b|\bflood|\blien\b|out of province",
        "no_accident_suffix_regex": r"no\s*(reported\s*)?accidents?|accident[\s-]*free",
    },
    "paths": {
        "db": "data/car.db",
        "evidence_dir": "data/evidence",
        "photo_dir": "data/photos",
        "templates_dir": "templates",
        "env": ".env",                   # GMAIL_APP_PASSWORD=...; mode 600, not in git
        "preview": "data/preview",       # folder written by --dry-run: one HTML file per email
        "lock": "data/run.lock",         # flock: a second run waits for nothing and exits 3
    },
    "schedule_tz": "America/Vancouver",
    "heartbeat_url": "",                 # healthchecks.io ping URL; empty -> no heartbeat
}


def _merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = value
    return out


REPO_TEMPLATES = Path(__file__).resolve().parent.parent / "templates"


def load(path: str | Path | None) -> dict:
    """Return the defaults overlaid with the YAML file at path, if it exists. A relative
    templates_dir that doesn't exist from the working directory means the one shipped with
    the code, so the service can run from its state directory (deploy/)."""
    cfg = copy.deepcopy(DEFAULTS)
    if path and Path(path).exists():
        with open(path, encoding="utf-8") as f:
            cfg = _merge(DEFAULTS, yaml.safe_load(f) or {})
    t = Path(cfg["paths"]["templates_dir"])
    if not t.is_absolute() and not t.exists() and REPO_TEMPLATES.exists():
        cfg["paths"]["templates_dir"] = str(REPO_TEMPLATES)
    return cfg
