from __future__ import annotations

import sqlite3
from datetime import timedelta
from pathlib import Path
from typing import Any, Iterable

import aiosqlite

from app.utils.time import from_iso, to_iso, utc_now

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    user_id INTEGER PRIMARY KEY,
    username TEXT,
    first_name TEXT,
    subscription_until TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS accounts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id INTEGER NOT NULL DEFAULT 0,
    phone TEXT NOT NULL,
    session_name TEXT NOT NULL UNIQUE,
    tg_user_id INTEGER,
    username TEXT,
    first_name TEXT,
    status TEXT NOT NULL DEFAULT 'active',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS groups (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    chat_id INTEGER NOT NULL,
    title TEXT NOT NULL,
    username TEXT,
    access_hash INTEGER,
    peer_type TEXT NOT NULL DEFAULT 'channel',
    created_at TEXT NOT NULL,
    UNIQUE(account_id, chat_id)
);

CREATE TABLE IF NOT EXISTS templates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    text TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS account_settings (
    account_id INTEGER PRIMARY KEY REFERENCES accounts(id) ON DELETE CASCADE,
    cooldown_min INTEGER NOT NULL DEFAULT 30,
    cooldown_max INTEGER NOT NULL DEFAULT 90,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS broadcasts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    status TEXT NOT NULL,
    total INTEGER NOT NULL DEFAULT 0,
    sent INTEGER NOT NULL DEFAULT 0,
    failed INTEGER NOT NULL DEFAULT 0,
    started_at TEXT NOT NULL,
    finished_at TEXT
);

CREATE TABLE IF NOT EXISTS broadcast_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    broadcast_id INTEGER NOT NULL REFERENCES broadcasts(id) ON DELETE CASCADE,
    account_id INTEGER NOT NULL,
    group_id INTEGER,
    group_title TEXT,
    status TEXT NOT NULL,
    error TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS payments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    charge_id TEXT NOT NULL UNIQUE,
    user_id INTEGER NOT NULL,
    days INTEGER NOT NULL,
    stars INTEGER NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS bot_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


