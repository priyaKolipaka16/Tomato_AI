import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from app.config import DB_PATH, DEFAULT_RPM, DEFAULT_BUDGET_INR, DEFAULT_TOKEN_BUDGET


def connect():
    path = Path(DB_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(str(path), timeout=30, check_same_thread=False)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA journal_mode = WAL")
    return connection


@contextmanager
def transaction():
    connection = connect()
    try:
        connection.execute("BEGIN IMMEDIATE")
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def init_db():
    with transaction() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS teams (
            team_id TEXT PRIMARY KEY,
            rpm INTEGER NOT NULL,
            budget_inr REAL NOT NULL,
            spent_inr REAL NOT NULL DEFAULT 0,
            token_budget INTEGER NOT NULL,
            tokens_used INTEGER NOT NULL DEFAULT 0,
            blocked_topics TEXT NOT NULL DEFAULT '[]',
            routing_policy TEXT NOT NULL DEFAULT 'cheapest',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS api_keys (
            key_hash TEXT PRIMARY KEY,
            team_id TEXT NOT NULL REFERENCES teams(team_id),
            label TEXT NOT NULL DEFAULT 'default',
            active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS usage_records (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            request_id TEXT NOT NULL,
            team_id TEXT NOT NULL,
            provider TEXT NOT NULL,
            model TEXT,
            prompt_tokens INTEGER NOT NULL,
            completion_tokens INTEGER NOT NULL,
            total_tokens INTEGER NOT NULL,
            spend_inr REAL NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS idx_usage_team_date ON usage_records(team_id, created_at);
        CREATE TABLE IF NOT EXISTS traces (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            request_id TEXT NOT NULL UNIQUE,
            team_id TEXT NOT NULL,
            route_policy TEXT,
            provider TEXT,
            status TEXT NOT NULL,
            cache_hit INTEGER NOT NULL DEFAULT 0,
            fallback_used INTEGER NOT NULL DEFAULT 0,
            prompt_tokens INTEGER NOT NULL DEFAULT 0,
            completion_tokens INTEGER NOT NULL DEFAULT 0,
            total_tokens INTEGER NOT NULL DEFAULT 0,
            spend_inr REAL NOT NULL DEFAULT 0,
            latency_ms REAL NOT NULL DEFAULT 0,
            gateway_overhead_ms REAL NOT NULL DEFAULT 0,
            error_type TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS idx_trace_team_date ON traces(team_id, created_at);
        CREATE TABLE IF NOT EXISTS cache_entries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            team_id TEXT NOT NULL,
            metadata_key TEXT NOT NULL,
            query_text TEXT NOT NULL,
            embedding TEXT NOT NULL,
            response_json TEXT NOT NULL,
            expires_at REAL NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS idx_cache_team_meta ON cache_entries(team_id, metadata_key);
        CREATE TABLE IF NOT EXISTS prompts (
            team_id TEXT NOT NULL,
            prompt_name TEXT NOT NULL,
            version INTEGER NOT NULL,
            template TEXT NOT NULL,
            variables TEXT NOT NULL DEFAULT '[]',
            is_active INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY(team_id, prompt_name, version)
        );
        CREATE TABLE IF NOT EXISTS eval_datasets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            team_id TEXT NOT NULL,
            dataset_name TEXT NOT NULL,
            cases_json TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(team_id, dataset_name)
        );
        CREATE TABLE IF NOT EXISTS eval_runs (
            run_id TEXT PRIMARY KEY,
            team_id TEXT NOT NULL,
            dataset_name TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            summary_json TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            completed_at TEXT
        );
        CREATE TABLE IF NOT EXISTS eval_results (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            run_id TEXT NOT NULL REFERENCES eval_runs(run_id),
            provider TEXT NOT NULL,
            prompt_version INTEGER NOT NULL,
            case_index INTEGER NOT NULL,
            score REAL NOT NULL,
            latency_ms REAL NOT NULL,
            spend_inr REAL NOT NULL,
            output_text TEXT,
            error TEXT
        );
        CREATE TABLE IF NOT EXISTS orders (
            order_id TEXT PRIMARY KEY,
            customer_id TEXT NOT NULL,
            status TEXT NOT NULL,
            amount_inr REAL NOT NULL,
            delivered_at TEXT,
            return_window_days INTEGER NOT NULL DEFAULT 7,
            item_name TEXT NOT NULL
        );
        """)
        trace_columns = {row["name"] for row in db.execute("PRAGMA table_info(traces)").fetchall()}
        if "gateway_overhead_ms" not in trace_columns:
            db.execute("ALTER TABLE traces ADD COLUMN gateway_overhead_ms REAL NOT NULL DEFAULT 0")
        db.execute("""INSERT OR IGNORE INTO orders
            (order_id, customer_id, status, amount_inr, delivered_at, return_window_days, item_name)
            VALUES
            ('ORD-1001','CUST-100','delivered',799,'2026-12-20',7,'Wireless mouse'),
            ('ORD-1002','CUST-100','shipped',1299,NULL,7,'Keyboard'),
            ('ORD-1003','CUST-200','delivered',2499,'2026-12-10',7,'Headphones')
        """)


def seed_environment_teams():
    import os
    from app.security import hash_key
    raw = os.getenv("TOMATO_TEAM_KEYS", "")
    for entry in raw.split(","):
        if ":" not in entry:
            continue
        team_id, api_key = entry.strip().split(":", 1)
        if not team_id or not api_key or "replace" in api_key.lower():
            continue
        with transaction() as db:
            db.execute("""INSERT OR IGNORE INTO teams
                (team_id, rpm, budget_inr, token_budget)
                VALUES (?, ?, ?, ?)""",
                (team_id, DEFAULT_RPM, DEFAULT_BUDGET_INR, DEFAULT_TOKEN_BUDGET))
            db.execute("INSERT OR IGNORE INTO api_keys(key_hash, team_id) VALUES (?, ?)",
                       (hash_key(api_key), team_id))
