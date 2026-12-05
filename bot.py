"""
Telegram eslatma boti.

Ishlash tartibi:
  • "Kommunal to'lov 3 kundan keyin eslat"  -> darhol saqlaydi
  • "Kommunal to'lov"                        -> "Qachon eslatay?" deb so'raydi
  • "ertaga soat 9da"                        -> "Nimani eslatay?" deb so'raydi
Eslatmalar PostgreSQL'da saqlanadi, fon jarayoni har CHECK_INTERVAL soniyada
vaqti kelganlarini yuboradi (bot qayta ishga tushsa ham hech narsa yo'qolmaydi).
"""
from __future__ import annotations

import asyncio
import html
import logging
import os
import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError, TelegramRetryAfter
from aiogram.filters import Command, CommandStart, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (CallbackQuery, InlineKeyboardButton,
                           InlineKeyboardMarkup, Message)

import access
import ai
from db import DB
from time_parser import ParseResult, clean_text, next_occurrence, parse, repeat_label, short_when

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("reminder-bot")

BOT_TOKEN = os.environ["BOT_TOKEN"]
DATABASE_URL = os.environ["DATABASE_URL"]
TZ = ZoneInfo(os.getenv("TZ_NAME", "Asia/Tashkent"))
CHECK_INTERVAL = int(os.getenv("CHECK_INTERVAL", "20"))
# Yuborilgan eslatma "keyinga surish" tugmasi ishlashi uchun shuncha kun saqlanadi, keyin o'chadi
KEEP_SENT_DAYS = int(os.getenv("KEEP_SENT_DAYS", "2"))

router = Router()

WELCOME = (
    "👋 Nimani va qachon eslatay? Shunchaki yozing:\n\n"
    "<i>Kommunal to'lov 3 kundan keyin</i>\n"
    "<i>ertaga soat 9da onamga qo'ng'iroq</i>\n"
    "<i>har kuni soat 8da dori</i>\n\n"
    "Ro'yxat uchun <b>eslatmalarim</b> deb yozing."
)

EXAMPLES = (
    "• <i>Kommunal to'lov 3 kundan keyin eslat</i>\n"
    "• <i>ertaga soat 9da onamga qo'ng'iroq</i>\n"
    "• <i>2 soatdan keyin dori ichish</i>\n"
    "• <i>15-dekabr soat 14:30da uchrashuv</i>\n"
    "• <i>juma kuni kechqurun soat 7da kino</i>\n"
    "• <i>har kuni soat 8:00da vitamin</i>\n"
    "• <i>har dushanba soat 10da hisobot</i>\n"
    "• <i>Ishim bor, ertaga va indinga eslat</i>\n"
    "• <i>Sura yodladim, 3 kundan keyin, 7 kundan keyin va 14 kundan keyin eslat</i>"
)
WHEN_HINT = "<i>masalan: ertaga 9da, 3 kundan keyin</i>"


class Form(StatesGroup):
    waiting_text = State()   # "Nimani eslatay?"
    waiting_time = State()   # "Qachon eslatay?"


def esc(text: str) -> str:
    return html.escape(text, quote=False)


def now() -> datetime:
    return datetime.now(TZ)


# ---------------- Klaviaturalar ----------------
def kb_saved(grp: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="🗑 Eslatmani bekor qilish", callback_data=f"delg:{grp}"),
    ]])


def kb_alert(rid: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="✅", callback_data=f"done:{rid}"),
        InlineKeyboardButton(text="10 daq", callback_data=f"snz:{rid}:10"),
        InlineKeyboardButton(text="1 soat", callback_data=f"snz:{rid}:60"),
        InlineKeyboardButton(text="Ertaga", callback_data=f"snz:{rid}:1440"),
    ]])


def when_lines(whens: list[datetime], repeat: str | None) -> str:
    if repeat:
        return f"🔁 {repeat_label(whens, repeat)}"
    n = now()
    return "\n".join(f"🕐 {short_when(w, n)}" for w in whens)


