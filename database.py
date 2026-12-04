"""Harborlight database adapter and versioned schema bootstrap.

SQLite remains the zero-configuration local/test backend. Set DATABASE_URL to
PostgreSQL for persistent multi-worker deployments.
"""
from __future__ import annotations

import os
import re
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterable

DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
IS_POSTGRES = DATABASE_URL.startswith(("postgres://", "postgresql://"))
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = "postgresql://" + DATABASE_URL[len("postgres://"):]

TABLES = (
    "requests", "inventory", "movements", "people", "shifts",
    "donors", "messages", "users", "sessions", "audit_log",
    "resource_reservations", "deliveries", "request_events",
)
SQLITE_SCHEMA = """
CREATE TABLE IF NOT EXISTS requests(id INTEGER PRIMARY KEY,ref TEXT UNIQUE,name TEXT NOT NULL,phone TEXT DEFAULT '',email TEXT DEFAULT '',household INTEGER DEFAULT 1,need TEXT NOT NULL,urgency TEXT DEFAULT 'Standard',notes TEXT DEFAULT '',status TEXT DEFAULT 'New',assigned_to TEXT DEFAULT '',created_at TEXT,updated_at TEXT,follow_up TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS inventory(id INTEGER PRIMARY KEY,name TEXT NOT NULL,category TEXT NOT NULL,quantity INTEGER NOT NULL DEFAULT 0,unit TEXT DEFAULT 'items',reorder_at INTEGER DEFAULT 10,location TEXT DEFAULT 'Pantry',updated_at TEXT);
CREATE TABLE IF NOT EXISTS movements(id INTEGER PRIMARY KEY,item_id INTEGER,delta INTEGER,reason TEXT,note TEXT DEFAULT '',created_at TEXT,FOREIGN KEY(item_id) REFERENCES inventory(id));
CREATE TABLE IF NOT EXISTS people(id INTEGER PRIMARY KEY,name TEXT NOT NULL,role TEXT NOT NULL,email TEXT DEFAULT '',phone TEXT DEFAULT '',availability TEXT DEFAULT '',status TEXT DEFAULT 'Active',skills TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS shifts(id INTEGER PRIMARY KEY,person_id INTEGER,title TEXT,shift_date TEXT,start_time TEXT,end_time TEXT,location TEXT,status TEXT DEFAULT 'Scheduled',FOREIGN KEY(person_id) REFERENCES people(id));
CREATE TABLE IF NOT EXISTS donors(id INTEGER PRIMARY KEY,name TEXT,donor_type TEXT DEFAULT 'Individual',email TEXT DEFAULT '',phone TEXT DEFAULT '',contribution TEXT DEFAULT '',amount REAL DEFAULT 0,last_gift TEXT DEFAULT '',notes TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY,kind TEXT,recipient TEXT,subject TEXT,body TEXT,status TEXT DEFAULT 'Draft',created_at TEXT,approved_by TEXT,approved_at TEXT);
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY,email TEXT UNIQUE,password_hash TEXT,role TEXT DEFAULT 'admin',active INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS sessions(token_hash TEXT PRIMARY KEY,user_id INTEGER,expires REAL,csrf TEXT,FOREIGN KEY(user_id) REFERENCES users(id));
CREATE TABLE IF NOT EXISTS audit_log(id INTEGER PRIMARY KEY,user_id INTEGER,action TEXT,detail TEXT,created_at TEXT);
CREATE TABLE IF NOT EXISTS resource_reservations(id INTEGER PRIMARY KEY,request_id INTEGER NOT NULL,inventory_item_id INTEGER NOT NULL,quantity INTEGER NOT NULL CHECK(quantity>0),status TEXT NOT NULL DEFAULT 'Reserved',reserved_by TEXT DEFAULT '',created_at TEXT,released_at TEXT,FOREIGN KEY(request_id) REFERENCES requests(id),FOREIGN KEY(inventory_item_id) REFERENCES inventory(id));
CREATE TABLE IF NOT EXISTS deliveries(id INTEGER PRIMARY KEY,request_id INTEGER NOT NULL,assigned_person_id INTEGER,scheduled_date TEXT NOT NULL,start_time TEXT NOT NULL,end_time TEXT NOT NULL,location TEXT DEFAULT '',status TEXT NOT NULL DEFAULT 'Scheduled',outcome TEXT DEFAULT '',created_at TEXT,updated_at TEXT,FOREIGN KEY(request_id) REFERENCES requests(id),FOREIGN KEY(assigned_person_id) REFERENCES people(id));
CREATE TABLE IF NOT EXISTS request_events(id INTEGER PRIMARY KEY,request_id INTEGER NOT NULL,event_type TEXT NOT NULL,detail TEXT DEFAULT '',actor TEXT DEFAULT '',created_at TEXT,FOREIGN KEY(request_id) REFERENCES requests(id));
CREATE INDEX IF NOT EXISTS idx_reservations_item_status ON resource_reservations(inventory_item_id,status);
CREATE INDEX IF NOT EXISTS idx_reservations_request ON resource_reservations(request_id,status);
CREATE INDEX IF NOT EXISTS idx_deliveries_assignee_schedule ON deliveries(assigned_person_id,scheduled_date,status);
CREATE INDEX IF NOT EXISTS idx_request_events_request ON request_events(request_id,id);
"""
POSTGRES_SCHEMA = """
CREATE TABLE IF NOT EXISTS requests(id BIGSERIAL PRIMARY KEY,ref TEXT UNIQUE,name TEXT NOT NULL,phone TEXT DEFAULT '',email TEXT DEFAULT '',household INTEGER DEFAULT 1,need TEXT NOT NULL,urgency TEXT DEFAULT 'Standard',notes TEXT DEFAULT '',status TEXT DEFAULT 'New',assigned_to TEXT DEFAULT '',created_at TEXT,updated_at TEXT,follow_up TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS inventory(id BIGSERIAL PRIMARY KEY,name TEXT NOT NULL,category TEXT NOT NULL,quantity INTEGER NOT NULL DEFAULT 0,unit TEXT DEFAULT 'items',reorder_at INTEGER DEFAULT 10,location TEXT DEFAULT 'Pantry',updated_at TEXT);
CREATE TABLE IF NOT EXISTS movements(id BIGSERIAL PRIMARY KEY,item_id BIGINT,delta INTEGER,reason TEXT,note TEXT DEFAULT '',created_at TEXT,FOREIGN KEY(item_id) REFERENCES inventory(id));
CREATE TABLE IF NOT EXISTS people(id BIGSERIAL PRIMARY KEY,name TEXT NOT NULL,role TEXT NOT NULL,email TEXT DEFAULT '',phone TEXT DEFAULT '',availability TEXT DEFAULT '',status TEXT DEFAULT 'Active',skills TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS shifts(id BIGSERIAL PRIMARY KEY,person_id BIGINT,title TEXT,shift_date TEXT,start_time TEXT,end_time TEXT,location TEXT,status TEXT DEFAULT 'Scheduled',FOREIGN KEY(person_id) REFERENCES people(id));
CREATE TABLE IF NOT EXISTS donors(id BIGSERIAL PRIMARY KEY,name TEXT,donor_type TEXT DEFAULT 'Individual',email TEXT DEFAULT '',phone TEXT DEFAULT '',contribution TEXT DEFAULT '',amount DOUBLE PRECISION DEFAULT 0,last_gift TEXT DEFAULT '',notes TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS messages(id BIGSERIAL PRIMARY KEY,kind TEXT,recipient TEXT,subject TEXT,body TEXT,status TEXT DEFAULT 'Draft',created_at TEXT,approved_by TEXT,approved_at TEXT);
CREATE TABLE IF NOT EXISTS users(id BIGSERIAL PRIMARY KEY,email TEXT UNIQUE,password_hash TEXT,role TEXT DEFAULT 'admin',active INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS sessions(token_hash TEXT PRIMARY KEY,user_id BIGINT,expires DOUBLE PRECISION,csrf TEXT,FOREIGN KEY(user_id) REFERENCES users(id));
CREATE TABLE IF NOT EXISTS audit_log(id BIGSERIAL PRIMARY KEY,user_id BIGINT,action TEXT,detail TEXT,created_at TEXT);
"""

