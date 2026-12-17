"""Configuration: built-in defaults, overlaid with config.yaml when present."""
from __future__ import annotations

import copy
from pathlib import Path

import yaml

DEFAULTS: dict = {
    "dealer": {
        "domain": "motorone.ca",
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
    },
    "paths": {
        "db": "data/car.db",
        "evidence_dir": "data/evidence",
    },
    "schedule_tz": "America/Vancouver",
}


def _merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = value
    return out


def load(path: str | Path | None) -> dict:
    """Return the defaults overlaid with the YAML file at path, if it exists."""
    if path and Path(path).exists():
        with open(path, encoding="utf-8") as f:
            return _merge(DEFAULTS, yaml.safe_load(f) or {})
    return copy.deepcopy(DEFAULTS)
