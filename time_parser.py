"""
O'zbekcha (lotin) vaqt iboralarini tushunadigan parser.

Misollar:
  "Falon ish qilishim kerak 3 kundan keyin eslat"
  "ertaga soat 9da onamga qo'ng'iroq"
  "2 soatdan keyin dori ichish"
  "1 soat 30 daqiqadan keyin uchrashuv"
  "har kuni soat 8:00da dori ich"
  "har dushanba soat 10da hisobot"
  "15-dekabr soat 14:30da tug'ilgan kun"
  "juma kuni kechqurun soat 7da kino"
"""
from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

# Turli apostroflarni bitta ' ga keltiramiz (uzunlik o'zgarmaydi)
_APOS = str.maketrans({"‘": "'", "’": "'", "ʻ": "'", "ʼ": "'", "`": "'", "´": "'"})

NUM_WORDS = {
    "bir": 1, "ikki": 2, "uch": 3, "to'rt": 4, "besh": 5, "olti": 6,
    "yetti": 7, "sakkiz": 8, "to'qqiz": 9, "o'n besh": 15, "o'n": 10,
    "yigirma": 20, "o'ttiz": 30, "qirq": 40, "ellik": 50, "yarim": 0.5,
}
_NUM = r"(?:\d+(?:[.,]\d+)?|" + "|".join(re.escape(w) for w in NUM_WORDS) + r")"
_UNIT = r"(?:daqiqa|minut|min|soat|kun|hafta|oy|yil)"

MONTHS = {
    "yanvar": 1, "fevral": 2, "mart": 3, "aprel": 4, "may": 5, "iyun": 6,
    "iyul": 7, "avgust": 8, "sentyabr": 9, "sentabr": 9, "oktyabr": 10,
    "oktabr": 10, "noyabr": 11, "dekabr": 12,
}
_MON = "|".join(MONTHS)

WEEKDAYS = {
    "yakshanba": 6, "chorshanba": 2, "payshanba": 3, "dushanba": 0,
    "seshanba": 1, "shanba": 5, "juma": 4,
}
_WD = "|".join(WEEKDAYS)

# Kun qismlari: (standart soat, "kunduzgi/kechki" belgisi)
PERIODS = {
    "tushdan keyin": 15, "ertalab": 9, "tongda": 7, "tushda": 13,
    "peshinda": 13, "kechqurun": 19, "kechki": 19, "kechga": 19,
    "kechasi": 22, "tunda": 23,
}
_PERIOD = "|".join(re.escape(p) for p in PERIODS)

DAYWORDS = {"bugun": 0, "ertaga": 1, "ertasiga": 1, "indinga": 2, "indin": 2, "ertadan keyin": 2}

F = re.IGNORECASE

RE_REPEAT = re.compile(r"\bhar\s*(kuni|kun|hafta|oy|yil)\w*", F)
RE_REPEAT_PERIOD = re.compile(rf"\bhar\s+(?=(?:{_PERIOD}))", F)   # "har ertalab"
RE_REL = re.compile(
    rf"\b((?:{_NUM}\s*{_UNIT}\s+)*{_NUM}\s*{_UNIT})(?:dan|tan|lardan)?\s*"
    r"(?:keyin|so'ng|song|o'tib|otib|o'tgach)\b", F)
RE_REL_PAIR = re.compile(rf"({_NUM})\s*({_UNIT})", F)
RE_YARIM_UNIT = re.compile(rf"\byarim\s*({_UNIT})(?:dan)?\s*(?:keyin|so'ng|o'tib)\b", F)
RE_TIME_SOAT = re.compile(
    r"\bsoat\s*(\d{1,2})(?:[:.](\d{2}))?(\s+yarim\w*)?(?:\s*-?\s*(?:da|ga|larda|lar))?\b", F)
