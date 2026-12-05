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

    async def reschedule(self, rid: int, when: datetime):
        await self.pool.execute("UPDATE reminders SET remind_at = $2 WHERE id = $1", rid, when)
