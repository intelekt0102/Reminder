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
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError, TelegramRetryAfter
from aiogram.filters import Command, CommandStart, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (BotCommand, CallbackQuery, InlineKeyboardButton,
                           InlineKeyboardMarkup, Message)

from db import DB
from time_parser import REPEAT_NAMES, format_dt, format_left, next_occurrence, parse

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("reminder-bot")

BOT_TOKEN = os.environ["BOT_TOKEN"]
DATABASE_URL = os.environ["DATABASE_URL"]
TZ = ZoneInfo(os.getenv("TZ_NAME", "Asia/Tashkent"))
CHECK_INTERVAL = int(os.getenv("CHECK_INTERVAL", "20"))
# Bo'sh qoldirilsa hamma foydalana oladi. Faqat o'zingiz uchun: ALLOWED_USERS=123456789
ALLOWED = {int(x) for x in os.getenv("ALLOWED_USERS", "").replace(" ", "").split(",") if x}

router = Router()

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
WHEN_HINT = ("Masalan: <i>3 kundan keyin</i>, <i>ertaga soat 9da</i>, "
             "<i>2 soatdan keyin</i>, <i>15-dekabr 14:00</i>, <i>har kuni soat 8da</i>")


class Form(StatesGroup):
    waiting_text = State()   # "Nimani eslatay?"
    waiting_time = State()   # "Qachon eslatay?"


def now() -> datetime:
    return datetime.now(TZ)


def allowed(user_id: int | None) -> bool:
    return not ALLOWED or (user_id in ALLOWED)


# ---------------- Klaviaturalar ----------------
def kb_saved(grp: int, count: int) -> InlineKeyboardMarkup:
    label = "🗑 Bekor qilish" if count == 1 else f"🗑 Hammasini bekor qilish ({count})"
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text=label, callback_data=f"delg:{grp}"),
    ]])


def kb_alert(rid: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Bajarildi", callback_data=f"done:{rid}")],
        [InlineKeyboardButton(text="⏰ 10 daq", callback_data=f"snz:{rid}:10"),
         InlineKeyboardButton(text="⏰ 1 soat", callback_data=f"snz:{rid}:60"),
         InlineKeyboardButton(text="⏰ Ertaga", callback_data=f"snz:{rid}:1440")],
    ])


# ---------------- Saqlash ----------------
MAX_PER_MESSAGE = 20


async def save_and_confirm(message: Message, db: DB, state: FSMContext,
                           text: str, whens: list[datetime], repeat: str | None, skipped: int = 0):
    n = now()
    future = sorted(w for w in whens if w > n)
    skipped += len(whens) - len(future)
    if not future:
        await message.answer("⚠️ Bu vaqt o'tib ketgan. Qachon eslatay?\n" + WHEN_HINT)
        await state.set_state(Form.waiting_time)
        await state.update_data(text=text, whens=None, repeat=None)
        return
    future = future[:MAX_PER_MESSAGE]
    grp = await db.add_many(message.chat.id, text, future, repeat)
    await state.clear()

    rep = f"\n🔁 Takrorlanadi: <b>{REPEAT_NAMES[repeat]}</b>" if repeat else ""
    if len(future) == 1:
        body = (f"🕐 <b>{format_dt(future[0], n)}</b>\n"
                f"⏳ {format_left(future[0], n)}dan keyin eslataman")
        head = "✅ Saqlandi!"
    else:
        body = "\n".join(f"🕐 <b>{format_dt(w, n)}</b>" for w in future)
        head = f"✅ Saqlandi! ({len(future)} ta eslatma)"
    warn = f"\n\n⚠️ {skipped} ta vaqt o'tib ketgani uchun qo'shilmadi." if skipped else ""
    await message.answer(f"{head}\n\n📝 {html.escape(text)}\n{body}{rep}{warn}",
                         reply_markup=kb_saved(grp, len(future)))


