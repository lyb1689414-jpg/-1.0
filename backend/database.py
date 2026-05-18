import sqlite3
import os
import time
from contextlib import contextmanager

DB_DIR = os.path.join(os.path.dirname(__file__), "data")
DB_PATH = os.path.join(DB_DIR, "grid_trading.db")


def get_db_path():
    os.makedirs(DB_DIR, exist_ok=True)
    return DB_PATH


@contextmanager
def get_db():
    conn = sqlite3.connect(get_db_path())
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db():
    os.makedirs(DB_DIR, exist_ok=True)
    conn = sqlite3.connect(get_db_path())
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS grids (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            grid_order_id INTEGER UNIQUE NOT NULL,
            symbol TEXT NOT NULL,
            direction TEXT NOT NULL,
            leverage INTEGER NOT NULL,
            investment REAL NOT NULL,
            grid_profit_rate REAL NOT NULL,
            price_lower REAL NOT NULL,
            price_upper REAL NOT NULL,
            grid_count INTEGER NOT NULL,
            stop_loss_price REAL,
            take_profit_price REAL,
            status TEXT NOT NULL DEFAULT 'running',
            created_at REAL NOT NULL,
            ended_at REAL,
            config_json TEXT
        );

        CREATE TABLE IF NOT EXISTS grid_snapshots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            grid_id INTEGER NOT NULL,
            total_pnl REAL DEFAULT 0,
            matched_count INTEGER DEFAULT 0,
            unmatched_count INTEGER DEFAULT 0,
            grid_profit_rate REAL,
            archived_at REAL NOT NULL,
            FOREIGN KEY (grid_id) REFERENCES grids(id)
        );
    """)
    conn.commit()
    conn.close()


def save_grid(grid_order_id: int, grid_data: dict):
    with get_db() as db:
        db.execute("""
            INSERT INTO grids (grid_order_id, symbol, direction, leverage, investment,
                grid_profit_rate, price_lower, price_upper, grid_count,
                stop_loss_price, take_profit_price, status, created_at, config_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'running', ?, ?)
        """, (
            grid_order_id, grid_data["symbol"], grid_data["direction"],
            grid_data["leverage"], grid_data["investment"], grid_data["grid_profit_rate"],
            grid_data["price_lower"], grid_data["price_upper"], grid_data["grid_count"],
            grid_data.get("stop_loss_price"), grid_data.get("take_profit_price"),
            time.time(), grid_data.get("config_json")
        ))


def get_running_grids():
    with get_db() as db:
        return [dict(r) for r in db.execute(
            "SELECT * FROM grids WHERE status='running' ORDER BY created_at DESC"
        ).fetchall()]


def get_all_grids(limit=50):
    with get_db() as db:
        return [dict(r) for r in db.execute(
            "SELECT * FROM grids ORDER BY created_at DESC LIMIT ?", (limit,)
        ).fetchall()]


def get_grid_by_order_id(grid_order_id: int):
    with get_db() as db:
        row = db.execute("SELECT * FROM grids WHERE grid_order_id=?", (grid_order_id,)).fetchone()
        return dict(row) if row else None


def get_grid_by_id(grid_id: int):
    with get_db() as db:
        row = db.execute("SELECT * FROM grids WHERE id=?", (grid_id,)).fetchone()
        return dict(row) if row else None


def update_grid_status(grid_order_id: int, status: str):
    with get_db() as db:
        if status in ("stopped", "closed"):
            db.execute("UPDATE grids SET status=?, ended_at=? WHERE grid_order_id=?",
                       (status, time.time(), grid_order_id))
        else:
            db.execute("UPDATE grids SET status=? WHERE grid_order_id=?", (status, grid_order_id))


def update_grid_stop_prices(grid_order_id: int, stop_loss: float = None, take_profit: float = None):
    with get_db() as db:
        updates = []
        params = []
        if stop_loss is not None:
            updates.append("stop_loss_price=?")
            params.append(stop_loss)
        if take_profit is not None:
            updates.append("take_profit_price=?")
            params.append(take_profit)
        if updates:
            params.append(grid_order_id)
            db.execute(f"UPDATE grids SET {', '.join(updates)} WHERE grid_order_id=?", params)


def save_grid_snapshot(grid_order_id: int, total_pnl: float, matched_count: int,
                       unmatched_count: int, grid_profit_rate: float):
    with get_db() as db:
        row = db.execute("SELECT id FROM grids WHERE grid_order_id=?", (grid_order_id,)).fetchone()
        if row:
            db.execute("""INSERT INTO grid_snapshots (grid_id, total_pnl, matched_count,
                unmatched_count, grid_profit_rate, archived_at) VALUES (?,?,?,?,?,?)""",
                       (row["id"], total_pnl, matched_count, unmatched_count, grid_profit_rate, time.time()))


def get_grid_snapshots(grid_order_id: int, limit: int = 50):
    with get_db() as db:
        row = db.execute("SELECT id FROM grids WHERE grid_order_id=?", (grid_order_id,)).fetchone()
        if not row:
            return []
        return [dict(r) for r in db.execute(
            "SELECT * FROM grid_snapshots WHERE grid_id=? ORDER BY archived_at DESC LIMIT ?",
            (row["id"], limit)
        ).fetchall()]
