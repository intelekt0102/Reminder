# Eslatma bot (Telegram + Railway Postgres)

Oddiy o'zbekcha yozilgan xabarlarni tushunadi va vaqti kelganda eslatadi.

| Siz yozasiz | Bot nima qiladi |
|---|---|
| `Kommunal to'lov 3 kundan keyin eslat` | 3 kundan keyin eslatadi |
| `Kommunal to'lov` | "⏰ Qachon eslatay?" deb so'raydi |
| `ertaga soat 9da` | "📝 Nimani eslatay?" deb so'raydi |
| `har kuni soat 8:00da vitamin` | Har kuni eslatadi |
| `Ishim bor, ertaga va indinga eslat` | 2 ta eslatma qo'yadi |
| `Sura yodladim, 3 kundan keyin, 7 kundan keyin va 14 kundan keyin eslat` | 3 ta eslatma qo'yadi |
| `har kuni soat 8 va 20da dori` | Har kuni 2 marta eslatadi |

Bot gaplarni ikki bosqichda tushunadi:

1. **Qoidalar** (bepul, tez, internetsiz). Ular quyidagilarni tushunadi:
   - o'zbekcha, lotin va kirill yozuvida;
   - asosiy ruscha iboralar: `через 2 часа`, `завтра в 9`, `каждый день`;
   - shevadagi va xato yozilgan so'zlar: `kegin`, `kunnan`, `ertga`;
   - so'z bilan yozilgan sonlar: `o'n ikkida`, `bir yarim soat`, `yettinchi dekabr`;
   - bir nechta vaqt: `ertaga va indinga`, `3, 7 va 14 kundan keyin`, `soat 7, 13 va 19da`;
   - takrorlanish: `har kuni`, `har 3 soatda`, `kun ora`, `ish kunlari`, `dam olish kunlari`, `kunda 3 marta`, `har oyning oxirida`;
   - kun qismlari: `ertalab`, `tushlikdan keyin`, `ishdan keyin`, `uyqudan oldin`, `yarim tunda`.

   `tests/test_parser.py` faylida 194 ta haqiqiy gap bor, hammasi to'g'ri ishlaydi.
2. **Claude (ixtiyoriy).** `ANTHROPIC_API_KEY` qo'shilsa, qoidalar tushunmagan yoki shubhali gaplar Claude'ga yuboriladi. Masalan: `payshanbami jumami bir kuni`, `soat 12 da emas 13 da`. Kalit bo'lmasa, bot faqat qoidalar bilan ishlaydi va vaqtni tushunmasa "⏰ Qachon?" deb so'raydi.

Eslatib o'tish kerak: `soat 1`…`soat 6` kunduzi deb olinadi (`soat 3da` → 15:00). Ikki nuqta bilan yozilgan vaqt esa
aynan yozilganidek olinadi (`5:30` → 05:30).

Eslatma kelganda tugmalar chiqadi: **✅ Bajarildi**, **⏰ 10 daq / 1 soat / Ertaga** (keyinga surish).

Buyruqlar: `/yangi`, `/royxat` (o'chirish tugmalari bilan), `/bekor`, `/yordam`.

## Railway'ga joylash

1. **Bot token:** Telegram'da [@BotFather](https://t.me/BotFather) → `/newbot` → tokenni nusxalang.
2. **GitHub:** shu papkani yangi repo'ga yuklang.
3. **Railway:** New Project → *Deploy from GitHub repo* → repo'ni tanlang.
4. Shu loyihada **+ New → Database → PostgreSQL** qo'shing.
5. Bot servisining **Variables** bo'limiga qo'shing:
   - `BOT_TOKEN` = BotFather bergan token
   - `DATABASE_URL` = `${{Postgres.DATABASE_URL}}` (Railway o'zi bog'laydi)
   - `ANTHROPIC_API_KEY` = Claude kaliti (ixtiyoriy, [console.anthropic.com](https://console.anthropic.com) dan olinadi). Qoidalar tushunmagan gaplar uchungina ishlatiladi.
   - `ADMIN_IDS` = sizning Telegram ID'ingiz (ixtiyoriy). Qo'shilsa, yangi foydalanuvchilar faqat sizning tasdig'ingiz bilan kiradi. Pastdagi "Admin tasdig'i" bo'limiga qarang.
   - `ALLOWED_USERS` = sizning Telegram ID'ingiz (ixtiyoriy; [@userinfobot](https://t.me/userinfobot) dan bilib olasiz). Bo'sh qolsa, botdan hamma foydalana oladi.
6. Deploy bo'lgach, botga `/start` yozing. Jadval (`reminders`) birinchi ishga tushishda o'zi yaratiladi.

Bot *worker* sifatida ishlaydi (polling), shuning uchun domen yoki port kerak emas.
Bot qayta ishga tushsa ham eslatmalar yo'qolmaydi, chunki ular Postgres'da saqlanadi. O'chib turgan paytda vaqti o'tib ketgan eslatmalar bot yonishi bilan "kechikib yuborildi" belgisi bilan keladi.

## Admin tasdig'i

`ADMIN_IDS` ga Telegram ID'ingizni qo'ysangiz (bir nechta admin bo'lsa, vergul bilan), quyidagicha ishlaydi:

1. Yangi odam botga yozadi. Bot unga "So'rovingiz adminga yuborildi" deb javob beradi, sizga esa uning ismi, @username'i va ID'si bilan **✅ Qabul qilish / ❌ Rad etish** tugmalari keladi.
2. Siz qabul qilsangiz, unga "✅ So'rovingiz qabul qilindi!" xabari boradi va u botdan foydalana boshlaydi. Rad etsangiz, unga bu haqda xabar boradi va bot unga boshqa javob bermaydi.
3. Botga **foydalanuvchilar** deb yozsangiz, hamma foydalanuvchilar ro'yxati chiqadi: ⏳ kutayotganlar, ✅ qabul qilinganlar, ❌ rad etilganlar, 🚫 chiqarilganlar. Tugmalar orqali qabul qilish (✅), rad etish (❌), chiqarish (🚫) yoki qaytarish (♻️) mumkin.
4. Chiqarilgan odamning barcha eslatmalari bazadan o'chiriladi.

Bilish kerak bo'lgan narsalar:
- Admin botga kamida bir marta /start bosgan bo'lishi kerak, aks holda Telegram botga sizga so'rov yuborishga ruxsat bermaydi.
- `ALLOWED_USERS` dagi odamlar va tasdiqlash yoqilishidan oldin eslatma qo'ygan odamlar avtomatik qabul qilingan hisoblanadi.
- Bot faqat shaxsiy chatda ishlaydi, guruhlarga javob bermaydi.

## Kompyuterda sinash

```bash
pip install -r requirements.txt
export BOT_TOKEN=...  DATABASE_URL=postgresql://user:pass@host:port/db
python bot.py
```

## Fayllar

- `bot.py` — Telegram handlerlar va eslatma yuboruvchi fon jarayoni
- `time_parser.py` — vaqt iboralarini tushunadigan qoidalar
- `ai.py` — ixtiyoriy Claude yordami
- `access.py` — admin tasdig'i va foydalanuvchilarni boshqarish
- `tests/test_parser.py` — 194 ta gapdan iborat test (`python tests/test_parser.py`)
- `db.py` — Postgres bilan ishlash (asyncpg)
- `railway.json`, `Procfile`, `.python-version` — Railway sozlamalari

## Sozlamalar

| O'zgaruvchi | Standart | Izoh |
|---|---|---|
| `TZ_NAME` | `Asia/Tashkent` | Vaqt mintaqasi |
| `CHECK_INTERVAL` | `20` | Necha soniyada bir bazani tekshirish |
| `KEEP_SENT_DAYS` | `2` | Yuborilgan eslatma necha kundan keyin bazadan o'chadi |
| `AI_MODEL` | `claude-haiku-5-5` | Claude modeli (kalit bo'lsa) |
