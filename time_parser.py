"""
Eslatma matnidan vaqtni ajratib oluvchi parser.

Tushunadi: o'zbekcha (lotin va kirill), ruscha asosiy iboralar, shevadagi va
xato yozilgan so'zlar ("kegin", "kunnan", "ertga"), so'z bilan yozilgan sonlar
("o'n ikkida", "bir yarim soat"), bir nechta vaqt ("ertaga va indinga"),
takrorlanish ("har kuni", "har 3 soatda", "ish kunlari", "kun ora").

Ishlash tartibi:
  1. Matn "normallashtiriladi" (kirill -> lotin, ruscha -> o'zbekcha, sonlar -> raqam).
     Har bir belgining asl matndagi o'rni saqlanadi.
  2. Normallashgan matndan vaqt iboralari topiladi.
  3. Topilgan iboralar ASL matndan olib tashlanadi — eslatma matni foydalanuvchi
     yozgan yozuvda (lotin/kirill/rus) qoladi.
"""
from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

F = re.IGNORECASE


# =====================================================================
# 1. Normallashtirish (asl matndagi o'rinlar saqlanadi)
# =====================================================================
class _Norm:
    def __init__(self, text: str):
        self.orig = text
        self.s = text
        self.st = list(range(len(text)))          # normallashgan belgi -> asl boshlanishi
        self.en = list(range(1, len(text) + 1))   # normallashgan belgi -> asl oxiri

    def chars(self, fn):
        out, st, en = [], [], []
        for i in range(len(self.s)):
            r = fn(self.s, i)
            if not r:
                if en:
                    en[-1] = self.en[i]            # o'chgan belgi oldingisiga qo'shiladi
                continue
            out.append(r)
            st += [self.st[i]] * len(r)
            en += [self.en[i]] * len(r)
        self.s, self.st, self.en = "".join(out), st, en

    def sub(self, pattern, repl):
        rx = re.compile(pattern, F) if isinstance(pattern, str) else pattern
        out, st, en, pos, changed = [], [], [], 0, False
        for m in rx.finditer(self.s):
            a, b = m.span()
            if a == b:
                continue
            r = repl(m) if callable(repl) else m.expand(repl)
            out.append(self.s[pos:a]); st += self.st[pos:a]; en += self.en[pos:a]
            oa, ob = self.st[a], self.en[b - 1]
            out.append(r); st += [oa] * len(r); en += [ob] * len(r)
            pos, changed = b, True
        if changed:
            out.append(self.s[pos:]); st += self.st[pos:]; en += self.en[pos:]
            self.s, self.st, self.en = "".join(out), st, en

    def orig_span(self, a: int, b: int) -> tuple[int, int]:
        return self.st[a], self.en[b - 1]


_CYR = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "yo", "ж": "j",
    "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m", "н": "n", "о": "o",
    "п": "p", "р": "r", "с": "s", "т": "t", "у": "u", "ф": "f", "х": "x", "ц": "ts",
    "ч": "ch", "ш": "sh", "щ": "sh", "ъ": "'", "ы": "i", "ь": "", "э": "e", "ю": "yu",
    "я": "ya", "ў": "o'", "қ": "q", "ғ": "g'", "ҳ": "h",
}
_APOS_CHARS = "‘’ʻʼ`´"
_VOWELS = "аеёиоуэюяўaeiou"


def _translit(s: str, i: int) -> str:
    c = s[i].lower()
    if c in _APOS_CHARS:
        return "'"
    if c == "е" and (i == 0 or not s[i - 1].isalpha() or s[i - 1].lower() in _VOWELS):
        return "ye"
    return _CYR.get(c, c)


_U = {"bir": 1, "ikki": 2, "uch": 3, "to'rt": 4, "besh": 5, "olti": 6, "yetti": 7, "sakkiz": 8, "to'qqiz": 9}
_T = {"o'n": 10, "yigirma": 20, "o'ttiz": 30, "qirq": 40, "ellik": 50,
      "oltmish": 60, "yetmish": 70, "sakson": 80, "to'qson": 90}
_RU_NUM = {"odin": 1, "odnu": 1, "odna": 1, "dva": 2, "dve": 2, "tri": 3, "chetire": 4,
           "pyat": 5, "shest": 6, "sem": 7, "vosem": 8, "devyat": 9, "desyat": 10,
           "pyatnadtsat": 15, "dvadtsat": 20, "tridtsat": 30, "sorok": 40}
_RU_UNIT = [("minut", "minut"), ("min", "minut"), ("chas", "soat"), ("sutk", "kun"), ("sutok", "kun"),
            ("den", "kun"), ("dnya", "kun"), ("dney", "kun"), ("nedel", "hafta"),
            ("mesyats", "oy"), ("god", "yil"), ("let", "yil")]
_WDS = "dushanba|seshanba|chorshanba|payshanba|juma|shanba|yakshanba"


_MONTHS_LAST = ["yanvar", "fevral", "mart", "aprel", "may", "iyun", "iyul", "avgust",
                "sentyabr", "sentabr", "oktyabr", "oktabr", "noyabr", "dekabr"]


def _month_last(name: str) -> int:
    return calendar.monthrange(2027, MONTHS[name.lower()])[1]


def _times_a_day(k: int) -> str:
    hours = {2: [9, 21], 3: [8, 14, 20], 4: [8, 12, 16, 20], 5: [8, 11, 14, 17, 20], 6: [7, 10, 13, 16, 19, 22]}[k]
    parts = [f"{h}da" for h in hours]
    return "har kuni soat " + ", ".join(parts[:-1]) + " va " + parts[-1]


def _ru_unit(word: str) -> str:
    for k, v in _RU_UNIT:
        if word.startswith(k):
            return v
    return word


def _num_word(m: re.Match) -> str:
    t, u, u2 = m.group(1), m.group(2), m.group(3)
    return str(_T[t] + (_U[u] if u else 0)) if t else str(_U[u2])


_NUM_WORD_RX = re.compile(
    rf"\b(?:({'|'.join(_T)})(?:\s+({'|'.join(_U)}))?|({'|'.join(_U)}))(?:i?nchi)?(?=(?:da|dan|ta|tasi|larda|lar)?\b)", F)