# ---------------- Buyruqlar ----------------
@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(
        "👋 Salom! Men sizga kerakli ishlarni eslatib turaman.\n\n"
        "Shunchaki yozing — nimani va qachon eslatishni:\n"
        f"{EXAMPLES}\n\n"
        "Agar vaqtni yozmasangiz — o'zim so'rayman 🙂\n\n"
        "/yangi — yangi eslatma\n"
        "/royxat — kutilayotgan eslatmalar\n"
        "/bekor — joriy amalni bekor qilish"
    )


@router.message(Command("yordam", "help"))
async def cmd_help(message: Message):
    await message.answer("Qanday yozish mumkin:\n" + EXAMPLES)


@router.message(Command("bekor", "cancel"))
async def cmd_cancel(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("Bekor qilindi.")


@router.message(Command("yangi", "new"))
async def cmd_new(message: Message, state: FSMContext):
    await state.clear()
    await state.set_state(Form.waiting_text)
    await message.answer("📝 Nimani eslatay?")


LIST_HEADER = "📋 Eslatmalaringiz:"
EMPTY_LIST = "📭 Kutilayotgan eslatmalar yo'q."


async def build_list(chat_id: int, db: DB) -> tuple[str, InlineKeyboardMarkup | None]:
    rows = await db.upcoming(chat_id)
    if not rows:
        return EMPTY_LIST, None
    lines, buttons = [], []
    n = now()
    for i, r in enumerate(rows, 1):
        when = r["remind_at"].astimezone(TZ)
        rep = f" 🔁 {REPEAT_NAMES[r['repeat']]}" if r["repeat"] else ""
        lines.append(f"<b>{i}.</b> {html.escape(r['text'])}\n    🕐 {format_dt(when, n)}{rep}")
        buttons.append(InlineKeyboardButton(text=f"🗑 {i}", callback_data=f"del:{r['id']}"))
    kb = [buttons[i:i + 5] for i in range(0, len(buttons), 5)]
    return (f"<b>{LIST_HEADER}</b>\n\n" + "\n\n".join(lines),
            InlineKeyboardMarkup(inline_keyboard=kb))


@router.message(Command("royxat", "list"))
async def cmd_list(message: Message, db: DB):
    text, kb = await build_list(message.chat.id, db)
    await message.answer(text, reply_markup=kb)


# ---------------- Savol-javob holatlari ----------------
@router.message(Form.waiting_time, F.text)
async def got_time(message: Message, state: FSMContext, db: DB):
    r = parse(message.text, now())
    if r is None or not (r.whens or r.past):
        await message.answer("🤔 Vaqtni tushunmadim. Qaytadan yozing.\n" + WHEN_HINT)
        return
    if r.past:
        await message.answer("⚠️ Bu vaqt o'tib ketgan. Boshqa vaqt ayting.")
        return
    data = await state.get_data()
    await save_and_confirm(message, db, state, data["text"], r.whens, r.repeat, r.skipped)


@router.message(Form.waiting_text, F.text)
async def got_text(message: Message, state: FSMContext, db: DB):
    data = await state.get_data()
    if data.get("whens"):
        whens = [datetime.fromisoformat(w) for w in data["whens"]]
        await save_and_confirm(message, db, state, message.text.strip(), whens, data.get("repeat"))
        return
    await handle_free_text(message, state, db)   # /yangi dan keyin: matn ichida vaqt ham bo'lishi mumkin


# ---------------- Oddiy xabar ----------------
@router.message(StateFilter(None), F.text)
async def free_text(message: Message, state: FSMContext, db: DB):
    if message.text.startswith("/"):
        await message.answer("Bunday buyruq yo'q. /start ni bosing.")
        return
    await handle_free_text(message, state, db)


async def handle_free_text(message: Message, state: FSMContext, db: DB):
    r = parse(message.text, now())

    if r is None or not (r.whens or r.past):     # vaqt yo'q -> so'raymiz
        await state.set_state(Form.waiting_time)
        await state.update_data(text=message.text.strip())
        await message.answer("⏰ Qachon eslatay?\n" + WHEN_HINT)
        return

    if r.past:
        await state.set_state(Form.waiting_time)
        await state.update_data(text=r.text or message.text.strip())
        await message.answer("⚠️ Bu vaqt o'tib ketgan. Qachon eslatay?\n" + WHEN_HINT)
        return

    if not r.text:                               # faqat vaqt bor -> matnni so'raymiz
        await state.set_state(Form.waiting_text)
        await state.update_data(whens=[w.isoformat() for w in r.whens], repeat=r.repeat)
        times = "\n".join(f"🕐 {format_dt(w, now())}" for w in r.whens[:MAX_PER_MESSAGE])
        await message.answer(f"{times}\n\n📝 Nimani eslatay?")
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
        await cb.message.edit_text("🗑 Eslatma bekor qilindi.")


@router.callback_query(F.data.startswith("delg:"))
async def cb_delete_group(cb: CallbackQuery, db: DB):
    grp = int(cb.data.split(":")[1])
    n = await db.delete_group(grp, cb.message.chat.id)
    if not n:
        await cb.answer("Allaqachon o'chirilgan yoki yuborilgan")
        await cb.message.edit_reply_markup(reply_markup=None)
        return
    await cb.answer("🗑 O'chirildi")
    await cb.message.edit_text("🗑 Eslatma bekor qilindi." if n == 1 else f"🗑 {n} ta eslatma bekor qilindi.")


@router.callback_query(F.data.startswith("done:"))
async def cb_done(cb: CallbackQuery):
    await cb.answer("Barakalla! ✅")
    await cb.message.edit_reply_markup(reply_markup=None)
    await cb.message.answer("✅ Bajarildi deb belgilandi.")


@router.callback_query(F.data.startswith("snz:"))
async def cb_snooze(cb: CallbackQuery, db: DB):
    _, rid, minutes = cb.data.split(":")
    row = await db.get(int(rid), cb.message.chat.id)
    if not row:
        await cb.answer("Eslatma topilmadi")
        return
    when = (now() + timedelta(minutes=int(minutes))).replace(second=0, microsecond=0)
    await db.add(cb.message.chat.id, row["text"], when, None)   # bir martalik nusxa
    await cb.answer("⏰ Keyinga surildi")
    await cb.message.edit_reply_markup(reply_markup=None)
    await cb.message.answer(f"⏰ {format_dt(when, now())} da yana eslataman.")


# ---------------- Fon jarayoni: eslatmalarni yuborish ----------------
async def scheduler(bot: Bot, db: DB):
    log.info("Scheduler ishga tushdi (har %s s)", CHECK_INTERVAL)
    while True:
        try:
            for r in await db.due():
                when = r["remind_at"].astimezone(TZ)
                late = now() - when > timedelta(minutes=5)
                note = f"\n\n<i>(kechikib yuborildi — rejadagi vaqt: {format_dt(when, now())})</i>" if late else ""
                try:
                    await bot.send_message(
                        r["chat_id"], f"🔔 <b>Eslatma!</b>\n\n{html.escape(r['text'])}{note}",
                        reply_markup=kb_alert(r["id"]))
                except TelegramRetryAfter as e:
                    await asyncio.sleep(e.retry_after)
                    continue                                  # keyingi aylanishda qayta urinadi
                except (TelegramForbiddenError, TelegramBadRequest) as e:
                    log.warning("Yuborib bo'lmadi #%s: %s", r["id"], e)   # bot bloklangan va h.k.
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

    if ALLOWED:
        @dp.message.outer_middleware()
        async def only_allowed_msg(handler, event, data):
            if allowed(event.from_user and event.from_user.id):
                return await handler(event, data)

        @dp.callback_query.outer_middleware()
        async def only_allowed_cb(handler, event, data):
            if allowed(event.from_user and event.from_user.id):
                return await handler(event, data)

    dp.include_router(router)
    await bot.set_my_commands([
        BotCommand(command="yangi", description="Yangi eslatma"),
        BotCommand(command="royxat", description="Eslatmalar ro'yxati"),
        BotCommand(command="bekor", description="Bekor qilish"),
        BotCommand(command="yordam", description="Qanday yozish kerak"),
    ])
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