class ConnectionAdapter:
    def __init__(self, raw: Any, postgres: bool):
        self.raw, self.postgres = raw, postgres

    def execute(self, sql: str, args: Iterable[Any] = ()):
        if self.postgres:
            sql = sql.replace("BEGIN IMMEDIATE", "BEGIN")
            sql = sql.replace("?", "%s")
        return self.raw.execute(sql, tuple(args))

    def executemany(self, sql: str, rows):
        if self.postgres:
            sql = sql.replace("?", "%s")
            cursor = self.raw.cursor()
            cursor.executemany(sql, rows)
            return cursor
        return self.raw.executemany(sql, rows)

    def commit(self): return self.raw.commit()
    def rollback(self): return self.raw.rollback()
    def close(self): return self.raw.close()
    def __enter__(self):
        self.raw.__enter__()
        return self
    def __exit__(self, exc_type, exc, tb):
        return self.raw.__exit__(exc_type, exc, tb)

@contextmanager
def connect():
    if IS_POSTGRES:
        import psycopg
        from psycopg.rows import dict_row
        raw = psycopg.connect(DATABASE_URL, connect_timeout=10, row_factory=dict_row)
    else:
        path = os.getenv("DATABASE_PATH", "./harborlight.db")
        raw = sqlite3.connect(path, timeout=15)
        raw.row_factory = sqlite3.Row
        raw.execute("PRAGMA foreign_keys=ON")
        raw.execute("PRAGMA busy_timeout=15000")
    adapter = ConnectionAdapter(raw, IS_POSTGRES)
    try:
        yield adapter
        raw.commit()
    except Exception:
        raw.rollback()
        raise
    finally:
        raw.close()