# (naqsh, almashtirish) — tartib muhim
_REPLACEMENTS: list[tuple[str, object]] = [
    # --- sonlar ---
    (_NUM_WORD_RX, _num_word),
    (rf"\b({'|'.join(_RU_NUM)})\b", lambda m: str(_RU_NUM[m.group(1).lower()])),
    (r"\b(\d+)\s+yarim(?=\s*(?:soat|kun|hafta|oy|yil|daqiqa|minut))", r"\1.5"),
    (r"\b(\d{1,2})\s*-?\s*(?:chi|nchi|inchi)\b", r"\1"),
    (r"\b(?:biroz|1\s*ozdan|sal)\s*(?:dan)?\s*keyin\b", "15 minutdan keyin"),
    (r"\b1\s+necha\s+(daqiqa|minut)dan\s+keyin\b", "5 minutdan keyin"),
    (r"\b1\s+necha\s+soatdan\s+keyin\b", "2 soatdan keyin"),
    (r"\b1\s+necha\s+kundan\s+keyin\b", "3 kundan keyin"),
    # --- ruscha ---
    (r"\bponedel\w*", "dushanba"), (r"\bvtornik\w*", "seshanba"), (r"\bsred(?:a|u|y|am)\b", "chorshanba"),
    (r"\bchetverg\w*", "payshanba"), (r"\bpyatnits\w*", "juma"), (r"\bsubbot\w*", "shanba"),
    (r"\bvoskres\w*", "yakshanba"),
    (r"\bcherez\s+(?:(\d+(?:[.,]\d+)?|pol)\s*)?(minut\w*|min|chas\w*|sutk\w*|sutok|den|dnya|dney|nedel\w*|mesyats\w*|god\w*|let)\b",
     lambda m: f"{'0.5' if (m.group(1) or '').lower() == 'pol' else (m.group(1) or '1')} {_ru_unit(m.group(2).lower())}dan keyin"),
    (r"\bkajd\w*\s+(\d+)\s+(minut\w*|chas\w*|dnya|dney|den|nedel\w*|mesyats\w*)",
     lambda m: f"har {m.group(1)} {_ru_unit(m.group(2).lower())}da"),
    (r"\bkajd\w*\s+chas\b", "har soatda"),
    (r"\b(?:kajd\w*\s+den|yejednevno)\b", "har kuni"),
    (r"\b(?:kajd\w*\s+nedel\w*|yejenedelno)\b", "har hafta"),
    (r"\b(?:kajd\w*\s+mesyats\w*|yejemesyachno)\b", "har oy"),
    (r"\bkajd\w*\s+god\w*", "har yil"),
    (r"\bkajd\w*\s+utro\b", "har ertalab"), (r"\bkajd\w*\s+vecher\b", "har kechqurun"),
    (rf"\b(?:kajd\w*|po)\s+({_WDS})", r"har \1"),
    (rf"\bvo?\s+({_WDS})\b", r"\1"),
    (r"\bposlezavtra\b", "indinga"), (r"\bzavtra\b", "ertaga"),
    (r"\bsegodnya\b", "bugun"), (r"\bvchera\b", "kecha"),
    (r"\bv\s+(\d{1,2})(?::(\d{2}))?\s+dnya\b", lambda m: f"soat {m.group(1)}:{m.group(2) or '00'} tushdan keyin"),
    (r"\bv\s+(\d{1,2})(?::(\d{2}))?\b(?!\s*(?:minut|chas|den|dnya|dney|god|let|nedel|mesyats|chisl|[.:/]))",
     lambda m: f"soat {m.group(1)}" + (f":{m.group(2)}" if m.group(2) else "")),
    (r"\b(?:utrom|utra)\b", "ertalab"), (r"\b(?:vecherom|vechera)\b", "kechqurun"),
    (r"\b(?:dnyom|dnem)\b", "tushda"), (r"\b(?:nochyu|nochi)\b", "kechasi"),
    (r"\b(\d{1,2})\s*-?\s*(?:go\s+)?chisl\w*", r"\1-sanada"),
    (r"\bna\s+(ertaga|indinga|bugun)\b", r"\1"),
    # --- xato yozilgan / sheva ---
    (r"\b(?:kegin|keyn|kiyin|kiyn|kein|keyiin|kegn|keyin+)\b", "keyin"),
    (r"\b(soat|minut|kun|daqiqa|hafta|oy|yil)(?:tan|nan|dn)\b", r"\1dan"),
    (r"\bdaqiq(dan|da)\b", r"daqiqa\1"), (r"\bdaq\b", "daqiqa"),
    (r"\b(?:ertga|ertag)\b", "ertaga"),
    (r"\berta\b(?=\s+(?:soat|\d|ertalab|kechqurun|tushda|kechki|tushdan))", "ertaga"),
    (r"\b(?:indiga|indinda)\b", "indinga"),
    # "kelasi kuni/hafta/oy/yil" = aynan 1 kun/hafta/oy/yildan keyin ("kelasi hafta seshanba" bundan mustasno)
    (rf"\b(?:keyingi|kelasi|kelgusi|kelayotgan)\s+(kun|hafta|oy|yil)\w*+(?!\s+(?:{_WDS})\b)", r"1 \1dan keyin"),
    (r"\bertasi\s+kun(?:i|ga|da)?\b", "ertaga"),
    (r"\bkech\s+soat\b", "kechqurun soat"),
    (r"\btushki\b", "tushda"), (r"\b(?:abet|obed)(?:da)?\b", "tushda"),
    (r"\bertalabki\b", "ertalab"), (r"\bkechqurungi\b", "kechqurun"),
    (r"\bhar\s+kech\b", "har kechqurun"),
    (r"\bishdan\s+(?:chiqqach|chiqib|so'ng|qaytgach)\b", "ishdan keyin"),
    # --- sinonimlar ---
    (r"\bkun\s+ora\b", "har 2 kunda"),
    (r"\b(?:kuniga|kunda)\s+1\s*(?:marta|mahal)?\b", "har kuni"),
    (r"\b(?:haftasiga|haftada)\s+1\s*(?:marta)?\b", "har hafta"),
    (r"\b(?:oyiga|oyda)\s+1\s*(?:marta)?\b", "har oy"),
    (r"\b(?:yiliga|yilda)\s+1\s*(?:marta)?\b", "har yil"),
    (r"\bhafta\s+oxiri\w*", "shanba"),
    (r"\b(?:har\s+)?dam\s+olish\s+kunlari\w*|\bhar\s+dam\s+olish\s+kuni\w*", "har shanba va yakshanba"),
    (r"\bdam\s+olish\s+kuni\w*", "shanba"),
    (r"\b(?:har\s+)?ish\s+kunlari\w*", "har dushanba, seshanba, chorshanba, payshanba va juma"),
    (r"\b(har\s+)?oy(?:ning)?\s+oxiri\w*", lambda m: ("har oy " if m.group(1) else "") + "31-sanada"),
    (r"\b(har\s+)?oy(?:ning)?\s+boshi\w*", lambda m: ("har oy " if m.group(1) else "") + "1-sanada"),
    (r"\byil\s+oxiri\w*", "31-dekabr"),
    (rf"\b({'|'.join(_MONTHS_LAST)})\w*\s+oxiri\w*", lambda m: f"{_month_last(m.group(1))}-{m.group(1).lower()}"),
    (rf"\b({'|'.join(_MONTHS_LAST)})\w*\s+boshi\w*", r"1-\1"),
    (r"\byangi\s+yilda\b", "1-yanvar"),
    (rf"\b({'|'.join(_MONTHS_LAST)})\s+oyi\w*", r"1-\1"),
    (r"\bhaftaning\s+har\b", "har"),
    (r"\bshu\s+oy(?:ning)?\s+(\d{1,2})", r"\1"),
    (r"\b(?:kuniga|kunda)\s+([2-6])\s*(?:marta|mahal)\b", lambda m: _times_a_day(int(m.group(1)))),
]
_REPLACEMENTS = [(re.compile(p, F) if isinstance(p, str) else p, r) for p, r in _REPLACEMENTS]


