"""
Kirish nazorati: yangi foydalanuvchilar admin tasdig'idan keyin botdan foydalanadi.

Rejimlar:
  • ADMIN_IDS berilgan  -> tasdiqlash rejimi (ushbu fayl ishlaydi).
  • ADMIN_IDS bo'sh     -> avvalgidek: ALLOWED_USERS bo'lsa faqat ular, bo'lmasa hamma.

Foydalanuvchi holatlari (users jadvali):
  pending   — so'rov yuborgan, admin javobini kutyapti
  approved  — botdan foydalana oladi
  rejected  — so'rovi rad etilgan (bot jim turadi)
  blocked   — admin chiqarib yuborgan (bot jim turadi, eslatmalari o'chirilgan)
"""
from __future__ import annotations

import html
import logging
import os

from aiogram import Bot, Dispatcher, F, Router
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.filters import Command
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message, User

from db import DB

log = logging.getLogger("reminder-bot.access")


def _ids(name: str) -> set[int]:
    return {int(x) for x in os.getenv(name, "").replace(" ", "").split(",") if x.lstrip("-").isdigit()}


ADMINS = _ids("ADMIN_IDS")
ALLOWED = _ids("ALLOWED_USERS")
APPROVAL = bool(ADMINS)

USERS_HEADER = "👥 Foydalanuvchilar"
STATUS_ICON = {"pending": "⏳", "approved": "✅", "rejected": "❌", "blocked": "🚫"}

router = Router()
_cache: dict[int, str | None] = {}       # user_id -> holat (har xabarda bazaga bormaslik uchun)
_welcome = ""
_profiled: set[int] = set()


def esc(t: str) -> str:
    return html.escape(t or "", quote=False)


def user_line(full_name: str, username: str | None, user_id: int) -> str:
    s = f"👤 {esc(full_name) or 'Ismsiz'}"
    if username:
        s += f"\n🔗 @{esc(username)}"
    return s + f"\n🆔 <code>{user_id}</code>"


def is_admin(user_id: int | None) -> bool:
    return user_id in ADMINS


async def status_of(db: DB, user_id: int) -> str | None:
    if user_id in ADMINS:
        return "admin"
    if user_id not in _cache:
        row = await db.get_user(user_id)
        _cache[user_id] = row["status"] if row else None
    return _cache[user_id]


# ---------------- Middleware: har bir xabar va tugmadan oldin ----------------
async def message_gate(handler, event: Message, data):
    if event.chat.type != "private" or not event.from_user:
        return                                            # guruhlarda ishlamaydi
    uid = event.from_user.id
    if not APPROVAL:
        if not ALLOWED or uid in ALLOWED:
            return await handler(event, data)
        return

    db: DB = data["db"]
    st = await status_of(db, uid)
    if st in ("admin", "approved"):
        if st == "approved" and uid not in _profiled:   # ism/username yangilansin (ishga tushgandan beri 1 marta)
            _profiled.add(uid)
            await db.update_profile(uid, event.from_user.full_name, event.from_user.username)
        return await handler(event, data)
    if st is None:
        await new_request(event.from_user, db, data["bot"])
        await event.answer("Assalomu alaykum! Bu bot faqat admin ruxsati bilan ishlaydi.\n\n"
                           "So'rovingiz adminga yuborildi. Tasdiqlansa, shu yerga xabar keladi.")
    elif st == "pending":
        await event.answer("⏳ So'rovingiz hali ko'rib chiqilmoqda. Tasdiqlansa, xabar beraman.")
    # rejected / blocked — javob berilmaydi


async def callback_gate(handler, event: CallbackQuery, data):
    uid = event.from_user.id
    if not APPROVAL:
        if not ALLOWED or uid in ALLOWED:
            return await handler(event, data)
        return await event.answer()
    if event.data and event.data.startswith("adm:"):
        if is_admin(uid):
            return await handler(event, data)
        return await event.answer("Bu tugma faqat admin uchun")
    if await status_of(data["db"], uid) in ("admin", "approved"):
        return await handler(event, data)
    await event.answer("Ruxsat yo'q")


# ---------------- Yangi so'rov ----------------
def kb_request(uid: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="✅ Qabul qilish", callback_data=f"adm:ok:{uid}"),
        InlineKeyboardButton(text="❌ Rad etish", callback_data=f"adm:no:{uid}"),
    ]])


async def new_request(user: User, db: DB, bot: Bot):
    created = await db.create_pending(user.id, user.full_name, user.username)
    _cache[user.id] = "pending"
    if not created:
        return
    text = f"🆕 <b>Yangi foydalanuvchi so'rovi</b>\n\n{user_line(user.full_name, user.username, user.id)}"
    for admin in ADMINS:
        try:
            await bot.send_message(admin, text, reply_markup=kb_request(user.id))
        except (TelegramForbiddenError, TelegramBadRequest) as e:
            log.warning("Adminga (%s) yuborib bo'lmadi — admin botga /start bosganmi? %s", admin, e)


async def notify(bot: Bot, user_id: int, text: str):
    try:
        await bot.send_message(user_id, text)
    except (TelegramForbiddenError, TelegramBadRequest) as e:
        log.warning("Foydalanuvchiga (%s) xabar yuborib bo'lmadi: %s", user_id, e)


