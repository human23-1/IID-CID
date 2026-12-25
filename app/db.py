"""SQLite persistence.

Privacy by design:
  * The IID is NEVER stored. Only a keyed HMAC hash (for dedup/stats) and a masked form.
  * The confirmation ID returned by a provider is NEVER stored.
  * Only minimal Telegram profile data (id, username, first name) is kept.

All public methods are async and run the blocking sqlite3 calls in a worker thread
behind a lock, so the database is safe for concurrent handlers.
"""

from __future__ import annotations

import asyncio
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    telegram_id    INTEGER PRIMARY KEY,
    username       TEXT,
    first_name     TEXT,
    language_code  TEXT,
    is_admin       INTEGER NOT NULL DEFAULT 0,
    is_blocked     INTEGER NOT NULL DEFAULT 0,
    blocked_reason TEXT,
    created_at     TEXT NOT NULL,
    last_seen_at   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS requests (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id       INTEGER NOT NULL REFERENCES users(telegram_id),
    iid_hash      TEXT NOT NULL,
    iid_masked    TEXT NOT NULL,
    source        TEXT NOT NULL,             -- text | image
    status        TEXT NOT NULL,             -- processing | success | rejected | failed | unavailable
    provider      TEXT NOT NULL,
    environment   TEXT NOT NULL,             -- demo | production
    simulated     INTEGER NOT NULL DEFAULT 0,
    error_code    TEXT,
    duration_ms   INTEGER,
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_requests_user ON requests(user_id, created_at);
CREATE INDEX IF NOT EXISTS idx_requests_status ON requests(status);

CREATE TABLE IF NOT EXISTS errors (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER,
    request_id  INTEGER,
    error_code  TEXT NOT NULL,
    message     TEXT,
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS settings (
    key    TEXT PRIMARY KEY,
    value  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS admin_actions (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    admin_id    INTEGER NOT NULL,
    action      TEXT NOT NULL,
    target      TEXT,
    created_at  TEXT NOT NULL
);
"""

TERMINAL_STATUSES = ("success", "rejected", "failed", "unavailable")


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Database:
    def __init__(self, path: str):
        self.path = path
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        with self._lock:
            if path != ":memory:":
                self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA foreign_keys=ON")
            self._conn.executescript(SCHEMA)
            self._conn.execute(
                "INSERT OR IGNORE INTO settings(key, value) VALUES ('schema_version', ?)", (str(SCHEMA_VERSION),)
            )
            # Requests left 'processing' by a crash/restart are marked failed.
            self._conn.execute(
                "UPDATE requests SET status='failed', error_code='interrupted', updated_at=? WHERE status='processing'",
                (utcnow(),),
            )

    # ------------------------------------------------------------------ helpers
    def _run(self, sql: str, params: tuple = ()) -> sqlite3.Cursor:
        with self._lock:
            return self._conn.execute(sql, params)

    def _fetchall(self, sql: str, params: tuple = ()) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(r) for r in self._conn.execute(sql, params).fetchall()]

    def _fetchone(self, sql: str, params: tuple = ()) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(sql, params).fetchone()
            return dict(row) if row else None

    async def _a(self, fn, *args):
        return await asyncio.to_thread(fn, *args)

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # -------------------------------------------------------------------- users
    def _upsert_user(self, telegram_id: int, username: str | None, first_name: str | None,
                     language_code: str | None, is_admin: bool) -> dict:
        now = utcnow()
        self._run(
            """
            INSERT INTO users(telegram_id, username, first_name, language_code, is_admin, created_at, last_seen_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(telegram_id) DO UPDATE SET
                username=excluded.username, first_name=excluded.first_name,
                language_code=excluded.language_code, is_admin=excluded.is_admin,
                last_seen_at=excluded.last_seen_at
            """,
            (telegram_id, username, (first_name or "")[:64], language_code, int(is_admin), now, now),
        )
        return self._fetchone("SELECT * FROM users WHERE telegram_id=?", (telegram_id,))

    async def upsert_user(self, telegram_id: int, username: str | None = None, first_name: str | None = None,
                          language_code: str | None = None, is_admin: bool = False) -> dict:
        return await self._a(self._upsert_user, telegram_id, username, first_name, language_code, is_admin)

    async def get_user(self, telegram_id: int) -> dict | None:
        return await self._a(self._fetchone, "SELECT * FROM users WHERE telegram_id=?", (telegram_id,))

    async def find_user_by_username(self, username: str) -> dict | None:
        return await self._a(self._fetchone, "SELECT * FROM users WHERE lower(username)=lower(?)",
                             (username.lstrip("@"),))

    async def set_blocked(self, telegram_id: int, blocked: bool, reason: str | None = None) -> bool:
        def op():
            # Allow blocking a user who never talked to the bot yet.
            now = utcnow()
            self._run(
                "INSERT OR IGNORE INTO users(telegram_id, created_at, last_seen_at) VALUES (?, ?, ?)",
                (telegram_id, now, now),
            )
            cur = self._run(
                "UPDATE users SET is_blocked=?, blocked_reason=? WHERE telegram_id=?",
                (int(blocked), reason if blocked else None, telegram_id),
            )
            return cur.rowcount > 0
        return await self._a(op)

    async def is_blocked(self, telegram_id: int) -> bool:
        row = await self._a(self._fetchone, "SELECT is_blocked FROM users WHERE telegram_id=?", (telegram_id,))
        return bool(row and row["is_blocked"])

    async def list_users(self, limit: int = 20, offset: int = 0) -> list[dict]:
        return await self._a(
            self._fetchall,
            """
            SELECT u.*, (SELECT COUNT(*) FROM requests r WHERE r.user_id=u.telegram_id) AS request_count
            FROM users u ORDER BY u.last_seen_at DESC LIMIT ? OFFSET ?
            """,
            (limit, offset),
        )

    async def count_users(self) -> int:
        row = await self._a(self._fetchone, "SELECT COUNT(*) AS n FROM users", ())
        return row["n"]

    # ----------------------------------------------------------------- requests
    async def create_request(self, user_id: int, iid_hash: str, iid_masked: str, source: str,
                             provider: str, environment: str, simulated: bool) -> int:
        def op():
            now = utcnow()
            cur = self._run(
                """
                INSERT INTO requests(user_id, iid_hash, iid_masked, source, status, provider, environment,
                                     simulated, created_at, updated_at)
                VALUES (?, ?, ?, ?, 'processing', ?, ?, ?, ?, ?)
                """,
                (user_id, iid_hash, iid_masked, source, provider, environment, int(simulated), now, now),
            )
            return cur.lastrowid
        return await self._a(op)

    async def finish_request(self, request_id: int, status: str, error_code: str | None = None,
                             duration_ms: int | None = None, simulated: bool | None = None) -> None:
        if status not in TERMINAL_STATUSES:
            raise ValueError(f"status inválido: {status}")
        await self._a(
            self._run,
            "UPDATE requests SET status=?, error_code=?, duration_ms=?, updated_at=?, "
            "simulated=COALESCE(?, simulated) WHERE id=?",
            (status, error_code, duration_ms, utcnow(), None if simulated is None else int(simulated), request_id),
        )

    async def get_request(self, request_id: int) -> dict | None:
        return await self._a(self._fetchone, "SELECT * FROM requests WHERE id=?", (request_id,))

    async def user_history(self, user_id: int, limit: int = 5) -> list[dict]:
        return await self._a(
            self._fetchall,
            "SELECT * FROM requests WHERE user_id=? ORDER BY id DESC LIMIT ?",
            (user_id, limit),
        )

    async def user_counts(self, user_id: int) -> dict[str, int]:
        rows = await self._a(
            self._fetchall, "SELECT status, COUNT(*) AS n FROM requests WHERE user_id=? GROUP BY status", (user_id,)
        )
        return {r["status"]: r["n"] for r in rows}

    # ------------------------------------------------------------------- errors
    async def log_error(self, error_code: str, message: str = "", user_id: int | None = None,
                        request_id: int | None = None) -> None:
        await self._a(
            self._run,
            "INSERT INTO errors(user_id, request_id, error_code, message, created_at) VALUES (?, ?, ?, ?, ?)",
            (user_id, request_id, error_code, (message or "")[:500], utcnow()),
        )

    async def count_errors(self) -> int:
        row = await self._a(self._fetchone, "SELECT COUNT(*) AS n FROM errors", ())
        return row["n"]

    # ----------------------------------------------------------------- settings
    async def get_setting(self, key: str, default: str | None = None) -> str | None:
        row = await self._a(self._fetchone, "SELECT value FROM settings WHERE key=?", (key,))
        return row["value"] if row else default

    async def set_setting(self, key: str, value: str) -> None:
        await self._a(
            self._run,
            "INSERT INTO settings(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )

    async def is_maintenance(self) -> bool:
        return (await self.get_setting("maintenance", "0")) == "1"

    async def set_maintenance(self, enabled: bool) -> None:
        await self.set_setting("maintenance", "1" if enabled else "0")

    # -------------------------------------------------------------------- admin
    async def log_admin_action(self, admin_id: int, action: str, target: str | None = None) -> None:
        await self._a(
            self._run,
            "INSERT INTO admin_actions(admin_id, action, target, created_at) VALUES (?, ?, ?, ?)",
            (admin_id, action, target, utcnow()),
        )

    # -------------------------------------------------------------------- stats
    async def stats(self) -> dict[str, Any]:
        def op():
            out: dict[str, Any] = {}
            out["users"] = self._fetchone("SELECT COUNT(*) AS n FROM users")["n"]
            out["blocked_users"] = self._fetchone("SELECT COUNT(*) AS n FROM users WHERE is_blocked=1")["n"]
            out["total_requests"] = self._fetchone("SELECT COUNT(*) AS n FROM requests")["n"]
            out["by_status"] = {
                r["status"]: r["n"]
                for r in self._fetchall("SELECT status, COUNT(*) AS n FROM requests GROUP BY status")
            }
            out["demo"] = {
                r["status"]: r["n"]
                for r in self._fetchall(
                    "SELECT status, COUNT(*) AS n FROM requests WHERE simulated=1 GROUP BY status"
                )
            }
            out["by_source"] = {
                r["source"]: r["n"]
                for r in self._fetchall("SELECT source, COUNT(*) AS n FROM requests GROUP BY source")
            }
            today = datetime.now(timezone.utc).date().isoformat()
            out["requests_today"] = self._fetchone(
                "SELECT COUNT(*) AS n FROM requests WHERE substr(created_at, 1, 10)=?", (today,)
            )["n"]
            out["errors"] = self._fetchone("SELECT COUNT(*) AS n FROM errors")["n"]
            return out
        return await self._a(op)