class Database:
    def __init__(self, path: Path, default_timezone: str = "Europe/Moscow") -> None:
        self.path = path
        self.default_timezone = default_timezone
        self._conn: aiosqlite.Connection | None = None

    @property
    def conn(self) -> aiosqlite.Connection:
        if self._conn is None:
            raise RuntimeError("База данных ещё не подключена.")
        return self._conn

    async def connect(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = await aiosqlite.connect(self.path)
        self._conn.row_factory = aiosqlite.Row
        await self._conn.execute("PRAGMA journal_mode=WAL")
        await self._conn.execute("PRAGMA foreign_keys=ON")
        await self._conn.execute("PRAGMA busy_timeout=5000")
        await self._conn.executescript(SCHEMA)
        await self._migrate()
        await self._conn.execute(
            "INSERT OR IGNORE INTO bot_settings(key, value) VALUES (?, ?)",
            ("timezone", self.default_timezone),
        )
        await self._conn.execute(
            "INSERT OR IGNORE INTO bot_settings(key, value) VALUES (?, ?)",
            ("default_cooldown_min", "30"),
        )
        await self._conn.execute(
            "INSERT OR IGNORE INTO bot_settings(key, value) VALUES (?, ?)",
            ("default_cooldown_max", "90"),
        )
        await self._conn.commit()

    async def _migrate(self) -> None:
        cursor = await self.conn.execute("PRAGMA table_info(accounts)")
        rows = await cursor.fetchall()
        await cursor.close()
        columns = {str(row["name"]) for row in rows}
        if "owner_id" not in columns:
            await self.conn.execute(
                "ALTER TABLE accounts ADD COLUMN owner_id INTEGER NOT NULL DEFAULT 0"
            )
        await self.conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_accounts_owner ON accounts(owner_id)"
        )
        await self.conn.commit()

    async def close(self) -> None:
        if self._conn is not None:
            await self._conn.close()
            self._conn = None

    async def _fetchone(self, sql: str, params: Iterable[Any] = ()) -> aiosqlite.Row | None:
        cursor = await self.conn.execute(sql, tuple(params))
        try:
            return await cursor.fetchone()
        finally:
            await cursor.close()

    async def _fetchall(self, sql: str, params: Iterable[Any] = ()) -> list[aiosqlite.Row]:
        cursor = await self.conn.execute(sql, tuple(params))
        try:
            return list(await cursor.fetchall())
        finally:
            await cursor.close()

    async def _execute(self, sql: str, params: Iterable[Any] = ()) -> None:
        await self.conn.execute(sql, tuple(params))
        await self.conn.commit()

    async def get_setting(self, key: str, default: str = "") -> str:
        row = await self._fetchone("SELECT value FROM bot_settings WHERE key = ?", (key,))
        return str(row["value"]) if row is not None else default

    async def set_setting(self, key: str, value: str) -> None:
        await self._execute(
            "INSERT INTO bot_settings(key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )

    async def get_timezone(self) -> str:
        return await self.get_setting("timezone", self.default_timezone)

    async def get_default_cooldown(self) -> tuple[int, int]:
        low = int(await self.get_setting("default_cooldown_min", "30"))
        high = int(await self.get_setting("default_cooldown_max", "90"))
        return min(low, high), max(low, high)

    async def upsert_user(
        self,
        user_id: int,
        username: str | None,
        first_name: str | None,
    ) -> None:
        now = to_iso(utc_now())
        await self._execute(
            "INSERT INTO users(user_id, username, first_name, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT(user_id) DO UPDATE SET "
            "username = excluded.username, first_name = excluded.first_name, "
            "updated_at = excluded.updated_at",
            (user_id, username, first_name, now, now),
        )

    async def get_user(self, user_id: int) -> aiosqlite.Row | None:
        return await self._fetchone("SELECT * FROM users WHERE user_id = ?", (user_id,))

    async def get_user_by_username(self, username: str) -> aiosqlite.Row | None:
        return await self._fetchone(
            "SELECT * FROM users WHERE LOWER(username) = LOWER(?)",
            (username.lstrip("@"),),
        )

    async def find_user(self, identifier: str) -> aiosqlite.Row | None:
        value = identifier.strip()
        if not value:
            return None
        if value.isdigit():
            return await self.get_user(int(value))
        return await self.get_user_by_username(value)

    async def ensure_user(self, user_id: int) -> aiosqlite.Row:
        user = await self.get_user(user_id)
        if user is None:
            now = to_iso(utc_now())
            await self._execute(
                "INSERT INTO users(user_id, created_at, updated_at) VALUES (?, ?, ?)",
                (user_id, now, now),
            )
            user = await self.get_user(user_id)
        if user is None:
            raise RuntimeError("Не удалось создать пользователя.")
        return user

    async def get_users(self, limit: int = 50) -> list[aiosqlite.Row]:
        return await self._fetchall(
            "SELECT * FROM users ORDER BY created_at DESC LIMIT ?", (limit,)
        )

    async def count_users(self) -> int:
        row = await self._fetchone("SELECT COUNT(*) AS c FROM users")
        return int(row["c"]) if row is not None else 0

    async def count_active_users(self, now_iso: str) -> int:
        row = await self._fetchone(
            "SELECT COUNT(*) AS c FROM users "
            "WHERE subscription_until IS NOT NULL AND subscription_until > ?",
            (now_iso,),
        )
        return int(row["c"]) if row is not None else 0

    async def add_subscription_days(self, user_id: int, days: int) -> str:
        now = utc_now()
        await self.ensure_user(user_id)
        user = await self.get_user(user_id)
        base = now
        raw = user["subscription_until"] if user is not None else None
        if raw:
            current = from_iso(str(raw))
            if current > base:
                base = current
        until = to_iso(base + timedelta(days=days))
        await self._execute(
            "UPDATE users SET subscription_until = ?, updated_at = ? WHERE user_id = ?",
            (until, to_iso(now), user_id),
        )
        return until

    async def apply_payment(
        self,
        charge_id: str,
        user_id: int,
        days: int,
        stars: int,
    ) -> bool:
        now = utc_now()
        now_iso = to_iso(now)
        await self.ensure_user(user_id)
        user = await self.get_user(user_id)
        try:
            await self.conn.execute(
                "INSERT INTO payments(charge_id, user_id, days, stars, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (charge_id, user_id, days, stars, now_iso),
            )
        except sqlite3.IntegrityError:
            await self.conn.rollback()
            return False
        base = now
        raw = user["subscription_until"] if user is not None else None
        if raw:
            current = from_iso(str(raw))
            if current > base:
                base = current
        until = to_iso(base + timedelta(days=days))
        await self.conn.execute(
            "UPDATE users SET subscription_until = ?, updated_at = ? WHERE user_id = ?",
            (until, now_iso, user_id),
        )
        await self.conn.commit()
        return True

    async def claim_orphan_accounts(self, owner_id: int) -> int:
        cursor = await self.conn.execute(
            "UPDATE accounts SET owner_id = ? WHERE owner_id = 0", (owner_id,)
        )
        await self.conn.commit()
        return cursor.rowcount

    async def add_account(
        self,
        owner_id: int,
        phone: str,
        session_name: str,
        tg_user_id: int | None,
        username: str | None,
        first_name: str | None,
    ) -> int:
        cooldown_min, cooldown_max = await self.get_default_cooldown()
        now = to_iso(utc_now())
        cursor = await self.conn.execute(
            "INSERT INTO accounts(owner_id, phone, session_name, tg_user_id, username, first_name, status, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, 'active', ?)",
            (owner_id, phone, session_name, tg_user_id, username, first_name, now),
        )
        account_id = int(cursor.lastrowid)
        await self.conn.execute(
            "INSERT INTO account_settings(account_id, cooldown_min, cooldown_max, updated_at) "
            "VALUES (?, ?, ?, ?)",
            (account_id, cooldown_min, cooldown_max, now),
        )
        await self.conn.commit()
        return account_id

    async def get_accounts(self, owner_id: int) -> list[aiosqlite.Row]:
        return await self._fetchall(
            "SELECT * FROM accounts WHERE owner_id = ? ORDER BY id", (owner_id,)
        )

    async def get_all_accounts(self) -> list[aiosqlite.Row]:
        return await self._fetchall("SELECT * FROM accounts ORDER BY id")

    async def get_account(
        self, account_id: int, owner_id: int | None = None
    ) -> aiosqlite.Row | None:
        if owner_id is None:
            return await self._fetchone(
                "SELECT * FROM accounts WHERE id = ?", (account_id,)
            )
        return await self._fetchone(
            "SELECT * FROM accounts WHERE id = ? AND owner_id = ?",
            (account_id, owner_id),
        )

    async def get_account_number(self, account_id: int, owner_id: int) -> int:
        row = await self._fetchone(
            "SELECT COUNT(*) AS n FROM accounts WHERE owner_id = ? AND id <= ?",
            (owner_id, account_id),
        )
        return int(row["n"]) if row is not None else 0

    async def count_accounts(self) -> int:
        row = await self._fetchone("SELECT COUNT(*) AS c FROM accounts")
        return int(row["c"]) if row is not None else 0

    async def update_account_status(self, account_id: int, status: str) -> None:
        await self._execute("UPDATE accounts SET status = ? WHERE id = ?", (status, account_id))

    async def update_account_profile(
        self,
        account_id: int,
        tg_user_id: int | None,
        username: str | None,
        first_name: str | None,
    ) -> None:
        await self._execute(
            "UPDATE accounts SET tg_user_id = ?, username = ?, first_name = ? WHERE id = ?",
            (tg_user_id, username, first_name, account_id),
        )

    async def delete_account(self, account_id: int, owner_id: int) -> None:
        await self._execute(
            "DELETE FROM accounts WHERE id = ? AND owner_id = ?",
            (account_id, owner_id),
        )

    async def add_group(
        self,
        account_id: int,
        chat_id: int,
        title: str,
        username: str | None,
        access_hash: int | None,
        peer_type: str,
    ) -> int:
        cursor = await self.conn.execute(
            "INSERT INTO groups(account_id, chat_id, title, username, access_hash, peer_type, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (account_id, chat_id, title, username, access_hash, peer_type, to_iso(utc_now())),
        )
        await self.conn.commit()
        return int(cursor.lastrowid)

    async def get_groups(self, account_id: int) -> list[aiosqlite.Row]:
        return await self._fetchall(
            "SELECT * FROM groups WHERE account_id = ? ORDER BY id", (account_id,)
        )

    async def get_group(self, group_id: int) -> aiosqlite.Row | None:
        return await self._fetchone("SELECT * FROM groups WHERE id = ?", (group_id,))

    async def delete_group(self, group_id: int) -> None:
        await self._execute("DELETE FROM groups WHERE id = ?", (group_id,))

    async def count_groups(self, account_id: int) -> int:
        row = await self._fetchone(
            "SELECT COUNT(*) AS c FROM groups WHERE account_id = ?", (account_id,)
        )
        return int(row["c"]) if row else 0

    async def add_template(self, account_id: int, text: str) -> int:
        cursor = await self.conn.execute(
            "INSERT INTO templates(account_id, text, created_at) VALUES (?, ?, ?)",
            (account_id, text, to_iso(utc_now())),
        )
        await self.conn.commit()
        return int(cursor.lastrowid)

    async def get_templates(self, account_id: int) -> list[aiosqlite.Row]:
        return await self._fetchall(
            "SELECT * FROM templates WHERE account_id = ? ORDER BY id", (account_id,)
        )

    async def get_template(self, template_id: int) -> aiosqlite.Row | None:
        return await self._fetchone("SELECT * FROM templates WHERE id = ?", (template_id,))

    async def update_template(self, template_id: int, text: str) -> None:
        await self._execute("UPDATE templates SET text = ? WHERE id = ?", (text, template_id))

    async def delete_template(self, template_id: int) -> None:
        await self._execute("DELETE FROM templates WHERE id = ?", (template_id,))

    async def count_templates(self, account_id: int) -> int:
        row = await self._fetchone(
            "SELECT COUNT(*) AS c FROM templates WHERE account_id = ?", (account_id,)
        )
        return int(row["c"]) if row else 0

    async def get_account_settings(self, account_id: int) -> aiosqlite.Row | None:
        return await self._fetchone(
            "SELECT * FROM account_settings WHERE account_id = ?", (account_id,)
        )

    async def update_cooldown(self, account_id: int, low: int, high: int) -> None:
        await self._execute(
            "UPDATE account_settings SET cooldown_min = ?, cooldown_max = ?, updated_at = ? "
            "WHERE account_id = ?",
            (min(low, high), max(low, high), to_iso(utc_now()), account_id),
        )

    async def create_broadcast(self, account_id: int, total: int) -> int:
        cursor = await self.conn.execute(
            "INSERT INTO broadcasts(account_id, status, total, sent, failed, started_at) "
            "VALUES (?, 'running', ?, 0, 0, ?)",
            (account_id, total, to_iso(utc_now())),
        )
        await self.conn.commit()
        return int(cursor.lastrowid)

    async def update_broadcast_progress(
        self, broadcast_id: int, sent: int, failed: int
    ) -> None:
        await self._execute(
            "UPDATE broadcasts SET sent = ?, failed = ? WHERE id = ?",
            (sent, failed, broadcast_id),
        )

    async def finish_broadcast(
        self, broadcast_id: int, status: str, sent: int, failed: int
    ) -> None:
        await self._execute(
            "UPDATE broadcasts SET status = ?, sent = ?, failed = ?, finished_at = ? WHERE id = ?",
            (status, sent, failed, to_iso(utc_now()), broadcast_id),
        )

    async def log_broadcast(
        self,
        broadcast_id: int,
        account_id: int,
        group_id: int | None,
        group_title: str | None,
        status: str,
        error: str | None,
    ) -> None:
        await self._execute(
            "INSERT INTO broadcast_logs(broadcast_id, account_id, group_id, group_title, status, error, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                broadcast_id,
                account_id,
                group_id,
                group_title,
                status,
                (error or "")[:1000] or None,
                to_iso(utc_now()),
            ),
        )

    async def get_recent_broadcasts(
        self, account_id: int, limit: int = 5
    ) -> list[aiosqlite.Row]:
        return await self._fetchall(
            "SELECT * FROM broadcasts WHERE account_id = ? ORDER BY id DESC LIMIT ?",
            (account_id, limit),
        )

    async def get_broadcast_totals(self, account_id: int) -> tuple[int, int, int]:
        row = await self._fetchone(
            "SELECT COUNT(*) AS runs, COALESCE(SUM(sent), 0) AS sent, "
            "COALESCE(SUM(failed), 0) AS failed FROM broadcasts WHERE account_id = ?",
            (account_id,),
        )
        if row is None:
            return 0, 0, 0
        return int(row["runs"]), int(row["sent"]), int(row["failed"])

    async def is_group_duplicate(self, account_id: int, chat_id: int) -> bool:
        row = await self._fetchone(
            "SELECT 1 AS x FROM groups WHERE account_id = ? AND chat_id = ?",
            (account_id, chat_id),
        )
        return row is not None

    async def safe_add_group(self, *args: Any, **kwargs: Any) -> tuple[bool, str]:
        try:
            await self.add_group(*args, **kwargs)
            return True, "Группа добавлена."
        except sqlite3.IntegrityError:
            return False, "Эта группа уже есть в списке аккаунта."
