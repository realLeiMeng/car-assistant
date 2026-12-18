"""SQLite storage. Observations and "reported to the user" state live in separate columns
and are committed at different times (proposal 7.2)."""
from __future__ import annotations

import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY,
    started_at TEXT NOT NULL,
    status TEXT NOT NULL,          -- bootstrap | normal | accepted | suspicious | abnormal
    car_count INTEGER,
    note TEXT
);

CREATE TABLE IF NOT EXISTS vehicles (
    key INTEGER PRIMARY KEY,
    vin TEXT UNIQUE,               -- NULL allowed (falls back to listing_id)
    listing_id INTEGER NOT NULL,
    stock_no TEXT,
    slug TEXT,
    year INTEGER,
    make TEXT,
    model TEXT,
    trim TEXT,
    price INTEGER,                 -- NULL = price on request / no valid price
    call_for_price INTEGER NOT NULL DEFAULT 0,
    odometer INTEGER,
    odometer_unit TEXT,
    list_order INTEGER,
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL,
    -- observations
    state TEXT NOT NULL,           -- active | missing | delisted | sold
    missing_since TEXT,            -- first absence on a normal run
    -- reported state: changed only after a successful send
    reported_known INTEGER NOT NULL DEFAULT 0,
    reported_price INTEGER,
    reported_state TEXT,
    facts_json TEXT,               -- latest whitelisted listing fields (hillz._facts), for posts
    last_leadin TEXT,              -- lead-in last sent for this car, to avoid back-to-back repeats
    last_picked TEXT,              -- local date it was last a daily pick (rotation, committed with the send)
    photos_owed INTEGER NOT NULL DEFAULT 0  -- unused since per-car emails (kept for existing databases)
);
CREATE INDEX IF NOT EXISTS vehicles_listing_id ON vehicles(listing_id);

CREATE TABLE IF NOT EXISTS price_history (
    vehicle_key INTEGER NOT NULL REFERENCES vehicles(key),
    observed_at TEXT NOT NULL,
    price INTEGER,
    call_for_price INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS sends (
    id INTEGER PRIMARY KEY,
    sent_at TEXT NOT NULL,
    local_date TEXT NOT NULL,
    event_count INTEGER NOT NULL
);
"""


def connect(path: str | Path) -> sqlite3.Connection:
    if str(path) != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
    cols = {r[1] for r in conn.execute("PRAGMA table_info(vehicles)")}
    added = {"facts_json": "TEXT", "last_leadin": "TEXT", "last_picked": "TEXT",
             "photos_owed": "INTEGER NOT NULL DEFAULT 0"}
    for col, decl in added.items():   # databases created by earlier milestones
        if col not in cols:
            conn.execute(f"ALTER TABLE vehicles ADD COLUMN {col} {decl}")
    return conn


def vehicle_count(conn: sqlite3.Connection) -> int:
    return conn.execute("SELECT COUNT(*) FROM vehicles").fetchone()[0]


def last_baseline_count(conn: sqlite3.Connection) -> int | None:
    """Car count of the last run that set the baseline (bootstrap, normal or accepted)."""
    row = conn.execute(
        "SELECT car_count FROM runs WHERE status IN ('bootstrap','normal','accepted') ORDER BY id DESC LIMIT 1"
    ).fetchone()
    return row[0] if row else None


def log_run(conn: sqlite3.Connection, started_at: str, status: str, car_count: int | None, note: str = "") -> None:
    conn.execute(
        "INSERT INTO runs (started_at, status, car_count, note) VALUES (?, ?, ?, ?)",
        (started_at, status, car_count, note),
    )


def sent_on(conn: sqlite3.Connection, local_date: str) -> bool:
    """The "sent for date X" record (proposal 7.2)."""
    return conn.execute("SELECT 1 FROM sends WHERE local_date = ?", (local_date,)).fetchone() is not None


def get(conn: sqlite3.Connection, key: int) -> sqlite3.Row:
    return conn.execute("SELECT * FROM vehicles WHERE key = ?", (key,)).fetchone()
