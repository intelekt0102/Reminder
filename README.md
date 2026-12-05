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

Tushunadigan vaqt iboralari: `10 daqiqadan keyin`, `yarim soatdan keyin`, `1 soat 30 daqiqadan keyin`,
`3 kundan keyin`, `1 haftadan keyin`, `1 oydan keyin`, `bugun / ertaga / indinga`, `dushanba … yakshanba`,
`15-dekabr`, `25.12`, `2027-01-15`, `soat 9da`, `14:30`, `ertalab / tushda / tushdan keyin / kechqurun / kechasi`,
`har kuni / har hafta / har oy / har dushanba / har ertalab`, `har oy 10-sanada`.

Eslatib o'tish kerak: `soat 1`…`soat 6` kunduzi deb olinadi (`soat 3da` → 15:00). Tongni nazarda tutsangiz,
`ertalab soat 6da` yoki `06:00` deb yozing.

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
   - `ALLOWED_USERS` = sizning Telegram ID'ingiz (ixtiyoriy; [@userinfobot](https://t.me/userinfobot) dan bilib olasiz). Bo'sh qolsa, botdan hamma foydalana oladi.
6. Deploy bo'lgach, botga `/start` yozing. Jadval (`reminders`) birinchi ishga tushishda o'zi yaratiladi.

Bot *worker* sifatida ishlaydi (polling), shuning uchun domen yoki port kerak emas.
Bot qayta ishga tushsa ham eslatmalar yo'qolmaydi, chunki ular Postgres'da saqlanadi. O'chib turgan paytda vaqti o'tib ketgan eslatmalar bot yonishi bilan "kechikib yuborildi" belgisi bilan keladi.

## Kompyuterda sinash

```bash
pip install -r requirements.txt
export BOT_TOKEN=...  DATABASE_URL=postgresql://user:pass@host:port/db
python bot.py
```

## Fayllar

- `bot.py` — Telegram handlerlar va eslatma yuboruvchi fon jarayoni
- `time_parser.py` — o'zbekcha vaqt iboralarini tushunadigan parser
- `db.py` — Postgres bilan ishlash (asyncpg)
- `railway.json`, `Procfile`, `.python-version` — Railway sozlamalari

## Sozlamalar

| O'zgaruvchi | Standart | Izoh |
|---|---|---|
| `TZ_NAME` | `Asia/Tashkent` | Vaqt mintaqasi |
| `CHECK_INTERVAL` | `20` | Necha soniyada bir bazani tekshirish |
