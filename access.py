"""
Foydalanuvchilar va admin boshqaruvi.

  • Botdan hamma foydalana oladi: /start bosgan yoki yozgan odam darhol ro'yxatga olinadi.
  • Admin (ADMIN_IDS) "foydalanuvchilar" deb yozsa — ro'yxat: chiqarish 🚫 / qaytarish ♻️.
  • Admin "/broadcast matn" yozsa — tasdiqlagandan keyin xabar hammaga yuboriladi.
    Rasm/video/fayl yuborish uchun: o'sha xabarga javob (reply) qilib /broadcast yozing.

Holatlar (users jadvali): approved — foydalana oladi; blocked — chiqarilgan (bot jim turadi).
Eski versiyadagi pending -> approved, rejected -> chiqarilgan deb hisoblanadi.
"""
from __future__ import annotations

import asyncio
import html
import logging
import os
import time
from collections import deque

from aiogram import Bot, Dispatcher, F, Router
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError, TelegramRetryAfter
from aiogram.filters import Command
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message, User

from db import DB

log = logging.getLogger("reminder-bot.access")


def _ids(name: str) -> set[int]:
    return {int(x) for x in os.getenv(name, "").replace(" ", "").split(",") if x.lstrip("-").isdigit()}


ADMINS = _ids("ADMIN_IDS")
ALLOWED = _ids("ALLOWED_USERS")            # eski sozlama: bo'lsa, faqat shular (va adminlar) foydalanadi
NOTIFY_NEW = os.getenv("NOTIFY_NEW_USERS", "1") != "0"
PAGE = 20
RATE_LIMIT = int(os.getenv("RATE_LIMIT_PER_MIN", "20"))    # bir odam daqiqasiga nechta xabar yuborishi mumkin
VOLUME_GB = float(os.getenv("DB_VOLUME_GB", "5"))          # Railway Hobby: 5 GB

USERS_HEADER = "👥 Foydalanuvchilar"
router = Router()
_cache: dict[int, str | None] = {}         # user_id -> holat
_profiled: set[int] = set()
_pending_broadcast: dict[int, Message] = {}  # admin_id -> yuborilishi kutilayotgan xabar
_hits: dict[int, deque] = {}                # user_id -> oxirgi xabarlar vaqti
_warned: dict[int, float] = {}


def too_fast(user_id: int) -> bool:
    """Daqiqasiga RATE_LIMIT dan ko'p xabar yuborilsa True."""
    t = time.monotonic()
    q = _hits.setdefault(user_id, deque())
    while q and t - q[0] > 60:
        q.popleft()
    q.append(t)
    return len(q) > RATE_LIMIT


def esc(t: str | None) -> str:
    return html.escape(t or "", quote=False)


def is_admin(user_id: int | None) -> bool:
    return user_id in ADMINS


def display_name(username: str | None, full_name: str | None, user_id: int) -> str:
    """@username bo'lsa — u, bo'lmasa ism-familiya, u ham bo'lmasa ID."""
    if username:
        return f"@{esc(username)}"
    return esc(full_name) or f"ID {user_id}"


async def status_of(db: DB, user_id: int) -> str | None:
    if user_id in ADMINS:
        return "admin"
    if user_id not in _cache:
        row = await db.get_user(user_id)
        _cache[user_id] = row["status"] if row else None
    return _cache[user_id]


def _active(st: str | None) -> bool:
    return st in ("admin", "approved", "pending")