def _normalize(text: str) -> _Norm:
    n = _Norm(text)
    n.chars(_translit)
    for rx, repl in _REPLACEMENTS:
        n.sub(rx, repl)
    return n


# =====================================================================
# 2. Vaqt iboralari
# =====================================================================
_NUM = r"(?:\d+(?:[.,]\d+)?|yarim)"
_UNIT = r"(?:daqiqa|minut|min|soat|kun|hafta|oy|yil)"
_AFTER = r"(?:keyin|so'ng|song|o'tib|otib|o'tgach|ichida)"

MONTHS = {
    "yanvar": 1, "fevral": 2, "mart": 3, "aprel": 4, "may": 5, "iyun": 6,
    "iyul": 7, "avgust": 8, "sentyabr": 9, "sentabr": 9, "oktyabr": 10,
    "oktabr": 10, "noyabr": 11, "dekabr": 12,
}
_MON = "|".join(MONTHS)
WEEKDAYS = {"yakshanba": 6, "chorshanba": 2, "payshanba": 3, "dushanba": 0,
            "seshanba": 1, "shanba": 5, "juma": 4}
_WD = "|".join(WEEKDAYS)
PERIODS = {"tushlikdan keyin": 14, "tushdan keyin": 15, "nonushtadan keyin": 9, "nonushtada": 8,
           "kechki ovqatdan keyin": 20, "uyqudan oldin": 22, "yotishdan oldin": 22, "ishdan keyin": 18,
           "yarim tunda": 0, "tushlikda": 13, "ertalab": 9, "tongda": 7, "tong": 7, "tushda": 13,
           "peshinda": 13, "kechqurun": 19, "kechki": 19, "kechga": 19,
           "kechasi": 22, "tunda": 23}
_PERIOD = "|".join(re.escape(p) for p in PERIODS)
DAYWORDS = {"bugun": 0, "ertaga": 1, "ertasiga": 1, "indinga": 2, "indin": 2,
            "ertadan keyin": 2, "kecha": -1}
_NEXT = r"(?:keyingi|kelasi|kelgusi|kelayotgan)"

RE_REPEAT_EVERY = re.compile(
    rf"\bhar\s+(?:({_NUM})\s*(daqiqa|minut|soat|kun|hafta|oy)|(soat|daqiqa|minut))\w*", F)
RE_REPEAT = re.compile(r"\bhar\s*(kuni|kun|hafta|oy|yil)\w*", F)
RE_REPEAT_PERIOD = re.compile(rf"\bhar\s+(?=(?:{_PERIOD}))", F)

_REL_ITEM = rf"(?:{_NUM}\s*{_UNIT}\s+)*{_NUM}(?:\s*{_UNIT})?"
_SEP = r"\s*(?:,|\bva\b|\bhamda\b)\s*"
RE_REL_LIST = re.compile(rf"\b((?:{_REL_ITEM}{_SEP})+{_NUM}\s*{_UNIT})(?:dan|lardan)?\s*{_AFTER}\b", F)
RE_REL = re.compile(rf"\b((?:{_NUM}\s*{_UNIT}\s+)*{_NUM}\s*{_UNIT})(?:dan|lardan)?\s*{_AFTER}\b", F)
RE_REL_DA = re.compile(rf"\b({_NUM}\s*{_UNIT})da\b", F)
RE_REL_SUFFIX = re.compile(rf"\b({_NUM}\s*{_UNIT})(?:dan|ga)\b", F)
RE_REL_BARE = re.compile(rf"^\s*({_NUM}\s*(?:daqiqa|minut|min|soat))\s*$", F)
RE_REL_PAIR = re.compile(rf"({_NUM})\s*({_UNIT})", F)

_SFX = (r"(?:\s*-?\s*(?:da|ga|larda|lar|(?:lar)?dan\s+(?:keyin|so'ng)|"
        r"dan\s+(?:soat\s+)?\d{1,2}(?:[:.]\d{2})?\s*-?\s*gacha))?")
