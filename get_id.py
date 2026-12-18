"""Команда для владельца, который ещё не знает свой ID. Никаких записей в БД."""

import asyncio
import os
from pathlib import Path

from aiogram import Bot, Dispatcher
from aiogram.types import Message
from dotenv import load_dotenv


async def run():
    load_dotenv(Path(__file__).with_name(".env"), interpolate=False)
    token = os.getenv("BOT_TOKEN")
    if not token:
        raise SystemExit("Заполните BOT_TOKEN в .env")
    dp = Dispatcher()

    @dp.message()
    async def identify(message: Message):
        if message.chat.type == "private" and message.from_user:
            await message.answer(f"Ваш Telegram ID · {message.from_user.id}")

    async with Bot(token) as bot:
        print("Отправьте боту /id в личном чате. Затем остановите скрипт через Ctrl+C.")
        await dp.start_polling(bot, close_bot_session=False)


if __name__ == "__main__":
    asyncio.run(run())