# ---------------- Middleware ----------------
async def message_gate(handler, event: Message, data):
    if event.chat.type != "private" or not event.from_user:
        return                                             # guruhlarda ishlamaydi
    u = event.from_user
    if ALLOWED and u.id not in ALLOWED and u.id not in ADMINS:
        return
    db: DB = data["db"]
    st = await status_of(db, u.id)
    if st is None:                                         # yangi foydalanuvchi — darhol ro'yxatga
        if await db.register(u.id, u.full_name, u.username):
            await notify_admins_new(u, data["bot"])
        _cache[u.id] = st = "approved"
        _profiled.add(u.id)
    if not _active(st):
        return                                             # chiqarilgan — javob yo'q
    if st != "admin" and too_fast(u.id):                   # spam himoyasi
        last = _warned.get(u.id)
        if last is None or time.monotonic() - last > 60:
            _warned[u.id] = time.monotonic()
            await event.answer("⏳ Juda tez yozyapsiz. Bir daqiqadan keyin davom eting.")
        return
    if st != "admin" and u.id not in _profiled:            # ism/username o'zgargan bo'lishi mumkin
        _profiled.add(u.id)
        await db.update_profile(u.id, u.full_name, u.username)
    return await handler(event, data)


async def callback_gate(handler, event: CallbackQuery, data):
    uid = event.from_user.id
    if event.data and event.data.startswith(("adm:", "bc:", "up:")):
        if is_admin(uid):
            return await handler(event, data)
        return await event.answer("Bu tugma faqat admin uchun")
    if ALLOWED and uid not in ALLOWED and uid not in ADMINS:
        return await event.answer()
    if _active(await status_of(data["db"], uid)):
        return await handler(event, data)
    await event.answer("Ruxsat yo'q")


async def notify_admins_new(u: User, bot: Bot):
    if not NOTIFY_NEW:
        return
    name = display_name(u.username, u.full_name, u.id)
    text = f"🆕 Yangi foydalanuvchi: <b>{name}</b>" + (f" ({esc(u.full_name)})" if u.username else "")
    kb = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="🚫 Chiqarish", callback_data=f"adm:ban:{u.id}")]])
    for admin in ADMINS:
        try:
            await bot.send_message(admin, text, reply_markup=kb)
        except (TelegramForbiddenError, TelegramBadRequest) as e:
            log.warning("Adminga (%s) yuborib bo'lmadi — admin botga /start bosganmi? %s", admin, e)


async def tell(bot: Bot, user_id: int, text: str):
    try:
        await bot.send_message(user_id, text)
    except (TelegramForbiddenError, TelegramBadRequest):
        pass


# ---------------- Chiqarish / qaytarish ----------------
async def decide(action: str, uid: int, admin_id: int, db: DB, bot: Bot) -> str:
    if uid in ADMINS:
        return "Adminni chiqarib bo'lmaydi"
    if action == "ban":
        if await db.set_status(uid, "blocked", admin_id, only_if=("approved", "pending")):
            _cache[uid] = "blocked"
            n = await db.delete_user_reminders(uid)
            await tell(bot, uid, "Botdan foydalanish huquqingiz bekor qilindi.")
            return f"🚫 Chiqarildi ({n} ta eslatmasi o'chirildi)"
        return "Allaqachon chiqarilgan"
    if action == "ok":
        if await db.set_status(uid, "approved", admin_id, only_if=("blocked", "rejected")):
            _cache[uid] = "approved"
            await tell(bot, uid, "✅ Botdan foydalanish huquqingiz qaytarildi. /start")
            return "♻️ Qaytarildi"
        return "Allaqachon faol"
    return "Noma'lum amal"


@router.callback_query(F.data.startswith("adm:"))
async def cb_admin(cb: CallbackQuery, db: DB, bot: Bot):
    parts = cb.data.split(":")                             # adm:ban:<uid>[:<sahifa>]
    action, uid = parts[1], int(parts[2])
    page = int(parts[3]) if len(parts) > 3 else None
    result = await decide(action, uid, cb.from_user.id, db, bot)
    await cb.answer(result)
    if page is not None:                                   # ro'yxat ichidan — ro'yxatni yangilaymiz
        text, kb = await build_users(db, page)
        try:
            await cb.message.edit_text(text, reply_markup=kb)
        except TelegramBadRequest:
            pass
    else:                                                  # "Yangi foydalanuvchi" xabaridan
        await cb.message.edit_text(f"{esc(cb.message.text or '')}\n<b>{esc(result)}</b>")


