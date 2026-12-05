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
    "bir yarim": 1.5, "ikki yarim": 2.5, "uch yarim": 3.5,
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
    r"(?:keyin|so'ng|song|o'tib|otib|o'tgach|ichida)\b", F)
_REL_ITEM = rf"(?:{_NUM}\s*{_UNIT}\s+)*{_NUM}(?:\s*{_UNIT})?"
_SEP = r"\s*(?:,|\bva\b|\bhamda\b)\s*"
# "3, 7, 14 va 30 kundan keyin", "10 daqiqa, 1 soat va 1 kundan keyin"
RE_REL_LIST = re.compile(
    rf"\b((?:{_REL_ITEM}{_SEP})+{_NUM}\s*{_UNIT})(?:dan|tan|lardan)?\s*"
    r"(?:keyin|so'ng|song|o'tib|otib|o'tgach|ichida)\b", F)
# "ikki kunda", "1 soatda", "10 minutda" (= shuncha vaqtdan keyin)
RE_REL_DA = re.compile(rf"\b({_NUM}\s*{_UNIT})da\b", F)
RE_REL_PAIR = re.compile(rf"({_NUM})\s*({_UNIT})", F)
RE_YARIM_UNIT = re.compile(rf"\byarim\s*({_UNIT})(?:dan)?\s*(?:keyin|so'ng|o'tib|ichida)\b", F)
RE_TIME_SOAT = re.compile(
    r"\bsoat\s*(\d{1,2})(?:[:.](\d{2}))?(\s+yarim\w*)?(?:\s*-?\s*(?:da|ga|larda|lar))?\b", F)
RE_TIME_SOATLAR = re.compile(r"\b(\d{1,2})(?:[:.](\d{2}))?\s*-?\s*soatlar(?:da|ga|i)\b", F)
RE_TIME_BARE = re.compile(r"\b(\d{1,2}):(\d{2})(?:\s*-?\s*(?:da|ga|larda))?\b", F)
RE_TIME_EXTRA = re.compile(r"(?:\bva\b|,)\s*(\d{1,2})(?:[:.](\d{2}))?\s*-?\s*(?:da|ga)\b", F)
RE_PERIOD_NUM = re.compile(
    rf"\b({_PERIOD})\s+(\d{{1,2}})(?:[:.](\d{{2}}))?\s*-?\s*(?:da|ga|larda)\b", F)
