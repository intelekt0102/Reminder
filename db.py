"""PostgreSQL (Railway) bilan ishlash."""
from __future__ import annotations

from datetime import datetime

import asyncpg

SCHEMA = """
CREATE TABLE IF NOT EXISTS reminders (
    id          BIGSERIAL PRIMARY KEY,
    chat_id     BIGINT      NOT NULL,
    text        TEXT        NOT NULL,
    remind_at   TIMESTAMPTZ NOT NULL,
    repeat      TEXT,                       -- NULL | daily | weekly | monthly | yearly
    sent        BOOLEAN     NOT NULL DEFAULT FALSE,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
ALTER TABLE reminders ADD COLUMN IF NOT EXISTS grp BIGINT;   -- bitta xabardan yaratilganlar guruhi
CREATE INDEX IF NOT EXISTS reminders_due_idx ON reminders (remind_at) WHERE NOT sent;
CREATE INDEX IF NOT EXISTS reminders_chat_idx ON reminders (chat_id) WHERE NOT sent;

CREATE TABLE IF NOT EXISTS users (
    user_id     BIGINT PRIMARY KEY,
    full_name   TEXT        NOT NULL DEFAULT '',
    username    TEXT,
    status      TEXT        NOT NULL,           -- pending | approved | rejected | blocked
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    decided_at  TIMESTAMPTZ,
    decided_by  BIGINT
);
"""