# ---------------- Tushunish: avval qoidalar, kerak bo'lsa Claude ----------------
async def understand(text: str) -> ParseResult | None:
    r = parse(text, now())
    unsure = r is None or (not r.whens and not r.past) or r.suspicious
    if unsure and ai.enabled():
        a = await ai.ai_parse(text, now())
        if a and a.whens:
            log.info("AI tushundi: %r -> %s %s", text, a.whens, a.repeat)
            return a
    return r


# ---------------- Saqlash ----------------
MAX_PER_MESSAGE = 20
MAX_ACTIVE = int(os.getenv("MAX_ACTIVE_PER_USER", "100"))   # bir odamda bir vaqtda nechta eslatma bo'lishi mumkin
MAX_TEXT = 500                                              # eslatma matni uzunligi (belgi)


async def save_and_confirm(message: Message, db: DB, state: FSMContext,
                           text: str, whens: list[datetime], repeat: str | None, skipped: int = 0):
    n = now()
    future = sorted(w for w in whens if w > n)
    skipped += len(whens) - len(future)
    if not future:
        await message.answer("⚠️ Bu vaqt o'tib ketgan. Qachon?\n" + WHEN_HINT)
        await state.set_state(Form.waiting_time)
        await state.update_data(text=text, whens=None, repeat=None)
        return
    future = future[:MAX_PER_MESSAGE]
    text = text[:MAX_TEXT]
    if not access.is_admin(message.chat.id):
        have = await db.count_active(message.chat.id)
        if have + len(future) > MAX_ACTIVE:
            await state.clear()
            await message.answer(f"⚠️ Sizda {have} ta eslatma bor, ko'pi bilan {MAX_ACTIVE} ta bo'lishi mumkin.\n"
                                 "Keraksizlarini o'chiring: <b>eslatmalarim</b>")
            return
    grp = await db.add_many(message.chat.id, text, future, repeat)
    await state.clear()
    warn = f"\n<i>{skipped} ta vaqt o'tib ketgan, qo'shilmadi</i>" if skipped else ""
    await message.answer(f"📌 <b>{esc(text)}</b>\n{when_lines(future, repeat)}{warn}",
                         reply_markup=kb_saved(grp))


# ---------------- Buyruqlar ----------------
@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext):
    await state.clear()
    text = WELCOME
    if access.is_admin(message.from_user.id):
        text += ("\n\n👑 <b>Admin:</b>\n"
                 "• <b>foydalanuvchilar</b> — ro'yxat, chiqarish va qaytarish\n"
                 "• <b>statistika</b> — foydalanuvchilar soni va baza hajmi\n"
                 "• <code>/broadcast matn</code> — hammaga xabar")
    await message.answer(text)


@router.message(Command("yordam", "help"))
async def cmd_help(message: Message):
    await message.answer("Misollar:\n" + EXAMPLES)