RE_PERIOD = re.compile(rf"\b({_PERIOD})\b", F)
RE_DATE_ISO = re.compile(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b")
RE_DATE_TXT = re.compile(rf"\b(\d{{1,2}})\s*[-–]?\s*({_MON})\w*(?:\s+(\d{{4}})(?:\s*-?\s*yil\w*)?)?", F)
RE_DATE_TXT2 = re.compile(rf"\b({_MON})\s+(\d{{1,2}})\b(?:\s*-?\s*(?:da|ga|kuni))?", F)
RE_DATE_NUM = re.compile(r"\b(\d{1,2})[./](\d{1,2})(?:[./](\d{2,4}))?\b(?:\s*-?\s*(?:da|ga))?")
RE_DAY_OF_MONTH = re.compile(r"\b(\d{1,2})(?:\s*-?\s*sana\w*|\s*-?\s*kunlar(?:da|i\w*)|-kuni\w*)", F)
RE_DAYWORD = re.compile(r"\b(ertadan keyin|bugun|ertasiga|ertaga|indinga|indin)\w*", F)
RE_WEEKDAY = re.compile(rf"\b(har\s+)?({_WD})(?:\s+kuni\w*|ga|da|dagi)?\b", F)
RE_FILLER = re.compile(
    r"\b(eslatib\s+qo'y\w*|eslatib\s+tur\w*|eslatib\s+yubor\w*|"
    r"eslat(?:ing(?:iz)?|gin|sang(?:iz)?|asan\w*|arsan\w*)?|menga|iltimos|deb)\b", F)

DEFAULT_HOUR = 9  # sana aytilib, soat aytilmasa


@dataclass
class ParseResult:
    whens: list[datetime]      # kelajakdagi eslatish vaqtlari (aware, mahalliy TZ)
    repeat: str | None         # None | daily | weekly | monthly | yearly
    text: str                  # vaqt iboralari olib tashlangan matn
    past: bool = False         # aytilgan vaqt(lar)ning hammasi o'tib ketgan
    skipped: int = 0           # nechtasi o'tib ketgani uchun tashlab yuborildi

    @property
    def when(self) -> datetime | None:
        return self.whens[0] if self.whens else None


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


def _expand_rel_list(expr: str) -> list[str]:
    """ "3, 7 va 14 kun" -> ["3 kun", "7 kun", "14 kun"]; birligi yo'q songa o'ngdagi birlik beriladi."""
    items = [i for i in re.split(_SEP, expr, flags=F) if i.strip()]
    out, carry = [], None
    for item in reversed(items):
        pairs = RE_REL_PAIR.findall(item)
        if pairs:
            carry = pairs[-1][1]
            out.append(item)
        elif carry:
            out.append(f"{item} {carry}")
    return out[::-1]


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
    """Matndan vaqt(lar)ni ajratib oladi. Vaqt topilmasa None qaytaradi.
    Bir gapda bir nechta vaqt bo'lishi mumkin: "ertaga va indinga",
    "3 kundan keyin, 5 kundan keyin", "har kuni soat 8 va 20da"."""
    s = text.translate(_APOS)
    spans: list[tuple[int, int]] = []

    def free(a, b):
        return all(b <= x or a >= y for x, y in spans)

    def find_all(rx: re.Pattern):
        out = []
        for m in rx.finditer(s):
            if free(*m.span()):
                spans.append(m.span())
                out.append(m)
        return out

    # --- Takrorlash ---
    repeat = None
    m = find_all(RE_REPEAT)
    if m:
        repeat = {"kuni": "daily", "kun": "daily", "hafta": "weekly",
                  "oy": "monthly", "yil": "yearly"}[m[0].group(1).lower()]
    elif find_all(RE_REPEAT_PERIOD):
        repeat = "daily"

    # --- Nisbiy vaqtlar ---
    rels = [r for m in find_all(RE_REL_LIST) for r in _expand_rel_list(m.group(1))]
    rels += [m.group(1) for m in find_all(RE_REL)]
    rels += [m.group(1) for m in find_all(RE_REL_DA)]
    rels += ["yarim " + m.group(1) for m in find_all(RE_YARIM_UNIT)]

    # --- Soatlar: (soat, daqiqa, aniq_24_soat_formatmi) ---
    raw_times: list[tuple[int, int, bool]] = []
    for m in find_all(RE_TIME_SOAT):
        raw_times.append((int(m.group(1)), 30 if m.group(3) else int(m.group(2) or 0),
                          m.group(1).startswith("0")))
    for m in find_all(RE_TIME_SOATLAR):
        raw_times.append((int(m.group(1)), int(m.group(2) or 0), m.group(1).startswith("0")))
    for m in find_all(RE_TIME_BARE):
        raw_times.append((int(m.group(1)), int(m.group(2)), m.group(1).startswith("0")))

    periods = []
    for m in find_all(RE_PERIOD_NUM):
        periods.append(m.group(1).lower())
        raw_times.append((int(m.group(2)), int(m.group(3) or 0), False))
    periods += [m.group(1).lower() for m in find_all(RE_PERIOD)]

    # --- Sanalar ---
    dates: list[tuple[date, bool]] = []          # (sana, yil aniq aytilganmi)
    for rx in (RE_DATE_ISO, RE_DATE_TXT, RE_DATE_TXT2, RE_DATE_NUM):
        for m in rx.finditer(s):
            if not free(*m.span()):
                continue
            try:
                if rx is RE_DATE_ISO:
                    d, ey = date(int(m.group(1)), int(m.group(2)), int(m.group(3))), True
                elif rx is RE_DATE_TXT:
                    ey = bool(m.group(3))
                    d = date(int(m.group(3) or now.year), MONTHS[m.group(2).lower()], int(m.group(1)))
                elif rx is RE_DATE_TXT2:
                    d, ey = date(now.year, MONTHS[m.group(1).lower()], int(m.group(2))), False
                else:
                    y = m.group(3)
                    ey = bool(y)
                    y = int(y) if y else now.year
                    y = y + 2000 if y < 100 else y
                    d = date(y, int(m.group(2)), int(m.group(1)))
            except ValueError:
                continue                              # 32-dekabr kabi — e'tiborsiz
            spans.append(m.span())
            dates.append((d, ey))

    if raw_times:                                     # "soat 8 va 20da"
        for m in find_all(RE_TIME_EXTRA):
            raw_times.append((int(m.group(1)), int(m.group(2) or 0), False))

    doms = [] if dates else [int(m.group(1)) for m in find_all(RE_DAY_OF_MONTH) if 1 <= int(m.group(1)) <= 31]
    offsets = [DAYWORDS[m.group(1).lower()] for m in find_all(RE_DAYWORD)]
    weekdays = []
    for m in find_all(RE_WEEKDAY):
        weekdays.append(WEEKDAYS[m.group(2).lower()])
        if m.group(1):
            repeat = "weekly"

    if not spans:
        return None

    # --- Soatlarni aniqlash ---
    period0 = periods[0] if periods else None
    times: list[tuple[int, int]] = []
    for h, mi, is24 in raw_times:
        if period0:
            h = _adjust_hour(h, period0)
        elif not is24 and 1 <= h <= 6:
            h += 12                     # "soat 3da" -> 15:00 (kunduzi deb hisoblaymiz)
        if not (0 <= h <= 23 and 0 <= mi <= 59):
            return None
        times.append((h, mi))
    if not times and periods:
        times = [(PERIODS[p], 0) for p in periods]   # "ertalab va kechqurun"
    times = sorted(set(times))
    day_times = times or [(DEFAULT_HOUR, 0)]

    tz = now.tzinfo

    def at(d: date, t: tuple[int, int]) -> datetime:
        return datetime.combine(d, time(*t), tzinfo=tz)

    whens: list[datetime] = []
    if rels:
        for rel in rels:
            w, day_unit = _rel_delta(now, rel)
            if day_unit and times:
                whens += [w.replace(hour=h, minute=mi, second=0, microsecond=0) for h, mi in times]
            else:
                whens.append(w.replace(second=0, microsecond=0))
    elif dates or doms or offsets or weekdays:
        for t in day_times:
            for d, explicit_year in dates:
                w = at(d, t)
                if w <= now and not explicit_year:
                    w = w.replace(year=w.year + 1)
                whens.append(w)                       # o'tgan bo'lsa pastda saralanadi
            for dom in doms:
                base = at(now.date().replace(day=1), t)
                w = base.replace(day=min(dom, calendar.monthrange(base.year, base.month)[1]))
                if w <= now:
                    nxt = add_months(base, 1)
                    w = nxt.replace(day=min(dom, calendar.monthrange(nxt.year, nxt.month)[1]))
                whens.append(w)
            for off in offsets:
                whens.append(at(now.date() + timedelta(days=off), t))
            for wd in weekdays:
                w = at(now.date() + timedelta(days=(wd - now.weekday()) % 7), t)
                if w <= now:
                    w += timedelta(weeks=1)
                whens.append(w)
    elif times or repeat:
        for t in day_times:
            w = at(now.date(), t)
            while w <= now:
                w = next_occurrence(w, repeat or "daily")
            whens.append(w)

    whens = sorted(set(whens))
    future = [w for w in whens if w > now]
    skipped = len(whens) - len(future)

    # --- Qolgan matn ---
    rest = s
    for a, b in sorted(spans, reverse=True):
        rest = rest[:a] + "\x00" + rest[b:]
    rest = re.sub(r"(?:[\s,;]*(?:\b(?:va|hamda|yana)\b)?[\s,;]*\x00)+", " ", rest, flags=F)
    rest = RE_FILLER.sub(" ", rest)
    rest = re.sub(r"\s+", " ", rest).strip(" ,.;:-–—!?\n\t")
    rest = re.sub(r"(?:[\s,]+\b(?:endi|shuni|buni|shu|va)\b)+$", "", rest, flags=F).strip(" ,.;:-–—!?")
    if rest:
        rest = rest[0].upper() + rest[1:]

    return ParseResult(whens=future, repeat=repeat, text=rest,
                       past=bool(whens) and not future, skipped=skipped)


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


def clean_text(text: str) -> str:
    """ "menga kitob qaytarishni eslat" -> "Kitob qaytarishni" """
    rest = RE_FILLER.sub(" ", text.translate(_APOS))
    rest = re.sub(r"\s+", " ", rest).strip(" ,.;:-–—!?\n\t")
    return (rest[0].upper() + rest[1:]) if rest else text.strip()


# ---------------- Qisqa formatlar (bot xabarlari uchun) ----------------
def short_when(dt: datetime, now: datetime) -> str:
    """ "Bugun, 21:15" / "Ertaga, 09:00" / "Seshanba, 8-dekabr, 19:03" """
    days = (dt.date() - now.date()).days
    hm = f"{dt:%H:%M}"
    if days == 0:
        return f"Bugun, {hm}"
    if days == 1:
        return f"Ertaga, {hm}"
    if days == 2:
        return f"Indinga, {hm}"
    d = f"{dt.day}-{MONTH_NAMES[dt.month - 1]}"
    if dt.year != now.year:
        d += f" {dt.year}"
    return f"{WEEKDAY_NAMES[dt.weekday()].capitalize()}, {d}, {hm}"


def repeat_label(whens: list[datetime], repeat: str) -> str:
    """ "Har kuni, 08:00 va 20:00" / "Har dushanba, 10:00" / "Har oy 12-sanada, 10:00" """
    def join(items):
        items = list(dict.fromkeys(items))
        return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " va " + items[-1]

    times = join(sorted(f"{w:%H:%M}" for w in whens))
    if repeat == "daily":
        return f"Har kuni, {times}"
    if repeat == "weekly":
        days = join(WEEKDAY_NAMES[i] for i in sorted({w.weekday() for w in whens}))
        return f"Har {days}, {times}"
    if repeat == "monthly":
        return f"Har oy {join(str(d) for d in sorted({w.day for w in whens}))}-sanada, {times}"
    if repeat == "yearly":
        return f"Har yili {join(f'{w.day}-{MONTH_NAMES[w.month - 1]}' for w in sorted(whens))}, {times}"
    return times