def query(sql: str, args=()):
    with connect() as c:
        return [dict(row) for row in c.execute(sql, args).fetchall()]

def one(sql: str, args=()):
    with connect() as c:
        row = c.execute(sql, args).fetchone()
        return dict(row) if row else None

def run(sql: str, args=()):
    with connect() as c:
        if IS_POSTGRES and re.match(r"\s*INSERT\s+INTO\s+(requests|inventory|movements|people|shifts|donors|messages|users|audit_log|resource_reservations|deliveries|request_events)\b", sql, re.I):
            cursor = c.execute(sql.rstrip().rstrip(";") + " RETURNING id", args)
            row = cursor.fetchone()
            return row["id"] if row else None
        cursor = c.execute(sql, args)
        return getattr(cursor, "lastrowid", None)

def init():
    from datetime import datetime, timezone
    with connect() as c:
        c.execute("CREATE TABLE IF NOT EXISTS schema_migrations (version TEXT PRIMARY KEY, applied_at TEXT NOT NULL)")
        if IS_POSTGRES:
            migration_dir = Path(__file__).resolve().parent / "migrations"
            for migration in sorted(migration_dir.glob("[0-9][0-9][0-9]_*.sql")):
                version = migration.stem
                applied = c.execute("SELECT version FROM schema_migrations WHERE version=?", (version,)).fetchone()
                if applied:
                    continue
                sql_text = re.sub(r"(?m)^\\s*--.*$", "", migration.read_text(encoding="utf-8"))
                for statement in sql_text.split(";"):
                    if statement.strip():
                        c.execute(statement)
                c.execute("INSERT INTO schema_migrations(version, applied_at) VALUES(?, ?)",
                          (version, datetime.now(timezone.utc).isoformat()))
        else:
            for statement in SQLITE_SCHEMA.split(";"):
                if statement.strip():
                    c.execute(statement)
            c.execute("INSERT INTO schema_migrations(version, applied_at) VALUES(?, ?) ON CONFLICT(version) DO NOTHING",
                      ("001_initial_schema", datetime.now(timezone.utc).isoformat()))

if IS_POSTGRES:
    import psycopg
    DB_INTEGRITY_ERRORS = (psycopg.IntegrityError,)
else:
    DB_INTEGRITY_ERRORS = (sqlite3.IntegrityError,)