class DB:
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool

    @classmethod
    async def connect(cls, dsn: str) -> "DB":
        pool = await asyncpg.create_pool(dsn, min_size=1, max_size=5)
        async with pool.acquire() as conn:
            await conn.execute(SCHEMA)
        return cls(pool)

    async def close(self):
        await self.pool.close()

    async def add(self, chat_id: int, text: str, when: datetime, repeat: str | None) -> int:
        return await self.pool.fetchval(
            "INSERT INTO reminders (chat_id, text, remind_at, repeat) VALUES ($1, $2, $3, $4) RETURNING id",
            chat_id, text, when, repeat,
        )

    async def add_many(self, chat_id: int, text: str, whens: list[datetime], repeat: str | None) -> int:
        """Bir nechta eslatmani bitta guruh qilib saqlaydi. Guruh raqamini qaytaradi."""
        async with self.pool.acquire() as conn, conn.transaction():
            grp = None
            for when in whens:
                rid = await conn.fetchval(
                    "INSERT INTO reminders (chat_id, text, remind_at, repeat, grp) "
                    "VALUES ($1, $2, $3, $4, $5) RETURNING id",
                    chat_id, text, when, repeat, grp)
                if grp is None:
                    grp = rid
                    await conn.execute("UPDATE reminders SET grp = $1 WHERE id = $1", grp)
            return grp

    async def delete_group(self, grp: int, chat_id: int) -> int:
        res = await self.pool.execute(
            "DELETE FROM reminders WHERE grp = $1 AND chat_id = $2 AND NOT sent", grp, chat_id)
        return int(res.split()[-1])

    async def get(self, rid: int, chat_id: int):
        return await self.pool.fetchrow(
            "SELECT * FROM reminders WHERE id = $1 AND chat_id = $2", rid, chat_id)

    async def upcoming(self, chat_id: int, limit: int = 30):
        return await self.pool.fetch(
            "SELECT id, text, remind_at, repeat FROM reminders "
            "WHERE chat_id = $1 AND NOT sent ORDER BY remind_at LIMIT $2",
            chat_id, limit,
        )

    async def delete(self, rid: int, chat_id: int) -> bool:
        res = await self.pool.execute(
            "DELETE FROM reminders WHERE id = $1 AND chat_id = $2", rid, chat_id)
        return res.endswith(" 1")

    async def due(self, limit: int = 50):
        return await self.pool.fetch(
            "SELECT id, chat_id, text, remind_at, repeat FROM reminders "
            "WHERE NOT sent AND remind_at <= now() ORDER BY remind_at LIMIT $1",
            limit,
        )

    async def mark_sent(self, rid: int):
        await self.pool.execute("UPDATE reminders SET sent = TRUE WHERE id = $1", rid)

    async def delete_sent(self, rid: int, chat_id: int) -> bool:
        """Yuborilgan bir martalik eslatmani o'chiradi ("✅ Bajarildi" bosilganda)."""
        res = await self.pool.execute(
            "DELETE FROM reminders WHERE id = $1 AND chat_id = $2 AND sent", rid, chat_id)
        return res.endswith(" 1")

    async def cleanup(self, days: int = 2) -> int:
        """Yuborilganiga `days` kundan oshgan eslatmalarni o'chiradi."""
        res = await self.pool.execute(
            "DELETE FROM reminders WHERE sent AND remind_at < now() - make_interval(days => $1)", days)
        return int(res.split()[-1])

    async def reschedule(self, rid: int, when: datetime):
        await self.pool.execute("UPDATE reminders SET remind_at = $2 WHERE id = $1", rid, when)

    # ---------------- Foydalanuvchilar (admin tasdig'i) ----------------
    async def get_user(self, user_id: int):
        return await self.pool.fetchrow("SELECT * FROM users WHERE user_id = $1", user_id)

    async def create_pending(self, user_id: int, full_name: str, username: str | None) -> bool:
        """Yangi so'rov yaratadi. Foydalanuvchi allaqachon bo'lsa False qaytaradi."""
        res = await self.pool.execute(
            "INSERT INTO users (user_id, full_name, username, status) VALUES ($1, $2, $3, 'pending') "
            "ON CONFLICT (user_id) DO NOTHING", user_id, full_name, username)
        return res.endswith(" 1")

    async def set_status(self, user_id: int, status: str, admin_id: int | None,
                         only_if: tuple[str, ...] | None = None) -> bool:
        """Holatni o'zgartiradi. only_if berilsa, faqat joriy holat shulardan biri bo'lsa."""
        if only_if:
            res = await self.pool.execute(
                "UPDATE users SET status = $2, decided_at = now(), decided_by = $3 "
                "WHERE user_id = $1 AND status = ANY($4::text[])", user_id, status, admin_id, list(only_if))
        else:
            res = await self.pool.execute(
                "UPDATE users SET status = $2, decided_at = now(), decided_by = $3 WHERE user_id = $1",
                user_id, status, admin_id)
        return res.endswith(" 1")

    async def ensure_approved(self, user_ids: list[int]):
        """Ro'yxatdagilarni tasdiqlangan qiladi (ALLOWED_USERS va eski foydalanuvchilar uchun)."""
        for uid in user_ids:
            await self.pool.execute(
                "INSERT INTO users (user_id, status, decided_at) VALUES ($1, 'approved', now()) "
                "ON CONFLICT (user_id) DO UPDATE SET status = 'approved' WHERE users.status = 'pending'", uid)

    async def list_users(self, limit: int = 60):
        return await self.pool.fetch(
            "SELECT * FROM users ORDER BY CASE status WHEN 'pending' THEN 0 WHEN 'approved' THEN 1 ELSE 2 END, "
            "created_at LIMIT $1", limit)

    async def chats_with_reminders(self) -> list[int]:
        rows = await self.pool.fetch("SELECT DISTINCT chat_id FROM reminders")
        return [r["chat_id"] for r in rows]

    async def delete_user_reminders(self, chat_id: int) -> int:
        res = await self.pool.execute("DELETE FROM reminders WHERE chat_id = $1", chat_id)
        return int(res.split()[-1])

    async def update_profile(self, user_id: int, full_name: str, username: str | None):
        await self.pool.execute("UPDATE users SET full_name = $2, username = $3 WHERE user_id = $1",
                                user_id, full_name, username)

    async def register(self, user_id: int, full_name: str, username: str | None) -> bool:
        """Yangi foydalanuvchini darhol ruxsat bilan yozadi. Yangi bo'lsa True."""
        res = await self.pool.execute(
            "INSERT INTO users (user_id, full_name, username, status) VALUES ($1, $2, $3, 'approved') "
            "ON CONFLICT (user_id) DO NOTHING", user_id, full_name, username)
        return res.endswith(" 1")

    async def open_pending(self):
        """Tasdiq kutayotganlarni ruxsat berilganga o'tkazadi (endi tasdiq shart emas)."""
        await self.pool.execute("UPDATE users SET status = 'approved' WHERE status = 'pending'")

    async def users_page(self, offset: int, limit: int):
        return await self.pool.fetch(
            "SELECT * FROM users ORDER BY created_at, user_id OFFSET $1 LIMIT $2", offset, limit)

    async def users_count(self) -> tuple[int, int]:
        row = await self.pool.fetchrow(
            "SELECT count(*) FILTER (WHERE status = 'approved') AS active, "
            "count(*) FILTER (WHERE status <> 'approved') AS blocked FROM users")
        return row["active"], row["blocked"]

    async def active_user_ids(self) -> list[int]:
        rows = await self.pool.fetch("SELECT user_id FROM users WHERE status = 'approved'")
        return [r["user_id"] for r in rows]

    async def count_active(self, chat_id: int) -> int:
        return await self.pool.fetchval(
            "SELECT count(*) FROM reminders WHERE chat_id = $1 AND NOT sent", chat_id)

    async def stats(self) -> dict:
        row = await self.pool.fetchrow(
            "SELECT (SELECT count(*) FROM reminders WHERE NOT sent) AS active, "
            "(SELECT count(*) FROM reminders) AS total, "
            "(SELECT count(*) FROM users WHERE status = 'approved') AS users, "
            "pg_database_size(current_database()) AS size")
        return dict(row)