RE_TIME_SOAT = re.compile(rf"\bsoat\s*(\d{{1,2}})(?:[:.](\d{{2}}))?(\s+yarim\w*)?{_SFX}\b", F)
RE_TIME_SOATLAR = re.compile(r"\b(\d{1,2})(?:[:.](\d{2}))?\s*-?\s*soatlar(?:da|ga|i)\b", F)
RE_PERIOD_NUM = re.compile(rf"\b({_PERIOD})\s+(\d{{1,2}})(?:[:.](\d{{2}}))?(\s+yarim\w*)?\s*-?\s*(?:da|ga|larda)\b", F)
_MONTH_ANY = "(?:" + "|".join(MONTHS) + ")"
# Sana oraliqlari — boshlanish sanasi olinadi
RE_DATE_RANGE_TXT = re.compile(      # "10-dekabrdan 15-dekabrgacha", "10 dan 15 gacha dekabr"
    rf"\b(\d{{1,2}})\s*-?\s*(?:({_MON})\w*?)?\s*-?\s*dan\s+\d{{1,2}}\s*-?\s*(?:({_MON})\w*?)?\s*-?\s*gacha\b(?:\s+({_MON})\w*)?", F)
RE_DATE_RANGE_MON = re.compile(      # "dekabrning 10dan 15gacha"
    rf"\b({_MON})\w*\s+(\d{{1,2}})\s*-?\s*dan\s+\d{{1,2}}\s*-?\s*gacha\b", F)
RE_DATE_RANGE_NUM = re.compile(      # "10.12 dan 15.12 gacha"
    r"(?<![\d.:/+\-])\b(\d{1,2})[./](\d{2})(?:[./](\d{4}))?\s*-?\s*dan\s+\d{1,2}[./]\d{2}(?:[./]\d{4})?\s*-?\s*gacha\b", F)
RE_TIME_RANGE = re.compile(      # "10dan 11gacha", "9:30 dan 11 gacha" — boshlanish vaqti olinadi
    rf"(?<![\d.:/+\-])\b([01]?\d|2[0-3])(?::(\d{{2}}))?\s*-?\s*dan\s+(?:soat\s+)?"
    rf"(?:[01]?\d|2[0-3])(?::\d{{2}})?\s*-?\s*gacha\b(?!\s+(?:{_MON}))", F)
RE_TIME_COLON = re.compile(r"\b(\d{1,2}):(\d{2})(?:\s*-?\s*(?:da|ga|larda))?\b", F)
RE_TIME_YARIM = re.compile(r"\b(\d{1,2})\s+yarim(?:da|ga|larda)\b", F)
RE_TIME_LARDA = re.compile(r"\b(\d{1,2})(?:[:.](\d{2}))?\s*-?\s*lar(?:da|ga)\b", F)
RE_TIME_DOT = re.compile(r"(?<![\d.:/+\-])\b(\d{1,2})\.(\d{2})\s*-?\s*(?:da|ga)\b", F)
RE_TIME_EXTRA = re.compile(
    r"(?:\bva\b|,)\s*(\d{1,2})(?:[:.](\d{2}))?(?:\s*-?\s*(?:da|ga)\b|(?=\s*(?:,|\bva\b)\s*\d))", F)
RE_TIME_OR = re.compile(r"\byoki\s+(?:soat\s+)?\d{1,2}(?:[:.]\d{2})?\s*-?\s*(?:da|ga)\b", F)
RE_TIME_ADJ = re.compile(r"\s+(\d{1,2})(?:[:.](\d{2}))?(?:(\s*-?\s*(?:da|ga|larda))\b|(?=\s*$|\s*[,.!?;]|\s+va\s+\d))", F)
RE_PERIOD = re.compile(rf"\b({_PERIOD})\b", F)
RE_TIME_DAGA = re.compile(r"(?<![\d.:/+\-])\b([01]?\d|2[0-3])(?:[:.](\d{2}))?\s*-?\s*(?:da|ga|larda)\b", F)

RE_DATE_YFIRST = re.compile(rf"\b(\d{{4}})\s*-?\s*(?:yil\w*)?\s+(\d{{1,2}})\s*-?\s*({_MON})\w*", F)
RE_DATE_ISO = re.compile(r"\b(\d{4})[-./](\d{1,2})[-./](\d{1,2})(?!\d)(?:\s*-?\s*(?:da|ga)|\s+(?:sana|kuni)\w*)?", F)
RE_DATE_TXT = re.compile(rf"\b(\d{{1,2}})\s*[-–]?\s*({_MON})(\w*)(?:\s+(\d{{4}})(?:\s*-?\s*yil\w*)?)?(?:\s+kuni\w*)?", F)
RE_DATE_TXT2 = re.compile(rf"\b({_MON})\w*\s+(\d{{1,2}})\b(?:\s*-?\s*(?:sana\w*|kuni\w*|si\w*|da|ga))?", F)
RE_DATE_DASH = re.compile(r"\b(\d{1,2})-(\d{1,2})-(\d{4})(?!\d)(?:\s*-?\s*(?:da|ga)|\s+(?:sana|kuni)\w*)?", F)
RE_DATE_NUM = re.compile(r"(?<![\d.:/+\-])\b(\d{1,2})[./](\d{1,2})(?:[./](\d{2,4}))?(?![.,]?\d)(?:\s*-?\s*(?:da|ga)|\s+(?:sana|kuni)\w*)?", F)
RE_NEXT_MONTH = re.compile(
    rf"\b{_NEXT}\s+({_MON})\w*?(?:da|ga|ning|i)?\b(?:\s+(\d{{1,2}})\b(?:\s*-?\s*(?:sana\w*|kuni\w*|da|ga))?"
    rf"|\s*-?\s*(\d{{1,2}})\s*-?\s*(?:sana\w*|kuni\w*|si\w*))?", F)