# ---------------- Ro'yxat (sahifalab) ----------------
async def build_users(db: DB, page: int = 0) -> tuple[str, InlineKeyboardMarkup | None]:
    active, blocked = await db.users_count()
    total = active + blocked
    if not total:
        return f"<b>{USERS_HEADER}</b>\n\nHali hech kim yo'q.", None
    pages = (total + PAGE - 1) // PAGE
    page = max(0, min(page, pages - 1))
    rows = await db.users_page(page * PAGE, PAGE)

    lines = [f"<b>{USERS_HEADER}</b>  ✅ {active} · 🚫 {blocked}", ""]
    buttons = []
    for i, r in enumerate(rows, page * PAGE + 1):
        on = r["status"] in ("approved", "pending")
        lines.append(f"{i}. {'' if on else '🚫 '}{display_name(r['username'], r['full_name'], r['user_id'])}")
        if on:
            buttons.append(InlineKeyboardButton(text=f"🚫 {i}", callback_data=f"adm:ban:{r['user_id']}:{page}"))
        else:
            buttons.append(InlineKeyboardButton(text=f"♻️ {i}", callback_data=f"adm:ok:{r['user_id']}:{page}"))
    lines.append("\n<i>🚫 chiqarish · ♻️ qaytarish</i>")
    kb = [buttons[k:k + 5] for k in range(0, len(buttons), 5)]
    if pages > 1:
        nav = []
        if page > 0:
            nav.append(InlineKeyboardButton(text="◀️", callback_data=f"up:{page - 1}"))
        nav.append(InlineKeyboardButton(text=f"{page + 1}/{pages}", callback_data=f"up:{page}"))
        if page < pages - 1:
            nav.append(InlineKeyboardButton(text="▶️", callback_data=f"up:{page + 1}"))
        kb.append(nav)
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=kb)


def _is_users_request(message: Message) -> bool:
    t = (message.text or "").strip().lower().rstrip("!.?")
    return t in ("foydalanuvchilar", "users", "/users") and is_admin(message.from_user.id)


@router.message(_is_users_request)
async def show_users(message: Message, db: DB):
    text, kb = await build_users(db)
    await message.answer(text, reply_markup=kb)


@router.callback_query(F.data.startswith("up:"))
async def cb_users_page(cb: CallbackQuery, db: DB):
    text, kb = await build_users(db, int(cb.data.split(":")[1]))
    await cb.answer()
    try:
        await cb.message.edit_text(text, reply_markup=kb)
    except TelegramBadRequest:
        pass


# ---------------- Statistika (faqat admin) ----------------
def _is_stats_request(message: Message) -> bool:
    t = (message.text or "").strip().lower().rstrip("!.?")
    return t in ("statistika", "stats", "/stats") and is_admin(message.from_user.id)


@router.message(_is_stats_request)
async def show_stats(message: Message, db: DB):
    st = await db.stats()
    mb = st["size"] / 1024 / 1024
    pct = mb / (VOLUME_GB * 1024) * 100
    bar = "▓" * min(10, round(pct / 10)) + "░" * (10 - min(10, round(pct / 10)))
    warn = "\n\n⚠️ <b>Baza to'lib qolyapti!</b>" if pct >= 80 else ""
    await message.answer(
        "📊 <b>Statistika</b>\n\n"
        f"👥 Foydalanuvchilar: <b>{st['users']}</b>\n"
        f"🔔 Kutilayotgan eslatmalar: <b>{st['active']}</b>\n"
        f"🗂 Bazadagi jami yozuvlar: <b>{st['total']}</b>\n\n"
        f"💾 Baza hajmi: <b>{mb:.1f} MB</b> / {VOLUME_GB:g} GB\n{bar} {pct:.1f}%{warn}")


# ---------------- /broadcast ----------------
def _is_admin_msg(message: Message) -> bool:
    return bool(message.from_user and is_admin(message.from_user.id))