@router.message(Command("bekor", "cancel"))
@router.message(F.text.lower().in_({"bekor", "bekor qilish", "otmena", "отмена"}))
async def cmd_cancel(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("Bekor qilindi.")


@router.message(Command("yangi", "new"))
async def cmd_new(message: Message, state: FSMContext):
    await state.clear()
    await state.set_state(Form.waiting_text)
    await message.answer("📝 Nimani eslatay?")


LIST_HEADER = "📋 Eslatmalar"
EMPTY_LIST = "📭 Eslatmalar yo'q"


async def build_list(chat_id: int, db: DB) -> tuple[str, InlineKeyboardMarkup | None]:
    rows = await db.upcoming(chat_id)
    if not rows:
        return EMPTY_LIST, None
    lines, buttons = [], []
    n = now()
    for i, r in enumerate(rows, 1):
        when = r["remind_at"].astimezone(TZ)
        label = f"🔁 {repeat_label([when], r['repeat'])}" if r["repeat"] else short_when(when, n)
        lines.append(f"{i}. {esc(r['text'])} — <i>{label}</i>")
        buttons.append(InlineKeyboardButton(text=f"🗑 {i}", callback_data=f"del:{r['id']}"))
    kb = [buttons[i:i + 5] for i in range(0, len(buttons), 5)]
    return (f"<b>{LIST_HEADER}</b>\n\n" + "\n".join(lines),
            InlineKeyboardMarkup(inline_keyboard=kb))


_LIST_WORDS = re.compile(r"^\s*(eslatmalar(im)?|ro'?yxat(im)?|ro.yxat(im)?)\s*[.!?]*\s*$", re.I)
_HELP_WORDS = re.compile(r"^\s*(yordam|misollar?)\s*[.!?]*\s*$", re.I)


def is_list_request(message: Message) -> bool:
    return bool(message.text and _LIST_WORDS.match(message.text))


def is_help_request(message: Message) -> bool:
    return bool(message.text and _HELP_WORDS.match(message.text))


@router.message(Command("royxat", "list"))
@router.message(is_list_request)                 # "eslatmalarim" — har qanday holatda ishlaydi
async def cmd_list(message: Message, db: DB, state: FSMContext):
    await state.clear()
    text, kb = await build_list(message.chat.id, db)
    await message.answer(text, reply_markup=kb)


@router.message(is_help_request)
async def text_help(message: Message):
    await message.answer("Misollar:\n" + EXAMPLES)


# ---------------- Savol-javob holatlari ----------------
_ANSWER_WORDS = {"bo'lsin", "bo'ladi", "mayli", "iltimos", "ok", "okey", "xo'p", "ha", "qil", "qo'y", "kerak",
                 "unda", "shunda", "edi", "ham", "endi", "qilib", "qo'ying", "qiling", "rahmat", "eslat"}


def is_new_reminder(rest: str) -> bool:
    """Vaqt so'ralganda kelgan xabarda javob so'zlaridan boshqa matn bo'lsa — bu yangi eslatma."""
    words = [w.strip(".,!?").lower().replace("’", "'").replace("‘", "'") for w in rest.split()]
    return any(w and w not in _ANSWER_WORDS for w in words)


@router.message(Form.waiting_time, F.text)
async def got_time(message: Message, state: FSMContext, db: DB):
    r = await understand(message.text)
    if r is None or not (r.whens or r.past):
        data = await state.get_data()
        await message.answer(f"🤔 Tushunmadim. «{esc(data.get('text', ''))}» qachon?\n" + WHEN_HINT +
                             "\n\nBoshqa eslatma yozmoqchi bo'lsangiz: <b>bekor</b>")
        return
    if r.past:
        await message.answer("⚠️ Bu vaqt o'tib ketgan. Qachon?\n" + WHEN_HINT)
        return
    data = await state.get_data()
    if is_new_reminder(r.text):                   # javob emas, o'z matni bor yangi eslatma
        await state.clear()
        await message.answer(f"ℹ️ Oldingi «{esc(data['text'])}» eslatmasi vaqti aytilmagani uchun saqlanmadi.")
        await save_and_confirm(message, db, state, r.text, r.whens, r.repeat, r.skipped)
        return
    await save_and_confirm(message, db, state, data["text"], r.whens, r.repeat, r.skipped)


@router.message(Form.waiting_text, F.text)
async def got_text(message: Message, state: FSMContext, db: DB):
    data = await state.get_data()
    r = parse(message.text, now())
    if data.get("whens") and r and r.whens and r.text:   # o'z vaqti va matni bor yangi eslatma
        await state.clear()
        await handle_free_text(message, state, db)
        return
    if data.get("whens"):
        whens = [datetime.fromisoformat(w) for w in data["whens"]]
        await save_and_confirm(message, db, state, clean_text(message.text), whens, data.get("repeat"))
        return
    await handle_free_text(message, state, db)   # /yangi dan keyin: matn ichida vaqt ham bo'lishi mumkin


# ---------------- Oddiy xabar ----------------
@router.message(StateFilter(None), F.text)
async def free_text(message: Message, state: FSMContext, db: DB):
    if message.text.startswith("/"):
        await message.answer("Bunday buyruq yo'q.")
        return
    await handle_free_text(message, state, db)


async def handle_free_text(message: Message, state: FSMContext, db: DB):
    r = await understand(message.text)

    if r is None or not (r.whens or r.past):     # vaqt yo'q -> so'raymiz
        await state.set_state(Form.waiting_time)
        await state.update_data(text=clean_text(message.text))
        await message.answer("⏰ Qachon?\n" + WHEN_HINT)
        return

    if r.past:
        await state.set_state(Form.waiting_time)
        await state.update_data(text=r.text or message.text.strip())
        await message.answer("⚠️ Bu vaqt o'tib ketgan. Qachon?\n" + WHEN_HINT)
        return

    if not r.text:                               # faqat vaqt bor -> matnni so'raymiz
        await state.set_state(Form.waiting_text)
        await state.update_data(whens=[w.isoformat() for w in r.whens], repeat=r.repeat)
        await message.answer(f"{when_lines(r.whens[:MAX_PER_MESSAGE], r.repeat)}\n📝 Nimani eslatay?")
        return

    await save_and_confirm(message, db, state, r.text, r.whens, r.repeat, r.skipped)


# ---------------- Tugmalar ----------------
@router.callback_query(F.data.startswith("del:"))
async def cb_delete(cb: CallbackQuery, db: DB):
    rid = int(cb.data.split(":")[1])
    chat_id = cb.message.chat.id
    ok = await db.delete(rid, chat_id)
    await cb.answer("🗑 O'chirildi" if ok else "Allaqachon o'chirilgan")
    msg_text = cb.message.text or ""

    if msg_text.startswith(LIST_HEADER):
        # Ro'yxat xabarining o'zini yangilaymiz (o'chirilgan qator yo'qoladi)
        text, kb = await build_list(chat_id, db)
        try:
            await cb.message.edit_text(text, reply_markup=kb)
        except TelegramBadRequest:
            pass   # "message is not modified" — ro'yxat o'zgarmagan
    elif ok:
        await cb.message.edit_text(f"🗑 <s>{esc(title_of(cb.message))}</s>")


def title_of(msg: Message) -> str:
    """Xabarning birinchi qatoridan eslatma matnini oladi ("✅ Matn" -> "Matn")."""
    first = (msg.text or "").split("\n", 1)[0]
    return first.split(" ", 1)[1] if " " in first else first


@router.callback_query(F.data.startswith("delg:"))
async def cb_delete_group(cb: CallbackQuery, db: DB):
    grp = int(cb.data.split(":")[1])
    n = await db.delete_group(grp, cb.message.chat.id)
    await cb.answer("🗑 Bekor qilindi" if n else "Allaqachon yuborilgan yoki o'chirilgan")
    if n:
        await cb.message.edit_text(f"🗑 <s>{esc(title_of(cb.message))}</s>")
    else:
        await cb.message.edit_reply_markup(reply_markup=None)


@router.callback_query(F.data.startswith("done:"))
async def cb_done(cb: CallbackQuery, db: DB):
    await db.delete_sent(int(cb.data.split(":")[1]), cb.message.chat.id)   # bazadan ham o'chadi
    await cb.answer("Barakalla! ✅")
    await cb.message.edit_text(f"✅ <s>{esc(title_of(cb.message))}</s>")


@router.callback_query(F.data.startswith("snz:"))
async def cb_snooze(cb: CallbackQuery, db: DB):
    _, rid, minutes = cb.data.split(":")
    row = await db.get(int(rid), cb.message.chat.id)
    text = row["text"] if row else title_of(cb.message)
    when = (now() + timedelta(minutes=int(minutes))).replace(second=0, microsecond=0)
    new_id = await db.add(cb.message.chat.id, text, when, None)   # bir martalik nusxa
    await cb.answer("⏰ Keyinga surildi")
    await cb.message.edit_text(
        f"📣 <b>{esc(text)}</b>\n⏰ {short_when(when, now())}",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="🗑 Eslatmani bekor qilish", callback_data=f"del:{new_id}")]]),
    )


