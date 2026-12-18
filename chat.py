"""Навигация в чате и отправка счёта после подтверждения в Mini App."""

import asyncio
import contextlib

from aiogram.exceptions import TelegramAPIError
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo

from storage import pack, unpack


def keyboard(rows):
    if not rows:
        return None
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=label,
                    **(
                        {"web_app": WebAppInfo(url=v[7:])}
                        if v.startswith("webapp:")
                        else {"url": v}
                        if v.startswith("https://")
                        else {"callback_data": v}
                    ),
                )
                for label, v in r
            ]
            for r in rows
        ]
    )


def screens(db, c):
    transient = c.setdefault("_transient", {})

    def screen_ids(uid):
        row = db.one("SELECT ids FROM screens WHERE uid=?", uid)
        return unpack(row[0]) if row else transient.get(uid, [])

    async def replace_screen(bot, uid, previous, current):
        if not current:
            return
        if db.user(uid):
            transient.pop(uid, None)
            with db.db:
                db.run("INSERT OR REPLACE INTO screens VALUES(?,?)", (uid, pack(current)))
        else:
            if len(transient) >= 2048:
                transient.pop(next(iter(transient)))
            transient[uid] = current
        for mid in previous:
            if mid not in current:
                with contextlib.suppress(TelegramAPIError, TimeoutError):
                    await bot.delete_message(chat_id=uid, message_id=mid)

    return screen_ids, replace_screen


async def send_handoff(bot, db, c, uid, card):
    """Отправлять только владельцу и только пока заказ ожидает оплаты."""
    order = db.order(card["id"])
    if not order or order["uid"] != uid or order["status"] != "pay":
        return "closed"
    previous, replace = screens(db, c)
    old = previous(uid)
    try:
        sent = await asyncio.wait_for(
            bot.send_message(
                chat_id=uid, text=card["text"], reply_markup=keyboard(card["buttons"])
            ),
            timeout=12,
        )
    except (TelegramAPIError, OSError, TimeoutError, asyncio.TimeoutError):
        return "retry"
    order = db.order(card["id"])
    if not order or order["uid"] != uid or order["status"] != "pay":
        with contextlib.suppress(TelegramAPIError, TimeoutError):
            await bot.delete_message(chat_id=uid, message_id=sent.message_id)
        return "closed"
    if isinstance(sent.message_id, int):
        with contextlib.suppress(asyncio.TimeoutError):
            await asyncio.wait_for(replace(bot, uid, old, [sent.message_id]), timeout=3)
    return "sent"