@router.message(Command("broadcast"), _is_admin_msg)
async def cmd_broadcast(message: Message, db: DB):
    parts = (message.html_text or "").split(maxsplit=1)
    if message.reply_to_message:                           # reply qilingan xabar (rasm, video ham bo'ladi)
        source = message.reply_to_message
    elif len(parts) > 1:
        source = message
    else:
        await message.answer("Yozish tartibi:\n<code>/broadcast Xabar matni</code>\n\n"
                             "Rasm yoki video yubormoqchi bo'lsangiz, avval uni botga yuboring, "
                             "keyin o'sha xabarga javob (reply) qilib /broadcast yozing.")
        return
    _pending_broadcast[message.from_user.id] = source
    count = len([u for u in await db.active_user_ids() if u != message.from_user.id])
    await message.answer(
        f"📣 Bu xabar <b>{count} ta</b> foydalanuvchiga yuboriladi. Tasdiqlaysizmi?",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="✅ Yuborish", callback_data="bc:go"),
            InlineKeyboardButton(text="❌ Bekor", callback_data="bc:no")]]),
    )


@router.callback_query(F.data.startswith("bc:"))
async def cb_broadcast(cb: CallbackQuery, db: DB, bot: Bot):
    source = _pending_broadcast.pop(cb.from_user.id, None)
    if cb.data == "bc:no" or source is None:
        await cb.answer("Bekor qilindi" if source else "Eskirgan so'rov")
        await cb.message.edit_text("❌ Yuborish bekor qilindi.")
        return
    await cb.answer("Yuborilmoqda…")
    await cb.message.edit_text("⏳ Yuborilmoqda…")
    asyncio.create_task(_run_broadcast(source, cb.from_user.id, cb.message, db, bot))


async def _run_broadcast(source: Message, admin_id: int, status_msg: Message, db: DB, bot: Bot):
    users = [u for u in await db.active_user_ids() if u != admin_id]
    is_text_cmd = source.text and source.text.startswith("/broadcast")
    body = source.html_text.split(maxsplit=1)[1] if is_text_cmd else None
    ok = failed = 0
    for i, uid in enumerate(users, 1):
        for _ in range(2):                                 # RetryAfter bo'lsa bir marta qayta urinadi
            try:
                if body is not None:
                    await bot.send_message(uid, body)
                else:
                    await bot.copy_message(uid, source.chat.id, source.message_id)
                ok += 1
                break
            except TelegramRetryAfter as e:
                await asyncio.sleep(e.retry_after + 1)
            except (TelegramForbiddenError, TelegramBadRequest):
                failed += 1                                # botni bloklagan yoki akkaunt o'chgan
                break
        else:
            failed += 1
        await asyncio.sleep(0.05)                          # Telegram cheklovi: ~20 xabar/soniya
        if i % 200 == 0:
            try:
                await status_msg.edit_text(f"⏳ Yuborilmoqda… {i}/{len(users)}")
            except TelegramBadRequest:
                pass
    text = f"✅ Yuborildi: <b>{ok}</b>"
    if failed:
        text += f"\n❌ Yetib bormadi: <b>{failed}</b> (botni bloklagan yoki akkauntini o'chirgan)"
    await status_msg.edit_text(text)
    log.info("Broadcast: %s yuborildi, %s yetmadi", ok, failed)


# ---------------- Ulash ----------------
async def setup(dp: Dispatcher, db: DB, welcome_text: str = ""):
    dp.message.outer_middleware(message_gate)
    dp.callback_query.outer_middleware(callback_gate)
    dp.include_router(router)                              # asosiy routerdan oldin
    await db.open_pending()                                # eski versiyada tasdiq kutganlar — endi faol
    await db.ensure_approved(sorted((ALLOWED | set(await db.chats_with_reminders())) - ADMINS))
    log.info("Adminlar: %s", sorted(ADMINS) or "yo'q")