# ---------------- Fon jarayoni: eslatmalarni yuborish ----------------
_size_alert_day = None


async def check_db_size(bot: Bot, db: DB):
    """Baza 80% ga yetsa, adminlarga kuniga bir marta ogohlantirish yuboradi."""
    global _size_alert_day
    st = await db.stats()
    pct = st["size"] / (access.VOLUME_GB * 1024 ** 3) * 100
    if pct < 80 or _size_alert_day == now().date():
        return
    _size_alert_day = now().date()
    for admin in access.ADMINS:
        try:
            await bot.send_message(admin, f"⚠️ <b>Baza {pct:.0f}% to'ldi</b> "
                                          f"({st['size'] / 1024 ** 2:.0f} MB / {access.VOLUME_GB:g} GB).\n"
                                          "Batafsil: <b>statistika</b>")
        except (TelegramForbiddenError, TelegramBadRequest):
            pass


async def scheduler(bot: Bot, db: DB):
    log.info("Scheduler ishga tushdi (har %s s)", CHECK_INTERVAL)
    last_cleanup = None
    while True:
        try:
            # Soatiga bir marta: yuborilganiga KEEP_SENT_DAYS kundan oshgan eslatmalarni tozalash
            if last_cleanup is None or now() - last_cleanup > timedelta(hours=1):
                removed = await db.cleanup(KEEP_SENT_DAYS)
                if removed:
                    log.info("Bazadan %s ta eski eslatma o'chirildi", removed)
                last_cleanup = now()
                await check_db_size(bot, db)
            for r in await db.due():
                when = r["remind_at"].astimezone(TZ)
                late = now() - when > timedelta(minutes=5)
                note = f"\n<i>kechikdi: {short_when(when, now())} edi</i>" if late else ""
                try:
                    await bot.send_message(
                        r["chat_id"], f"📣 <b>{esc(r['text'])}</b>{note}",
                        reply_markup=kb_alert(r["id"]))
                except TelegramRetryAfter as e:
                    await asyncio.sleep(e.retry_after)
                    continue                                  # keyingi aylanishda qayta urinadi
                except (TelegramForbiddenError, TelegramBadRequest) as e:
                    gone = isinstance(e, TelegramForbiddenError) or any(
                        k in str(e).lower() for k in ("chat not found", "user is deactivated", "bot was blocked"))
                    if gone:                                  # botni bloklagan yoki akkauntini o'chirgan
                        n = await db.delete_user_reminders(r["chat_id"])
                        log.info("Foydalanuvchi %s botni bloklagan — %s ta eslatmasi o'chirildi", r["chat_id"], n)
                        continue
                    log.warning("Yuborib bo'lmadi #%s: %s", r["id"], e)
                if r["repeat"]:
                    nxt = when
                    while nxt <= now():
                        nxt = next_occurrence(nxt, r["repeat"])
                    await db.reschedule(r["id"], nxt)
                else:
                    await db.mark_sent(r["id"])
        except Exception:
            log.exception("Scheduler xatosi")
        await asyncio.sleep(CHECK_INTERVAL)


# ---------------- Ishga tushirish ----------------
async def main():
    db = await DB.connect(DATABASE_URL)
    bot = Bot(BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = Dispatcher(db=db)

    await access.setup(dp, db, WELCOME)          # admin tasdig'i (ADMIN_IDS bo'lsa)
    dp.include_router(router)
    await bot.delete_my_commands()               # "Menu" tugmasi va buyruqlar ro'yxati ko'rinmasin
    task = asyncio.create_task(scheduler(bot, db))
    try:
        await bot.delete_webhook(drop_pending_updates=False)
        await dp.start_polling(bot)
    finally:
        task.cancel()
        await db.close()
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
