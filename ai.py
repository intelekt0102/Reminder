"""
Ixtiyoriy: qoidalar tushunmagan xabarlarni Claude (Anthropic API) yordamida tushunish.

ANTHROPIC_API_KEY o'rnatilmagan bo'lsa, bu modul hech narsa qilmaydi va bot faqat
qoidalar bilan ishlaydi. Kalit bo'lsa, faqat kerak bo'lganda chaqiriladi:
  • qoidalar vaqt topa olmaganda ("bir haftacha o'tib, juma atrofida");
  • vaqt topilgan, lekin matnda tushunilmagan vaqtga o'xshash so'z qolganda.
"""
from __future__ import annotations

import json
import logging
import os
import re
from datetime import datetime

import aiohttp

from time_parser import ParseResult

log = logging.getLogger("reminder-bot.ai")

API_KEY = os.getenv("ANTHROPIC_API_KEY", "").strip()
MODEL = os.getenv("AI_MODEL", "claude-haiku-5-5")
TIMEOUT = aiohttp.ClientTimeout(total=20)
_REPEAT_OK = re.compile(r"^(daily|weekly|monthly|yearly|every:\d+:[mhdwM])$")
_WEEKDAYS_EN = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]

SYSTEM = """You turn a Telegram message into a reminder. Messages are mostly Uzbek (Latin or Cyrillic), sometimes Russian or English, often informal, with typos.

Reply with ONE JSON object and nothing else:
{"text": "...", "times": ["YYYY-MM-DDTHH:MM", ...], "repeat": null}

- "text": what to remind about, short, in the user's own language and script, without the time words and without words like "eslat", "eslatib qo'y", "menga", "напомни". "" if the message is only a time.
- "times": local times of the reminder(s), all in the future. [] if the message names no time at all — do not invent one.
- Several moments ("ertaga va indinga", "3, 7 va 14 kundan keyin") -> one entry each.
- "repeat": null, "daily", "weekly", "monthly", "yearly", or "every:N:U" with U = m (minutes, N>=5), h, d, w, M (months). For a repeating reminder put the first occurrence(s) in "times" (every day at 8 and 20 -> two times + "daily"; workdays at 9 -> five times Mon-Fri + "weekly").
- A day without an hour -> 09:00. ertalab 09:00, tushda 13:00, tushdan keyin 15:00, kechqurun 19:00, kechasi 22:00.
- "soat 1".."soat 6" without a morning word normally means 13:00-18:00, unless the activity is clearly early morning (waking up, bomdod, airport at dawn).
- "5:30" written with a colon is literal (05:30)."""


def enabled() -> bool:
    return bool(API_KEY)


def _result_from_json(raw: str, now: datetime) -> ParseResult | None:
    m = re.search(r"\{.*\}", raw, re.S)
    if not m:
        return None
    data = json.loads(m.group(0))
    whens = []
    for t in data.get("times") or []:
        try:
            dt = datetime.fromisoformat(str(t))
        except ValueError:
            continue
        dt = dt.replace(tzinfo=now.tzinfo) if dt.tzinfo is None else dt.astimezone(now.tzinfo)
        if dt > now:
            whens.append(dt.replace(second=0, microsecond=0))
    repeat = data.get("repeat")
    if not (isinstance(repeat, str) and _REPEAT_OK.match(repeat)):
        repeat = None
    if repeat and repeat.startswith("every:") and repeat.endswith(":m") and int(repeat.split(":")[1]) < 5:
        repeat = "every:5:m"
    text = str(data.get("text") or "").strip()
    return ParseResult(whens=sorted(set(whens))[:20], repeat=repeat, text=text[:500])


async def ai_parse(message: str, now: datetime) -> ParseResult | None:
    """Claude'dan so'raydi. Xato yoki kalit yo'q bo'lsa None qaytaradi."""
    if not API_KEY:
        return None
    user = f"Now: {now:%Y-%m-%d %H:%M}, {_WEEKDAYS_EN[now.weekday()]} (local time).\nMessage: {message}"
    body = {"model": MODEL, "max_tokens": 400, "system": SYSTEM,
            "messages": [{"role": "user", "content": user}]}
    headers = {"x-api-key": API_KEY, "anthropic-version": "2023-06-01", "content-type": "application/json"}
    try:
        async with aiohttp.ClientSession(timeout=TIMEOUT) as session:
            async with session.post("https://api.anthropic.com/v1/messages", json=body, headers=headers) as resp:
                data = await resp.json()
                if resp.status != 200:
                    log.warning("AI javobi %s: %s", resp.status, str(data)[:300])
                    return None
        raw = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
        return _result_from_json(raw, now)
    except Exception:
        log.exception("AI so'rovida xato")
        return None