RE_NEXT = re.compile(rf"\b{_NEXT}\s+(hafta|oy|yil)\w*", F)
RE_DAY_OF_MONTH = re.compile(r"\b(\d{1,2})(?:\s*-?\s*sana\w*|\s*-?\s*kunlar(?:da|i\w*)|-kuni\w*|-si(?:da|ga)?\b)", F)
RE_DAYWORD = re.compile(r"\b(ertadan keyin|bugun|ertasiga|ertaga|indinga|indin)\w*|\b(kecha)\b", F)
RE_WEEKDAY = re.compile(rf"\b(har\s+)?({_NEXT}\s+)?({_WD})(?:\s+kuni\w*|ga|da|dan|dagi|si|sida|lari)?\b", F)

RE_FILLER = re.compile(
    r"\b(eslatib\s+qo'y\w*|eslatib\s+tur\w*|eslatib\s+yubor\w*|"
    r"eslat(?:ing(?:iz)?|gin|sang(?:iz)?|asan\w*|arsan\w*)?|esimga\s+sol\w*|yodimga\s+sol\w*|"
    r"esimdan\s+chiqmasin|unutmasligim\s+uchun|unutmay\w*|menga|iltimos|deb|boshlab|"
    r"hozirdan(?:\s+boshlab)?|shu\s+paytdan|atrofi(?:da)?|chamasi|taxminan|"
    r"napomn\w*|mne|pojaluysta|pozhaluysta|pojalusta)\b|\beslatma\s*:", F)
RE_REMIND_VERB = re.compile(r"^(eslat|esimga|yodimga|unutmay|napomn)", F)
RE_SUSPICIOUS = re.compile(
    r"\d|\b(keyin|so'ng|soat\w*|kundan|kunda|haftadan|haftada|oydan|yildan|daqiqa\w*|minut\w*|"
    r"ertaga|indinga|bugun|kechqurun|ertalab|tushda|har|sana\w*|cherez|chas\w*|"
    r"oldin|gacha|keyinroq|emas|yoki|o'tgach|chiqqach)\b", F)

DEFAULT_HOUR = 9
MIN_INTERVAL_MIN = 5
REPEAT_NAMES = {"daily": "har kuni", "weekly": "har hafta", "monthly": "har oy", "yearly": "har yili"}


@dataclass
class ParseResult:
    whens: list[datetime]       # kelajakdagi eslatish vaqtlari (aware, mahalliy TZ)
    repeat: str | None          # None | daily | weekly | monthly | yearly | every:N:m|h|d|w|M
    text: str                   # vaqt iboralari olib tashlangan matn
    past: bool = False          # aytilgan vaqt(lar)ning hammasi o'tib ketgan
    skipped: int = 0            # nechtasi o'tib ketgani uchun tashlab yuborildi
    suspicious: bool = False    # matnda tushunilmagan vaqtga o'xshash so'z qoldi

    @property
    def when(self) -> datetime | None:
        return self.whens[0] if self.whens else None


# =====================================================================
# 3. Yordamchi hisoblar
# =====================================================================
def _num(token: str) -> float:
    t = token.lower().replace(",", ".")
    return 0.5 if t == "yarim" else float(t)


def add_months(dt: datetime, months: int) -> datetime:
    m = dt.month - 1 + months
    y = dt.year + m // 12
    m = m % 12 + 1
    return dt.replace(year=y, month=m, day=min(dt.day, calendar.monthrange(y, m)[1]))


def next_occurrence(dt: datetime, repeat: str) -> datetime:
    if repeat == "daily":
        return dt + timedelta(days=1)
    if repeat == "weekly":
        return dt + timedelta(weeks=1)
    if repeat == "monthly":
        return add_months(dt, 1)
    if repeat == "yearly":
        return add_months(dt, 12)
    if repeat.startswith("every:"):
        _, n, u = repeat.split(":")
        n = int(n)
        return {"m": lambda: dt + timedelta(minutes=n), "h": lambda: dt + timedelta(hours=n),
                "d": lambda: dt + timedelta(days=n), "w": lambda: dt + timedelta(weeks=n),
                "M": lambda: add_months(dt, n)}[u]()
    raise ValueError(repeat)


def _every(n: float, unit: str) -> str:
    u = {"daqiqa": "m", "minut": "m", "soat": "h", "kun": "d", "hafta": "w", "oy": "M"}[unit.lower()]
    if u == "h" and n != int(n):
        n, u = n * 60, "m"
    n = max(1, int(round(n)))
    if u == "m":
        n = max(n, MIN_INTERVAL_MIN)
    return {"d": "daily", "w": "weekly", "M": "monthly"}.get(u, f"every:{n}:{u}") if n == 1 else f"every:{n}:{u}"


def _rel_delta(now: datetime, expr: str) -> tuple[datetime, bool]:
    dt, day_unit = now, False
    for num_s, unit in RE_REL_PAIR.findall(expr):
        n, u = _num(num_s), unit.lower()
        if u in ("daqiqa", "minut", "min"):
            dt += timedelta(minutes=n)
        elif u == "soat":
            dt += timedelta(hours=n)
        elif u == "kun":
            dt += timedelta(days=n); day_unit = True
        elif u == "hafta":
            dt += timedelta(weeks=n); day_unit = True
        elif u == "oy":
            dt = add_months(dt, int(n)) + timedelta(days=round((n % 1) * 30)); day_unit = True
        elif u == "yil":
            dt = add_months(dt, int(n * 12)); day_unit = True
    return dt, day_unit


def _expand_rel_list(expr: str) -> list[str]:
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


def _merge(ranges) -> list[tuple[int, int]]:
    out: list[list[int]] = []
    for a, b in sorted(ranges):
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [(a, b) for a, b in out]


def _adjust_hour(hour: int, period: str | None, is24: bool) -> int:
    if hour >= 12:
        return hour
    if period is None:
        return hour + 12 if (not is24 and 1 <= hour <= 6) else hour   # "soat 3da" -> 15:00
    p = period.lower()
    if p in ("kechqurun", "kechki", "kechga", "tushdan keyin", "tushlikdan keyin", "ishdan keyin",
             "kechki ovqatdan keyin", "uyqudan oldin", "yotishdan oldin"):
        return hour + 12
    if p in ("tushda", "peshinda") and hour <= 6:
        return hour + 12
    if p in ("kechasi", "tunda") and hour >= 6:
        return hour + 12
    return hour