# ---------------- Admin qarorlari ----------------
async def decide(action: str, uid: int, admin_id: int, db: DB, bot: Bot) -> str:
    """Admin amalini bajaradi va natija matnini qaytaradi."""
    if action == "ok":
        ok = await db.set_status(uid, "approved", admin_id, only_if=("pending", "rejected", "blocked"))
        if ok:
            _cache[uid] = "approved"
            await notify(bot, uid, "✅ <b>So'rovingiz tasdiqlandi! endi Siz botdan foydalanish huquqiga egasiz!</b>\n\n" + _welcome)
            return "✅ Qabul qilindi"
    elif action == "no":
        ok = await db.set_status(uid, "rejected", admin_id, only_if=("pending",))
        if ok:
            _cache[uid] = "rejected"
            await notify(bot, uid, "Kechirasiz, so'rovingiz rad etildi.")
            return "❌ Rad etildi"
    elif action == "ban":
        ok = await db.set_status(uid, "blocked", admin_id, only_if=("approved",))
        if ok:
            _cache[uid] = "blocked"
            n = await db.delete_user_reminders(uid)
            await notify(bot, uid, "Botdan foydalanish huquqingiz bekor qilindi.")
            return f"🚫 Chiqarildi ({n} ta eslatmasi o'chirildi)"
    row = await db.get_user(uid)
    return f"Allaqachon hal qilingan: {STATUS_ICON.get(row['status'], '')} {row['status']}" if row else "Topilmadi"


@router.callback_query(F.data.startswith("adm:"))
async def cb_admin(cb: CallbackQuery, db: DB, bot: Bot):
    _, action, uid = cb.data.split(":")
    uid = int(uid)
    result = await decide(action, uid, cb.from_user.id, db, bot)
    await cb.answer(result)
    msg_text = cb.message.text or ""
    if msg_text.startswith(USERS_HEADER):                 # ro'yxat ichidan bosildi — ro'yxatni yangilaymiz
        text, kb = await build_users(db)
        try:
            await cb.message.edit_text(text, reply_markup=kb)
        except TelegramBadRequest:
            pass
    else:                                                 # so'rov xabari — natijani yozamiz
        row = await db.get_user(uid)
        info = user_line(row["full_name"], row["username"], uid) if row else f"🆔 {uid}"
        await cb.message.edit_text(f"<b>{esc(result)}</b>\n\n{info}")


# ---------------- Foydalanuvchilar ro'yxati (faqat admin) ----------------
async def build_users(db: DB) -> tuple[str, InlineKeyboardMarkup | None]:
    rows = await db.list_users()
    if not rows:
        return f"<b>{USERS_HEADER}</b>\n\nHali hech kim yo'q.", None
    groups = {"pending": "⏳ Kutayotganlar", "approved": "✅ Foydalanuvchilar",
              "rejected": "❌ Rad etilganlar", "blocked": "🚫 Chiqarilganlar"}
    lines, buttons, i = [f"<b>{USERS_HEADER}</b>"], [], 0
    for st, title in groups.items():
        part = [r for r in rows if r["status"] == st]
        if not part:
            continue
        lines.append(f"\n<b>{title} ({len(part)})</b>")
        for r in part:
            i += 1
            name = esc(r["full_name"]) or f"ID {r['user_id']}"
            uname = f" @{esc(r['username'])}" if r["username"] else ""
            lines.append(f"{i}. {name}{uname}")
            if st == "pending":
                buttons += [InlineKeyboardButton(text=f"✅ {i}", callback_data=f"adm:ok:{r['user_id']}"),
                            InlineKeyboardButton(text=f"❌ {i}", callback_data=f"adm:no:{r['user_id']}")]
            elif st == "approved":
                buttons.append(InlineKeyboardButton(text=f"🚫 {i}", callback_data=f"adm:ban:{r['user_id']}"))
            else:
                buttons.append(InlineKeyboardButton(text=f"♻️ {i}", callback_data=f"adm:ok:{r['user_id']}"))
    lines.append("\n<i>✅ qabul · ❌ rad · 🚫 chiqarish · ♻️ qaytarish</i>")
    kb = [buttons[k:k + 4] for k in range(0, len(buttons), 4)]
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=kb) if kb else None


def _is_users_request(message: Message) -> bool:
    t = (message.text or "").strip().lower().rstrip("!.?")
    return t in ("foydalanuvchilar", "users", "/users") and is_admin(message.from_user.id)


@router.message(_is_users_request)
async def show_users(message: Message, db: DB):
    text, kb = await build_users(db)
    await message.answer(text, reply_markup=kb)


# ---------------- Ulash ----------------
async def setup(dp: Dispatcher, db: DB, welcome_text: str):
    """Bot ishga tushganda chaqiriladi."""
    global _welcome
    _welcome = welcome_text
    dp.message.outer_middleware(message_gate)
    dp.callback_query.outer_middleware(callback_gate)
    dp.include_router(router)                             # asosiy routerdan oldin
    if APPROVAL:
        # ALLOWED_USERS va tasdiqlash yoqilishidan oldin eslatma qo'ygan eski foydalanuvchilar — tasdiqlangan
        await db.ensure_approved(sorted((ALLOWED | set(await db.chats_with_reminders())) - ADMINS))
        log.info("Tasdiqlash rejimi yoqilgan. Adminlar: %s", sorted(ADMINS))
