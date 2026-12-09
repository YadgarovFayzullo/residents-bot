"""So'rovnoma (viloyat, universitet, yosh) — botga kirgan hammaga, javob bermaganlarga.

    python -m bot.survey_broadcast              # kimga — sanaydi
    python -m bot.survey_broadcast --test ID    # faqat bitta ID ga
    python -m bot.survey_broadcast --send       # hammaga yuboradi

Kimga yuborilgani survey_sent jadvaliga yoziladi — qayta ishga tushirilsa takrorlanmaydi.
Uchala savolga javob berganlar (anketada yoki so'rovnomada) o'tkazib yuboriladi.
"""
from __future__ import annotations

import asyncio
import sys

import aiosqlite
from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError, TelegramRetryAfter

from .config import load_config
from .db import Database
from .handlers.survey import survey_start_kb

TEXT = (
    "Assalomu alaykum! 👋\n\n"
    "Startup Garage jamoasi sizni yaxshiroq bilishni istaydi.\n\n"
    "3 ta qisqa savolga javob bering: viloyatingiz, universitetingiz va yoshingiz.\n\n"
    "Bu atigi 30 soniya vaqt oladi 👇"
)
DELAY = 0.07  # ~14 xabar/sek


async def main(send: bool, test_id: int | None) -> None:
    cfg = load_config()
    await Database(cfg.db_path).init()          # yangi ustunlar migratsiyasi
    async with aiosqlite.connect(cfg.db_path) as c:
        await c.execute("CREATE TABLE IF NOT EXISTS survey_sent (user_id INTEGER PRIMARY KEY, sent_at TEXT)")
        await c.commit()
        async with c.execute(
            "SELECT user_id FROM users WHERE (region IS NULL OR university IS NULL OR age IS NULL)"
            " AND user_id NOT IN (SELECT user_id FROM survey_sent) ORDER BY user_id"
        ) as cur:
            ids = [r[0] for r in await cur.fetchall()]
    if test_id:
        ids = [test_id]
    print(f"Yuboriladi: {len(ids)}")
    if not (send or test_id) or not ids:
        return

    bot = Bot(cfg.bot_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    ok = blocked = failed = 0
    try:
        async with aiosqlite.connect(cfg.db_path) as c:
            for n, uid in enumerate(ids, 1):
                while True:
                    try:
                        await bot.send_message(uid, TEXT, reply_markup=survey_start_kb())
                        ok += 1
                        break
                    except TelegramRetryAfter as e:
                        await asyncio.sleep(e.retry_after + 1)
                    except TelegramForbiddenError:
                        blocked += 1
                        break
                    except TelegramBadRequest as e:
                        failed += 1
                        print(f"  {uid}: {e}")
                        break
                if not test_id:
                    await c.execute("INSERT OR IGNORE INTO survey_sent VALUES (?, datetime('now'))", (uid,))
                    await c.commit()
                if n % 25 == 0:
                    print(f"  {n}/{len(ids)}…")
                await asyncio.sleep(DELAY)
    finally:
        await bot.session.close()
    print(f"Tayyor: yuborildi {ok}, bloklagan {blocked}, xato {failed}")


if __name__ == "__main__":
    args = sys.argv[1:]
    test = int(args[args.index("--test") + 1]) if "--test" in args else None
    asyncio.run(main("--send" in args, test))
