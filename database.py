"""SQLite persistence layer for RouteOptiX."""
import os
import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_DB_PATH = BASE_DIR / "instance" / "routeoptix.db"
# Reuse a legacy project-root database when present instead of silently starting fresh.
LEGACY_DB_PATH = BASE_DIR / "routeoptix.db"
def _database_has_users(path):
    if not path.exists():
        return False
    try:
        probe = sqlite3.connect(str(path), timeout=2)
        try:
            tables = {row[0] for row in probe.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "users" not in tables:
                return False
            return probe.execute("SELECT COUNT(*) FROM users").fetchone()[0] > 0
        finally:
            probe.close()
    except sqlite3.Error:
        return False


_configured = os.getenv("ROUTEOPTIX_DB_PATH")
if _configured:
    DB_PATH = Path(_configured).expanduser().resolve()
elif LEGACY_DB_PATH.exists() and not DEFAULT_DB_PATH.exists():
    DB_PATH = LEGACY_DB_PATH.resolve()
elif LEGACY_DB_PATH.exists() and DEFAULT_DB_PATH.exists() and _database_has_users(LEGACY_DB_PATH) and not _database_has_users(DEFAULT_DB_PATH):
    DB_PATH = LEGACY_DB_PATH.resolve()
else:
    DB_PATH = DEFAULT_DB_PATH.resolve()


def connect():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH), timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 15000")
    return conn


def _columns(conn, table):
    return {row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}


def _ensure_columns(conn, table, definitions):
    existing = _columns(conn, table)
    for name, definition in definitions.items():
        if name not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")


def init_db():
    """Create tables and safely add newer columns to older compatible databases."""
    conn = connect()
    try:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            email TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'driver' CHECK (role IN ('manager','driver')),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS vehicles (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            vehicle_code TEXT NOT NULL UNIQUE,
            vehicle_type TEXT NOT NULL DEFAULT 'Delivery Van',
            capacity_kg REAL NOT NULL DEFAULT 100,
            cost_per_km REAL NOT NULL DEFAULT 12,
            available INTEGER NOT NULL DEFAULT 1 CHECK (available IN (0,1)),
            driver_id INTEGER,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(driver_id) REFERENCES users(id) ON DELETE SET NULL
        );
        CREATE TABLE IF NOT EXISTS deliveries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_code TEXT NOT NULL UNIQUE,
            customer_name TEXT NOT NULL,
            address TEXT NOT NULL,
            latitude REAL NOT NULL,
            longitude REAL NOT NULL,
            weight_kg REAL NOT NULL DEFAULT 1,
            priority TEXT NOT NULL DEFAULT 'Normal',
            status TEXT NOT NULL DEFAULT 'Pending',
            vehicle_id INTEGER,
            driver_id INTEGER,
            stop_order INTEGER,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(vehicle_id) REFERENCES vehicles(id) ON DELETE SET NULL,
            FOREIGN KEY(driver_id) REFERENCES users(id) ON DELETE SET NULL
        );
        CREATE TABLE IF NOT EXISTS optimization_runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            total_distance_km REAL NOT NULL DEFAULT 0,
            estimated_cost REAL NOT NULL DEFAULT 0,
            deliveries_assigned INTEGER NOT NULL DEFAULT 0,
            summary TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        """)
        # These migrations support older versions of the same project schema.
        _ensure_columns(conn, "users", {
            "name": "TEXT NOT NULL DEFAULT ''", "email": "TEXT NOT NULL DEFAULT ''",
            "password_hash": "TEXT NOT NULL DEFAULT ''", "role": "TEXT NOT NULL DEFAULT 'driver'",
            "created_at": "TEXT"
        })
        _ensure_columns(conn, "vehicles", {
            "vehicle_type": "TEXT NOT NULL DEFAULT 'Delivery Van'", "capacity_kg": "REAL NOT NULL DEFAULT 100",
            "cost_per_km": "REAL NOT NULL DEFAULT 12", "available": "INTEGER NOT NULL DEFAULT 1",
            "driver_id": "INTEGER", "created_at": "TEXT"
        })
        _ensure_columns(conn, "deliveries", {
            "order_code": "TEXT NOT NULL DEFAULT ''", "customer_name": "TEXT NOT NULL DEFAULT ''",
            "address": "TEXT NOT NULL DEFAULT ''", "latitude": "REAL NOT NULL DEFAULT 18.5204",
            "longitude": "REAL NOT NULL DEFAULT 73.8567", "weight_kg": "REAL NOT NULL DEFAULT 1",
            "priority": "TEXT NOT NULL DEFAULT 'Normal'", "status": "TEXT NOT NULL DEFAULT 'Pending'",
            "vehicle_id": "INTEGER", "driver_id": "INTEGER", "stop_order": "INTEGER",
            "created_at": "TEXT"
        })
        _ensure_columns(conn, "optimization_runs", {
            "total_distance_km": "REAL NOT NULL DEFAULT 0", "estimated_cost": "REAL NOT NULL DEFAULT 0",
            "deliveries_assigned": "INTEGER NOT NULL DEFAULT 0", "summary": "TEXT",
            "created_at": "TEXT"
        })
        conn.execute("CREATE INDEX IF NOT EXISTS idx_delivery_status ON deliveries(status)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_delivery_driver ON deliveries(driver_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_delivery_vehicle ON deliveries(vehicle_id)")
        conn.commit()
    finally:
        conn.close()


def query_all(sql, params=()):
    conn = connect()
    try:
        return [dict(row) for row in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()


def query_one(sql, params=()):
    conn = connect()
    try:
        row = conn.execute(sql, params).fetchone()
        return dict(row) if row is not None else None
    finally:
        conn.close()


def execute(sql, params=()):
    conn = connect()
    try:
        cursor = conn.execute(sql, params)
        conn.commit()
        return cursor.lastrowid, cursor.rowcount
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()