RE_TIME_BARE = re.compile(r"\b(\d{1,2}):(\d{2})(?:\s*-?\s*(?:da|ga|larda))?\b", F)
RE_PERIOD = re.compile(rf"\b({_PERIOD})\b", F)
RE_DATE_ISO = re.compile(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b")
RE_DATE_TXT = re.compile(rf"\b(\d{{1,2}})\s*[-–]?\s*({_MON})\w*(?:\s+(\d{{4}})(?:\s*-?\s*yil\w*)?)?", F)
RE_DATE_TXT2 = re.compile(rf"\b({_MON})\s+(\d{{1,2}})\b(?:\s*-?\s*(?:da|ga|kuni))?", F)
RE_DATE_NUM = re.compile(r"\b(\d{1,2})[./](\d{1,2})(?:[./](\d{2,4}))?\b(?:\s*-?\s*(?:da|ga))?")
RE_DAY_OF_MONTH = re.compile(r"\b(\d{1,2})\s*-?\s*sana\w*", F)
RE_DAYWORD = re.compile(r"\b(ertadan keyin|bugun|ertasiga|ertaga|indinga|indin)\w*", F)
RE_WEEKDAY = re.compile(rf"\b(har\s+)?({_WD})(?:\s+kuni\w*|ga|da|dagi)?\b", F)
RE_FILLER = re.compile(
    r"\b(eslatib\s+qo'y\w*|eslatib\s+tur\w*|eslatib\s+yubor\w*|eslat\w*|menga|iltimos|deb)\b", F)

DEFAULT_HOUR = 9  # sana aytilib, soat aytilmasa


@dataclass
class ParseResult:
    when: datetime | None      # eslatish vaqti (aware, mahalliy TZ)
    repeat: str | None         # None | daily | weekly | monthly | yearly
    text: str                  # vaqt iboralari olib tashlangan matn
    past: bool = False         # aniq aytilgan vaqt o'tib ketgan


def _num(token: str) -> float:
    t = token.lower().replace(",", ".")
    if t in NUM_WORDS:
        return NUM_WORDS[t]
    return float(t)


def add_months(dt: datetime, months: int) -> datetime:
    m = dt.month - 1 + months
    y = dt.year + m // 12
    m = m % 12 + 1
    d = min(dt.day, calendar.monthrange(y, m)[1])
    return dt.replace(year=y, month=m, day=d)


def next_occurrence(dt: datetime, repeat: str) -> datetime:
    if repeat == "daily":
        return dt + timedelta(days=1)
    if repeat == "weekly":
        return dt + timedelta(weeks=1)
    if repeat == "monthly":
        return add_months(dt, 1)
    if repeat == "yearly":
        return add_months(dt, 12)
    raise ValueError(repeat)


def _rel_delta(now: datetime, expr: str) -> tuple[datetime, bool]:
    """Nisbiy ifodani hisoblaydi. (natija, kun/hafta/oy birligi bormi)"""
    dt = now
    has_day_unit = False
    for num_s, unit in RE_REL_PAIR.findall(expr):
        n = _num(num_s)
        u = unit.lower()
        if u in ("daqiqa", "minut", "min"):
            dt += timedelta(minutes=n)
        elif u == "soat":
            dt += timedelta(hours=n)
        elif u == "kun":
            dt += timedelta(days=n); has_day_unit = True
        elif u == "hafta":
            dt += timedelta(weeks=n); has_day_unit = True
        elif u == "oy":
            dt = add_months(dt, int(n)) + timedelta(days=round((n % 1) * 30)); has_day_unit = True
        elif u == "yil":
            dt = add_months(dt, int(n * 12)); has_day_unit = True
    return dt, has_day_unit


def _adjust_hour(hour: int, period: str | None) -> int:
    if period is None or hour >= 12:
        return hour
    p = period.lower()
    if p in ("kechqurun", "kechki", "kechga", "tushdan keyin"):
        return hour + 12
    if p in ("tushda", "peshinda") and hour <= 6:
        return hour + 12
    if p in ("kechasi", "tunda") and hour >= 6:
        return hour + 12
    return hour


def parse(text: str, now: datetime) -> ParseResult | None:
    """Matndan vaqtni ajratib oladi. Vaqt topilmasa None qaytaradi."""
    s = text.translate(_APOS)
    spans: list[tuple[int, int]] = []

    def find(rx: re.Pattern):
        for m in rx.finditer(s):
            a, b = m.span()
            if all(b <= x or a >= y for x, y in spans):
                spans.append((a, b))
                return m
        return None

    repeat = None
    weekday = None
    the_date: date | None = None
    explicit_year = False
    day_offset = None
    hour = minute = None
    period = None
    rel = None

    m = find(RE_REPEAT)
    if m:
        repeat = {"kuni": "daily", "kun": "daily", "hafta": "weekly",
                  "oy": "monthly", "yil": "yearly"}[m.group(1).lower()]
    elif find(RE_REPEAT_PERIOD):
        repeat = "daily"

    m = find(RE_REL)
    if m:
        rel = m.group(1)
    else:
        m = find(RE_YARIM_UNIT)
        if m:
            rel = "yarim " + m.group(1)

    m = find(RE_TIME_SOAT)
    if m:
        hour = int(m.group(1)); minute = int(m.group(2) or 0)
        if m.group(3):
            minute = 30
    else:
        m = find(RE_TIME_BARE)
        if m:
            hour = int(m.group(1)); minute = int(m.group(2))

    m = find(RE_PERIOD)
    if m:
        period = m.group(1).lower()

    for rx in (RE_DATE_ISO, RE_DATE_TXT, RE_DATE_TXT2, RE_DATE_NUM):
        m = find(rx)
        if not m:
            continue
        try:
            if rx is RE_DATE_ISO:
                the_date = date(int(m.group(1)), int(m.group(2)), int(m.group(3))); explicit_year = True
            elif rx is RE_DATE_TXT:
                y = int(m.group(3)) if m.group(3) else now.year
                explicit_year = bool(m.group(3))
                the_date = date(y, MONTHS[m.group(2).lower()], int(m.group(1)))
            elif rx is RE_DATE_TXT2:
                the_date = date(now.year, MONTHS[m.group(1).lower()], int(m.group(2)))
            else:
                y = m.group(3)
                if y:
                    y = int(y); y = y + 2000 if y < 100 else y; explicit_year = True
                else:
                    y = now.year
                the_date = date(y, int(m.group(2)), int(m.group(1)))
        except ValueError:
            spans.pop()           # noto'g'ri sana (32-dekabr kabi) — e'tiborsiz
            continue
        break

    dom = None
    if the_date is None:
        m = find(RE_DAY_OF_MONTH)
        if m and 1 <= int(m.group(1)) <= 31:
            dom = int(m.group(1))

    m = find(RE_DAYWORD)
    if m:
        day_offset = DAYWORDS[m.group(1).lower()]

    m = find(RE_WEEKDAY)
    if m:
        weekday = WEEKDAYS[m.group(2).lower()]
        if m.group(1):
            repeat = "weekly"

    if not spans:
        return None

    # --- Vaqtni hisoblash ---
    if hour is not None:
        hour = _adjust_hour(hour, period)
        if not (0 <= hour <= 23 and 0 <= minute <= 59):
            return None
    elif period:
        hour, minute = PERIODS[period], 0

    tz = now.tzinfo
    past = False

    def at(d: date) -> datetime:
        h = DEFAULT_HOUR if hour is None else hour
        mi = 0 if minute is None else minute
        return datetime.combine(d, time(h, mi), tzinfo=tz)

    if rel:
        when, day_unit = _rel_delta(now, rel)
        if day_unit and hour is not None:
            when = when.replace(hour=hour, minute=minute, second=0, microsecond=0)
    elif the_date:
        when = at(the_date)
        if when <= now:
            if explicit_year:
                past = True
            else:
                when = when.replace(year=when.year + 1)
    elif dom is not None:
        base = at(now.date().replace(day=1))
        when = base.replace(day=min(dom, calendar.monthrange(base.year, base.month)[1]))
        if when <= now:
            nxt = add_months(base, 1)
            when = nxt.replace(day=min(dom, calendar.monthrange(nxt.year, nxt.month)[1]))
    elif day_offset is not None:
        when = at(now.date() + timedelta(days=day_offset))
        if when <= now:
            past = True
    elif weekday is not None:
        when = at(now.date() + timedelta(days=(weekday - now.weekday()) % 7))
        if when <= now:
            when += timedelta(weeks=1)
    elif hour is not None or repeat:
        when = at(now.date())
        while when <= now:
            when = next_occurrence(when, repeat or "daily")
    else:
        when = None

    # --- Qolgan matn ---
    rest = s
    for a, b in sorted(spans, reverse=True):
        rest = rest[:a] + " " + rest[b:]
    rest = RE_FILLER.sub(" ", rest)
    rest = re.sub(r"\s+", " ", rest).strip(" ,.;:-–—!?\n\t")
    if rest:
        rest = rest[0].upper() + rest[1:]

    if when is not None:
        when = when.replace(second=0, microsecond=0) if rel is None else when.replace(microsecond=0)
    return ParseResult(when=when, repeat=repeat, text=rest, past=past)


# ---------------- Formatlash ----------------
MONTH_NAMES = ["yanvar", "fevral", "mart", "aprel", "may", "iyun", "iyul",
               "avgust", "sentabr", "oktabr", "noyabr", "dekabr"]
WEEKDAY_NAMES = ["dushanba", "seshanba", "chorshanba", "payshanba", "juma", "shanba", "yakshanba"]
REPEAT_NAMES = {"daily": "har kuni", "weekly": "har hafta", "monthly": "har oy", "yearly": "har yili"}


def format_dt(dt: datetime, now: datetime | None = None) -> str:
    s = f"{dt.day}-{MONTH_NAMES[dt.month - 1]}"
    if now is None or dt.year != now.year:
        s += f" {dt.year}"
    s += f", {WEEKDAY_NAMES[dt.weekday()]}, soat {dt:%H:%M}"
    return s


def format_left(dt: datetime, now: datetime) -> str:
    sec = int((dt - now).total_seconds())
    if sec < 60:
        return "1 daqiqadan kam"
    mins = sec // 60
    d, rem = divmod(mins, 1440)
    h, mi = divmod(rem, 60)
    parts = []
    if d:
        parts.append(f"{d} kun")
    if h:
        parts.append(f"{h} soat")
    if mi and not d:
        parts.append(f"{mi} daqiqa")
    return " ".join(parts) or "1 daqiqa"