# =====================================================================
# 4. Asosiy funksiya
# =====================================================================
def parse(text: str, now: datetime) -> ParseResult | None:
    """Matndan vaqt(lar)ni ajratib oladi. Vaqtga oid hech narsa topilmasa None."""
    n = _normalize(text)
    s = n.s
    spans: list[tuple[int, int]] = []

    def free(a, b):
        return all(b <= x or a >= y for x, y in spans)

    def find_all(rx):
        out = []
        for m in rx.finditer(s):
            if m.end() > m.start() and free(*m.span()):
                spans.append(m.span())
                out.append(m)
        return out

    # --- takrorlanish ---
    repeat = None
    for m in find_all(RE_REPEAT_EVERY):
        repeat = _every(_num(m.group(1)) if m.group(1) else 1, m.group(2) or m.group(3))
    if repeat is None:
        m = find_all(RE_REPEAT)
        if m:
            repeat = {"kuni": "daily", "kun": "daily", "hafta": "weekly",
                      "oy": "monthly", "yil": "yearly"}[m[0].group(1).lower()]
        elif find_all(RE_REPEAT_PERIOD):
            repeat = "daily"

    # --- nisbiy vaqt ---
    rels = [r for m in find_all(RE_REL_LIST) for r in _expand_rel_list(m.group(1))]
    rels += [m.group(1) for m in find_all(RE_REL)]
    rels += [m.group(1) for m in find_all(RE_REL_DA)]

    # --- sana oraliqlari (vaqt oralig'i bilan adashmasligi uchun avval) ---
    dates: list[tuple[date, bool]] = []
    for m in RE_DATE_RANGE_MON.finditer(s):
        if free(*m.span()):
            try:
                dates.append((date(now.year, MONTHS[m.group(1).lower()], int(m.group(2))), False))
                spans.append(m.span())
            except ValueError:
                pass
    for m in RE_DATE_RANGE_TXT.finditer(s):
        mon = m.group(2) or m.group(3) or m.group(4)
        if mon and free(*m.span()):
            try:
                dates.append((date(now.year, MONTHS[mon.lower()], int(m.group(1))), False))
                spans.append(m.span())
            except ValueError:
                pass
    for m in RE_DATE_RANGE_NUM.finditer(s):
        if free(*m.span()):
            try:
                y = int(m.group(3)) if m.group(3) else now.year
                dates.append((date(y, int(m.group(2)), int(m.group(1))), bool(m.group(3))))
                spans.append(m.span())
            except ValueError:
                pass

    # --- soatlar: (soat, daqiqa, 24-soat formatda aniq yozilganmi) ---
    raw_times: list[tuple[int, int, bool]] = []
    periods: list[str] = []
    for m in find_all(RE_TIME_SOAT):
        raw_times.append((int(m.group(1)), 30 if m.group(3) else int(m.group(2) or 0),
                          m.group(1).startswith("0") or m.group(2) is not None))
    for m in find_all(RE_TIME_SOATLAR):
        raw_times.append((int(m.group(1)), int(m.group(2) or 0), m.group(1).startswith("0")))
    for m in find_all(RE_PERIOD_NUM):
        periods.append(m.group(1).lower())
        raw_times.append((int(m.group(2)), 30 if m.group(4) else int(m.group(3) or 0), False))
    for m in find_all(RE_TIME_RANGE):
        raw_times.append((int(m.group(1)), int(m.group(2) or 0), m.group(2) is not None))
    for m in find_all(RE_TIME_COLON):
        raw_times.append((int(m.group(1)), int(m.group(2)), True))
    for m in find_all(RE_TIME_YARIM):
        raw_times.append((int(m.group(1)), 30, False))
    for m in find_all(RE_TIME_LARDA):
        raw_times.append((int(m.group(1)), int(m.group(2) or 0), False))
    for m in RE_TIME_DOT.finditer(s):          # "8.30da" — sana bo'lolmasa vaqt
        mo = int(m.group(2))
        if (mo == 0 or mo > 12) and free(*m.span()):
            spans.append(m.span())
            raw_times.append((int(m.group(1)), mo, True))   # "02.00da" = 02:00 (aynan yozilgandek)

    periods += [m.group(1).lower() for m in find_all(RE_PERIOD)]

    for m in RE_NEXT_MONTH.finditer(s):
        if free(*m.span()):
            mo = MONTHS[m.group(1).lower()]
            day = int(m.group(2) or m.group(3) or 1)
            y = now.year if mo > now.month else now.year + 1
            try:
                dates.append((date(y, mo, day), True))
                spans.append(m.span())
            except ValueError:
                pass

    # --- sanalar: (sana, yili aniq aytilganmi) ---
    for rx in (RE_DATE_YFIRST, RE_DATE_ISO, RE_DATE_DASH, RE_DATE_TXT, RE_DATE_TXT2, RE_DATE_NUM):
        for m in rx.finditer(s):
            if not free(*m.span()):
                continue
            try:
                g = m.groups()
                if rx is RE_DATE_YFIRST:
                    d, ey = date(int(g[0]), MONTHS[g[2].lower()], int(g[1])), True
                elif rx is RE_DATE_ISO:
                    d, ey = date(int(g[0]), int(g[1]), int(g[2])), True
                elif rx is RE_DATE_TXT:
                    if g[1].lower() == "mart" and g[2].lower().startswith("a") and \
                            not re.search("[а-яёўқғҳ]", text[slice(*n.orig_span(*m.span()))], F):
                        continue                  # "3 marta" = 3 marotaba (ruscha "3 марта" emas)
                    d, ey = date(int(g[3] or now.year), MONTHS[g[1].lower()], int(g[0])), bool(g[3])
                elif rx is RE_DATE_TXT2:
                    d, ey = date(now.year, MONTHS[g[0].lower()], int(g[1])), False
                else:
                    if not g[2] and len(g[1]) < 2:
                        continue                  # "2.5" — kasr son, sana emas ("02.05" yoki "2.05" bo'lsa sana)
                    y = int(g[2]) if g[2] else now.year
                    d, ey = date(y + 2000 if y < 100 else y, int(g[1]), int(g[0])), bool(g[2])
            except (ValueError, KeyError):
                continue
            spans.append(m.span())
            dates.append((d, ey))

    if raw_times:
        for m in find_all(RE_TIME_EXTRA):        # "soat 8 va 20da", "soat 7, 13 va 19da"
            raw_times.append((int(m.group(1)), int(m.group(2) or 0), False))
        find_all(RE_TIME_OR)                     # "9 da yoki 10 da" — birinchisi olinadi

    next_week = False
    for m in find_all(RE_NEXT):
        u = m.group(1).lower()
        if u == "hafta":
            next_week = True
        elif u == "oy":
            dates.append((add_months(datetime.combine(now.date().replace(day=1), time()), 1).date(), True))
        else:
            dates.append((date(now.year + 1, 1, 1), True))

    doms = [int(m.group(1)) for m in find_all(RE_DAY_OF_MONTH) if 1 <= int(m.group(1)) <= 31] if not dates else []
    offsets = [DAYWORDS[(m.group(1) or m.group(2)).lower()] for m in find_all(RE_DAYWORD)]
    weekdays: list[int] = []
    strict_wd: set[int] = set()
    for m in RE_WEEKDAY.finditer(s):
        wd = WEEKDAYS[m.group(3).lower()]
        if wd in weekdays or not free(*m.span()):  # "har juma ... juma namozi"
            continue
        spans.append(m.span())
        weekdays.append(wd)
        if m.group(2) or strict_wd:               # "kelasi yakshanba", "kelasi shanba va yakshanba"
            strict_wd.add(wd)                     # — bugun bo'lsa ham keyingisi
        if m.group(1) and repeat is None:
            repeat = "weekly"

    # "ertaga 9da", "har kuni 8 va 20da" — kun so'zidan keyingi yolg'iz son
    if not raw_times and spans and (not rels or all(
            u.lower() in ("kun", "hafta", "oy", "yil") for r in rels for _, u in RE_REL_PAIR.findall(r))):
        for a, b in sorted(spans):
            m = RE_TIME_ADJ.match(s, b)
            if m and int(m.group(1)) <= 23 and free(m.start(1), m.end()):
                spans.append((m.start(1), m.end()))
                raw_times.append((int(m.group(1)), int(m.group(2) or 0), m.group(1).startswith("0")))
                for m2 in find_all(RE_TIME_EXTRA):
                    raw_times.append((int(m2.group(1)), int(m2.group(2) or 0), False))
                break

    rel_day = any(u.lower() in ("kun", "hafta", "oy", "yil") for r in rels for _, u in RE_REL_PAIR.findall(r))
    if not raw_times and (not rels or rel_day) and (offsets or weekdays or dates or doms or next_week or rel_day):
        for m in find_all(RE_TIME_DAGA):
            if int(m.group(1)) <= 23:
                raw_times.append((int(m.group(1)), int(m.group(2) or 0), False))

    if not spans:                                 # "10 minutdan choy", "5 minut"
        m = find_all(RE_REL_SUFFIX) or find_all(RE_REL_BARE)
        rels += [x.group(1) for x in m]

    if not spans and not (next_week and not weekdays):
        return None

    # --- soatlarni yakunlash ---
    period0 = periods[0] if periods else None
    times: list[tuple[int, int]] = []
    for h, mi, is24 in raw_times:
        h = _adjust_hour(h, period0, is24)
        if not (0 <= h <= 23 and 0 <= mi <= 59):
            return None
        times.append((h, mi))
    if not times and periods:
        times = [(PERIODS[p], 0) for p in periods]
    times = sorted(set(times))
    day_times = times or [(DEFAULT_HOUR, 0)]

    tz = now.tzinfo

    def at(d: date, t: tuple[int, int]) -> datetime:
        return datetime.combine(d, time(*t), tzinfo=tz)

    is_sub_daily = bool(repeat and repeat.startswith("every:") and repeat[-1] in "mh")
    whens: list[datetime] = []
    if is_sub_daily:                              # "har 3 soatda"
        whens.append(next_occurrence(now.replace(second=0, microsecond=0), repeat))
    elif rels:
        for rel in rels:
            w, day_unit = _rel_delta(now, rel)
            units = [u.lower() for _, u in RE_REL_PAIR.findall(rel)]
            # Sana ko'rsatkichi bilan birga kelgan "kelasi oy/yil"ni birlashtirish.
            if day_unit and doms and "oy" in units:
                for dom in doms:
                    d = date(w.year, w.month, min(dom, calendar.monthrange(w.year, w.month)[1]))
                    whens += [at(d, t) for t in day_times]
            elif day_unit and dates and "yil" in units:
                for d, explicit in dates:
                    target = date(w.year, d.month, min(d.day, calendar.monthrange(w.year, d.month)[1]))
                    whens += [at(target, t) for t in day_times]
            elif day_unit and "yil" in units:
                month_match = next((mm for mm in re.finditer(rf"\b({_MON})(?:da|ga|ning|i|oyi\w*)?\b", s, F)
                                    if free(*mm.span())), None)
                if month_match:
                    spans.append(month_match.span())           # "Mart" matnda qolmasin
                    target = date(w.year, MONTHS[month_match.group(1).lower()], 1)
                    whens += [at(target, t) for t in day_times]
                elif times:
                    whens += [w.replace(hour=h, minute=mi, second=0, microsecond=0) for h, mi in times]
                else:
                    whens.append(w.replace(second=0, microsecond=0))
            elif day_unit and times:
                whens += [w.replace(hour=h, minute=mi, second=0, microsecond=0) for h, mi in times]
            else:
                whens.append(w.replace(second=0, microsecond=0))
    elif dates or doms or offsets or weekdays or next_week:
        monday_next = now.date() + timedelta(days=7 - now.weekday())
        for t in day_times:
            for d, explicit in dates:
                w = at(d, t)
                if w <= now and not explicit:
                    w = w.replace(year=w.year + 1)
                whens.append(w)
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
                if next_week:
                    w = at(monday_next + timedelta(days=wd), t)
                else:
                    w = at(now.date() + timedelta(days=(wd - now.weekday()) % 7), t)
                    if w <= now or (wd in strict_wd and w.date() == now.date()):
                        w += timedelta(weeks=1)
                whens.append(w)
            if next_week and not weekdays:
                whens.append(at(monday_next, t))
    elif times or repeat:
        step = "daily" if repeat in (None, "daily") or (repeat or "").startswith("every:") else repeat
        for t in day_times:
            w = at(now.date(), t)
            while w <= now:
                w = next_occurrence(w, step)
            whens.append(w)

    whens = sorted(set(whens))
    future = [w for w in whens if w > now]

    # --- qolgan matn (asl yozuvda) ---
    remove = list(spans)
    remind_verb = False
    for m in RE_FILLER.finditer(s):
        if free(*m.span()):
            remove.append(m.span())
            remind_verb = remind_verb or bool(RE_REMIND_VERB.match(m.group(0)))

    norm_rest = s
    for a, b in sorted(remove, reverse=True):
        norm_rest = norm_rest[:a] + " " + norm_rest[b:]
    suspicious = bool(RE_SUSPICIOUS.search(norm_rest))

    rest = n.orig
    for a, b in reversed(_merge(n.orig_span(a, b) for a, b in remove)):
        rest = rest[:a] + "\x00" + rest[b:]
    rest = rest.translate(str.maketrans({c: "'" for c in _APOS_CHARS}))
    rest = re.sub(r"(?:[\s,;]*(?:\b(?:va|hamda|yana|ва|ҳамда|яна|и)\b)?[\s,;]*\x00)+", " ", rest, flags=F)
    rest = re.sub(r"\s+", " ", rest).strip(" ,.;:-–—!?\n\t")
    rest = re.sub(r"(?:[\s,]+\b(?:endi|shuni|buni|shu|va|ham|энди|шуни|буни|шу|ва)\b)+$", "", rest, flags=F)
    rest = re.sub(r"^(?:va|ва|и)\b\s*", "", rest, flags=F).strip(" ,.;:-–—!?")
    if remind_verb and rest:                      # "borishimni eslat" -> "borish"
        new = re.sub(r"(ish|иш)(?:im|ing|imiz|ingiz|им|инг|имиз|ингиз)?(?:ni|ни)$", r"\1", rest, flags=F)
        if new == rest and len(rest.split()[-1]) > 4:
            new = re.sub(r"(?:ni|ни)$", "", rest, flags=F)
        rest = new
    if rest:
        rest = rest[0].upper() + rest[1:]

    return ParseResult(whens=future, repeat=repeat, text=rest,
                       past=bool(whens) and not future, skipped=len(whens) - len(future),
                       suspicious=suspicious)


