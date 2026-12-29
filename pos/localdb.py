"""Almacén local en SQLite: productos, ventas, inventario y cola de eventos."""
from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone

from pos.domain import InvalidSaleError, Product, Sale

SCHEMA = """
CREATE TABLE IF NOT EXISTS products (
    id TEXT PRIMARY KEY, sku TEXT NOT NULL, barcode TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL, price_cents INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS stock_movements (
    id INTEGER PRIMARY KEY AUTOINCREMENT, product_id TEXT NOT NULL,
    delta INTEGER NOT NULL, reason TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS outbox (
    event_id TEXT PRIMARY KEY, seq INTEGER NOT NULL, caja_id TEXT NOT NULL,
    payload TEXT NOT NULL, created_at TEXT NOT NULL, sent_at TEXT
);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value INTEGER NOT NULL);
"""


def open_db(path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(path, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(SCHEMA)
    return conn


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def save_product(conn: sqlite3.Connection, product: Product) -> None:
    conn.execute(
        "INSERT INTO products (id, sku, barcode, name, price_cents) VALUES (?, ?, ?, ?, ?) "
        "ON CONFLICT(id) DO UPDATE SET sku=excluded.sku, barcode=excluded.barcode, "
        "name=excluded.name, price_cents=excluded.price_cents",
        (product.id, product.sku, product.barcode, product.name, product.price_cents),
    )


def find_by_barcode(conn: sqlite3.Connection, barcode: str) -> Product | None:
    row = conn.execute("SELECT * FROM products WHERE barcode = ?", (barcode,)).fetchone()
    if row is None:
        return None
    return Product(row["id"], row["sku"], row["barcode"], row["name"], row["price_cents"])


def stock_on_hand(conn: sqlite3.Connection, product_id: str) -> int:
    row = conn.execute(
        "SELECT COALESCE(SUM(delta), 0) AS on_hand FROM stock_movements WHERE product_id = ?",
        (product_id,),
    ).fetchone()
    return int(row["on_hand"])


def record_stock_entry(conn: sqlite3.Connection, product: Product, qty: int, caja_id: str) -> dict:
    """Registra una entrada de mercancía y la encola para la nube, en una transacción."""
    if qty <= 0:
        raise InvalidSaleError("La entrada debe ser de al menos una unidad")
    conn.execute("BEGIN IMMEDIATE")
    try:
        seq = _next_seq(conn, caja_id)
        event = {
            "event_id": str(uuid.uuid4()),
            "type": "stock_entry",
            "caja_id": caja_id,
            "seq": seq,
            "created_at": _now(),
            "product_id": product.id,
            "sku": product.sku,
            "name": product.name,
            "qty": qty,
        }
        conn.execute(
            "INSERT INTO stock_movements (product_id, delta, reason, created_at) VALUES (?, ?, 'entrada', ?)",
            (product.id, qty, event["created_at"]),
        )
        _enqueue(conn, event)
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    return event


def _enqueue(conn: sqlite3.Connection, event: dict) -> None:
    conn.execute(
        "INSERT INTO outbox (event_id, seq, caja_id, payload, created_at) VALUES (?, ?, ?, ?, ?)",
        (event["event_id"], event["seq"], event["caja_id"], json.dumps(event), event["created_at"]),
    )


def _next_seq(conn: sqlite3.Connection, caja_id: str) -> int:
    key = f"seq:{caja_id}"
    conn.execute("INSERT INTO meta (key, value) VALUES (?, 0) ON CONFLICT(key) DO NOTHING", (key,))
    conn.execute("UPDATE meta SET value = value + 1 WHERE key = ?", (key,))
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return int(row["value"])


def record_sale(conn: sqlite3.Connection, sale: Sale, caja_id: str) -> dict:
    """Confirma la venta, su inventario y su evento en una sola transacción."""
    sale.validate()
    conn.execute("BEGIN IMMEDIATE")
    try:
        seq = _next_seq(conn, caja_id)
        event = {
            "event_id": str(uuid.uuid4()),
            "type": "sale_registered",
            "caja_id": caja_id,
            "seq": seq,
            "created_at": _now(),
            "lines": [
                {
                    "product_id": line.product.id,
                    "sku": line.product.sku,
                    "name": line.product.name,
                    "qty": line.qty,
                    "unit_price_cents": line.product.price_cents,
                }
                for line in sale.lines
            ],
            "payments": [
                {"method": p.method, "amount_cents": p.amount_cents} for p in sale.applied_payments()
            ],
            "total_cents": sale.total_cents(),
            "change_cents": sale.change_cents(),
        }
        for line in sale.lines:
            conn.execute(
                "INSERT INTO stock_movements (product_id, delta, reason, created_at) VALUES (?, ?, 'venta', ?)",
                (line.product.id, -line.qty, event["created_at"]),
            )
        _enqueue(conn, event)
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    return event


def pending_events(conn: sqlite3.Connection, limit: int = 100) -> list[dict]:
    rows = conn.execute(
        "SELECT payload FROM outbox WHERE sent_at IS NULL ORDER BY seq LIMIT ?", (limit,)
    ).fetchall()
    return [json.loads(r["payload"]) for r in rows]


def mark_sent(conn: sqlite3.Connection, event_ids: list[str]) -> None:
    conn.executemany(
        "UPDATE outbox SET sent_at = ? WHERE event_id = ?",
        [(_now(), eid) for eid in event_ids],
    )
