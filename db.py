"""SQLite database helpers and schema setup for Danish Hobby Store."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from flask import current_app, g

from config import Config

SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'customer' CHECK(role IN ('customer', 'admin')),
    phone TEXT DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS kits (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    slug TEXT NOT NULL UNIQUE,
    kit_number TEXT NOT NULL,
    name TEXT NOT NULL,
    model_code TEXT DEFAULT '',
    grade TEXT NOT NULL CHECK(grade IN ('HG', 'RG', 'MG')),
    line TEXT NOT NULL DEFAULT 'HGBF',
    scale TEXT NOT NULL,
    series TEXT NOT NULL,
    price_rm REAL NOT NULL CHECK(price_rm >= 0),
    stock_qty INTEGER NOT NULL DEFAULT 0 CHECK(stock_qty >= 0),
    is_preorder INTEGER NOT NULL DEFAULT 0 CHECK(is_preorder IN (0, 1)),
    preorder_release TEXT DEFAULT '',
    description TEXT DEFAULT '',
    image_url TEXT NOT NULL,
    image_credit_url TEXT DEFAULT '',
    image_source_name TEXT DEFAULT 'Placeholder',
    gallery_json TEXT DEFAULT '[]',
    featured INTEGER NOT NULL DEFAULT 0,
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_kits_grade ON kits(grade);
CREATE INDEX IF NOT EXISTS idx_kits_series ON kits(series);
CREATE INDEX IF NOT EXISTS idx_kits_active ON kits(is_active);

CREATE TABLE IF NOT EXISTS cart_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER,
    session_token TEXT,
    kit_id INTEGER NOT NULL,
    quantity INTEGER NOT NULL CHECK(quantity > 0),
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
    FOREIGN KEY (kit_id) REFERENCES kits(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_cart_user ON cart_items(user_id);
CREATE INDEX IF NOT EXISTS idx_cart_session ON cart_items(session_token);

CREATE TABLE IF NOT EXISTS wishlists (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    kit_id INTEGER NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(user_id, kit_id),
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
    FOREIGN KEY (kit_id) REFERENCES kits(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS stock_alerts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kit_id INTEGER NOT NULL,
    user_id INTEGER,
    email TEXT NOT NULL COLLATE NOCASE,
    alert_type TEXT NOT NULL DEFAULT 'restock' CHECK(alert_type IN ('restock', 'preorder')),
    notified INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(kit_id, email, alert_type),
    FOREIGN KEY (kit_id) REFERENCES kits(id) ON DELETE CASCADE,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_number TEXT NOT NULL UNIQUE,
    user_id INTEGER,
    customer_name TEXT NOT NULL,
    customer_email TEXT NOT NULL,
    customer_phone TEXT NOT NULL,
    address_line1 TEXT NOT NULL,
    address_line2 TEXT DEFAULT '',
    city TEXT NOT NULL,
    postcode TEXT NOT NULL,
    state TEXT NOT NULL,
    region TEXT NOT NULL CHECK(region IN ('west', 'east')),
    subtotal_rm REAL NOT NULL,
    shipping_rm REAL NOT NULL,
    total_rm REAL NOT NULL,
    payment_method TEXT NOT NULL CHECK(payment_method IN ('fpx', 'tng', 'card')),
    payment_gateway TEXT NOT NULL DEFAULT 'local_sandbox',
    payment_ref TEXT DEFAULT '',
    payment_status TEXT NOT NULL DEFAULT 'pending' CHECK(payment_status IN ('pending', 'paid', 'failed', 'refunded')),
    order_status TEXT NOT NULL DEFAULT 'pending_payment' CHECK(
        order_status IN ('pending_payment', 'processing', 'packed', 'shipped', 'delivered', 'cancelled')
    ),
    courier_name TEXT DEFAULT '',
    tracking_number TEXT DEFAULT '',
    notes TEXT DEFAULT '',
    has_preorder INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS order_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER NOT NULL,
    kit_id INTEGER,
    kit_name TEXT NOT NULL,
    kit_number TEXT NOT NULL,
    unit_price_rm REAL NOT NULL,
    quantity INTEGER NOT NULL,
    line_total_rm REAL NOT NULL,
    is_preorder INTEGER NOT NULL DEFAULT 0,
    FOREIGN KEY (order_id) REFERENCES orders(id) ON DELETE CASCADE,
    FOREIGN KEY (kit_id) REFERENCES kits(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS payment_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER NOT NULL,
    gateway TEXT NOT NULL,
    event_ref TEXT DEFAULT '',
    status TEXT NOT NULL,
    signature_valid INTEGER NOT NULL DEFAULT 0,
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (order_id) REFERENCES orders(id) ON DELETE CASCADE
);
"""


def connect(db_path: Path | None = None) -> sqlite3.Connection:
    path = db_path or Config.DATABASE_PATH
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def get_db() -> sqlite3.Connection:
    if "db" not in g:
        db_path = Path(current_app.config["DATABASE_PATH"]) if current_app else Config.DATABASE_PATH
        g.db = connect(db_path)
    return g.db


def close_db(exception: Exception | None = None) -> None:
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db(db_path: Path | None = None) -> None:
    conn = connect(db_path)
    try:
        conn.executescript(SCHEMA_SQL)
        conn.commit()
    finally:
        conn.close()