def clean_text(text: str) -> str:
    """ "menga kitob qaytarishni eslat" -> "Kitob qaytarish" (vaqtni izlamaydi)."""
    n = _normalize(text)
    remove, verb = [], False
    for m in RE_FILLER.finditer(n.s):
        remove.append(n.orig_span(*m.span()))
        verb = verb or bool(RE_REMIND_VERB.match(m.group(0)))
    rest = text
    for a, b in reversed(_merge(remove)):
        rest = rest[:a] + " " + rest[b:]
    rest = rest.translate(str.maketrans({c: "'" for c in _APOS_CHARS}))
    rest = re.sub(r"\s+", " ", rest).strip(" ,.;:-–—!?\n\t")
    if verb and rest:
        new = re.sub(r"(ish|иш)(?:im|ing|imiz|ingiz|им|инг|имиз|ингиз)?(?:ni|ни)$", r"\1", rest, flags=F)
        if new == rest and len(rest.split()[-1]) > 4:
            new = re.sub(r"(?:ni|ни)$", "", rest, flags=F)
        rest = new
    return (rest[0].upper() + rest[1:]) if rest else text.strip()


# =====================================================================
# 5. Formatlash
# =====================================================================
MONTH_NAMES = ["yanvar", "fevral", "mart", "aprel", "may", "iyun", "iyul",
               "avgust", "sentabr", "oktabr", "noyabr", "dekabr"]
WEEKDAY_NAMES = ["dushanba", "seshanba", "chorshanba", "payshanba", "juma", "shanba", "yakshanba"]


def format_dt(dt: datetime, now: datetime | None = None) -> str:
    s = f"{dt.day}-{MONTH_NAMES[dt.month - 1]}"
    if now is None or dt.year != now.year:
        s += f" {dt.year}"
    return s + f", {WEEKDAY_NAMES[dt.weekday()]}, soat {dt:%H:%M}"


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
    """ "Har kuni, 08:00 va 20:00" / "Har dushanba, 10:00" / "Har 3 soatda" """
    def join(items):
        items = list(dict.fromkeys(items))
        return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " va " + items[-1]

    times = join(sorted(f"{w:%H:%M}" for w in whens))
    if repeat == "daily":
        return f"Har kuni, {times}"
    if repeat == "weekly":
        days = {w.weekday() for w in whens}
        named = {frozenset(range(5)): "Ish kunlari", frozenset({5, 6}): "Dam olish kunlari",
                 frozenset(range(7)): "Har kuni"}.get(frozenset(days))
        return f"{named or 'Har ' + join(WEEKDAY_NAMES[i] for i in sorted(days))}, {times}"
    if repeat == "monthly":
        return f"Har oy {join(str(d) for d in sorted({w.day for w in whens}))}-sanada, {times}"
    if repeat == "yearly":
        return f"Har yili {join(f'{w.day}-{MONTH_NAMES[w.month - 1]}' for w in sorted(whens))}, {times}"
    if repeat.startswith("every:"):
        _, k, u = repeat.split(":")
        unit = {"m": "daqiqada", "h": "soatda", "d": "kunda", "w": "haftada", "M": "oyda"}[u]
        label = f"Har {k} {unit}" if k != "1" else f"Har {unit[:-2]}da"
        return label if u in "mh" else f"{label}, {times}"
    return times
