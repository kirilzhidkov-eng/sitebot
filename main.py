"""Запуск через long polling. Нужен только один экземпляр."""

import asyncio
import contextlib
import logging
import os
import re
import time
from pathlib import Path

from aiogram import Bot, Dispatcher
from aiogram.exceptions import (
    TelegramAPIError,
    TelegramBadRequest,
    TelegramForbiddenError,
    TelegramRetryAfter,
)
from aiogram.types import (
    BotCommand,
    BufferedInputFile,
    CallbackQuery,
    FSInputFile,
    MenuButtonWebApp,
    Message,
    WebAppInfo,
)
from dotenv import load_dotenv

from chat import keyboard, screens
from pages import LIMIT, count, office
from storage import Store, unpack
from studio import Studio, valid_phone

logger = logging.getLogger(__name__)
ROOT = Path(__file__).resolve().parent


def config():
    load_dotenv(ROOT / ".env", interpolate=False)
    keys = {
        "admin": "ADMIN_ID",
        "contact": "ADMIN_USERNAME",
        "token": "BOT_TOKEN",
        "operator": "OPERATOR",
        "phone": "SBP_PHONE",
        "recipient": "SBP_RECIPIENT",
        "bank": "SBP_BANK",
    }
    c = {k: os.getenv(v, "").strip() for k, v in keys.items()}
    missing = [v for k, v in keys.items() if not c[k]]
    if missing:
        raise SystemExit("Заполните .env — " + ", ".join(missing))
    for field in ("operator_address", "privacy_email", "hosting_info"):
        c[field] = os.getenv(field.upper(), "").strip()
    c["contact"] = c["contact"].lstrip("@")
    if not re.fullmatch(r"[A-Za-z0-9_]{5,32}", c["contact"]):
        raise SystemExit("Проверьте ADMIN_USERNAME.")
    if not re.fullmatch("[1-9][0-9]{0,17}", c["admin"]):
        raise SystemExit("Проверьте ADMIN_ID.")
    c["admin"] = int(c["admin"])
    second = os.getenv("ADMIN_ID_2", "").strip()
    if second and not re.fullmatch("[1-9][0-9]{0,17}", second):
        raise SystemExit("Проверьте ADMIN_ID_2")
    c["admins"] = tuple(dict.fromkeys([c["admin"], int(second or c["admin"])]))
    if not valid_phone(c["phone"]):
        raise SystemExit("Проверьте SBP_PHONE.")
    c["pickup"] = os.getenv("PICKUP") or "Самовывоз согласуйте с администратором."
    if (
        max(map(len, [c["bank"], c["recipient"]])) > 80
        or len(c["pickup"]) > 300
        or len(c["operator"]) > 600
    ):
        raise SystemExit("Сократите реквизиты или описание в .env.")
    c["url"] = (
        (os.getenv("RENDER_EXTERNAL_URL") or os.getenv("WEBAPP_URL", ""))
        .strip()
        .rstrip("/")
    )
    if os.getenv("RENDER_EXTERNAL_URL") and not os.getenv("DATA_DIR"):
        logger.warning(
            "Тестовая база без постоянного диска. Не принимайте реальные заказы."
        )
    c["pages"] = bool(
        re.fullmatch(
            r"https://[a-zA-Z0-9-]+[.]github[.]io(?:/[a-zA-Z0-9_-]+)*", c["url"]
        )
    )
    if c["pages"]:
        raise SystemExit(
            "Для заказов нужен Python-сервер. Очистите WEBAPP_URL для локального запуска или укажите свой HTTPS-домен."
        )
    elif c["url"] and not re.fullmatch(r"https://[a-zA-Z0-9.-]+(?::[0-9]+)?", c["url"]):
        raise SystemExit("WEBAPP_URL должен иметь вид https://studio.example.com")
    return c


async def send(bot, to, body="", buttons=None, media=None, db=None, **extra):
    kw = {"chat_id": to, "reply_markup": keyboard(buttons)}
    if not media:
        return await bot.send_message(text=body, **kw)
    k = media["type"]
    fid = media["id"]
    if media.get("upload"):
        row = db.one("SELECT bytes FROM uploads WHERE key=?", media["upload"])
        if not row:
            raise FileNotFoundError("Вложение удалено")
        fid = BufferedInputFile(row[0], filename=media["filename"])
    if k == "local":
        k = "photo"
        fid = FSInputFile(ROOT / "assets" / "price.jpg")
    return await getattr(bot, "send_" + k)(**kw, **{k: fid}, caption=body)


async def extract(bot, msg, need_count, receipt=False):
    if msg.photo:
        k, f, ext = "photo", msg.photo[-1], "jpg"
    elif msg.video:
        k, f, ext = "video", msg.video, "mp4"
    elif msg.document:
        k, f = "document", msg.document
        ext = Path(f.file_name or "").suffix.lower().lstrip(".")
    else:
        return None
    m = {"type": k, "id": f.file_id, "unique": f.file_unique_id, "ext": ext}
    if k == "video":
        return m
    if (f.file_size or 0) > LIMIT:
        m["error"] = "Размер файла превышает 15 МБ."
        return m
    if (
        k == "document"
        and (receipt or need_count)
        and ext in ("jpg", "jpeg", "png", "pdf")
        and (receipt or ext != "pdf")
    ):
        try:
            if not f.file_size:
                raise ValueError()
            buf = await bot.download(f, timeout=50)
            header = buf.getvalue()[:1024]
            valid = (
                (ext == "pdf" and b"%PDF-" in header)
                or (
                    ext in ("jpg", "jpeg")
                    and header.startswith(bytes.fromhex("ffd8ff"))
                )
                or (
                    ext == "png"
                    and header.startswith(bytes.fromhex("89504e470d0a1a0a"))
                )
            )
            if not valid:
                raise ValueError()
        except Exception:  # noqa: BLE001
            m["error"] = (
                "Не удалось проверить формат. Пришлите фото как изображение или настоящий PDF."
            )
            return m
    if need_count:
        if ext in ("jpg", "jpeg", "png"):
            m.update(n=1, method="фото")
        elif ext in ("pdf", "docx"):
            try:
                if not f.file_size:
                    raise ValueError()
                buf = await bot.download(f, timeout=50)
                n, method = await asyncio.to_thread(count, buf.getvalue(), ext)
                m.update(n=n, method=method)
            except Exception:  # noqa: BLE001
                m["error"] = (
                    "Не удалось прочитать документ. Отправьте PDF без пароля до 1000 страниц или фотографии."
                )
    return m


async def deliver_next(bot, db):
    row = db.one(
        "SELECT * FROM queue WHERE tries<8 AND due<=? ORDER BY id LIMIT 1",
        int(time.time()),
    )
    if not row:
        return None
    payload = unpack(row["payload"])
    uid = row["uid"]
    delay = 0
    tries = row["tries"]
    try:
        if not payload.get("news") or (db.user(uid) and db.user(uid)["news"]):
            await send(bot, uid, db=db, **payload)
    except TelegramRetryAfter as e:
        delay = e.retry_after + 1
    except (TelegramForbiddenError, TelegramBadRequest):
        tries = 8
        delay = 1
    except Exception:  # noqa: BLE001
        tries += 1
        delay = min(2**tries * 5, 3600)
    with db.db:
        if delay:
            db.run(
                "UPDATE queue SET tries=?,due=? WHERE id=?",
                (tries, int(time.time()) + delay, row["id"]),
            )
        else:
            db.run("DELETE FROM queue WHERE id=?", (row["id"],))
    return uid


async def worker(bot, db):
    next_backup = 0
    last = None
    while True:
        try:
            if time.monotonic() >= next_backup:
                next_backup = time.monotonic() + 1800
                for row in db.all(
                    "SELECT DISTINCT owner FROM uploads JOIN sitefiles USING(key) WHERE created<unixepoch()-86400"
                ):
                    db.clean_uploads(row[0])
                db.backup()
            uid = await deliver_next(bot, db)
            await asyncio.sleep(0.6 if uid is None else (1.05 if uid == last else 0.1))
            last = uid
        except Exception as exc:  # noqa: BLE001
            logger.error("Фоновая задача — %s", type(exc).__name__)
            await asyncio.sleep(4)


def dispatcher(db, c):
    dp = Dispatcher()
    locks = c.setdefault("_locks", [asyncio.Lock() for _ in range(257)])
    screen_ids, replace_screen = screens(db, c)

    documents = asyncio.Semaphore(2)

    async def process(bot, user, action="", message=None):
        uid = user.id
        async with locks[uid % len(locks)]:
            try:
                t = (message.text or "").strip() if message else ""
                if t.startswith("/"):
                    cmd = t.split()[0].split("@")[0].lower()
                    if cmd == "/id":
                        return await send(bot, uid, f"Ваш Telegram ID · {uid}")
                    action = {
                        "/start": "home",
                        "/menu": "home",
                        "/admin": "admin",
                        "/orders": "orders:0",
                        "/privacy": "profile",
                    }.get(cmd, "home")
                    args = t.split()
                    if cmd == "/start" and len(args) == 2:
                        if args[1] in (
                            "studio_orders",
                            "studio_profile",
                            "studio_gallery",
                            "studio_contact",
                        ):
                            action = {
                                "studio_orders": "orders:0",
                                "studio_profile": "profile",
                                "studio_gallery": "gallery:0",
                                "studio_contact": "home",
                            }[args[1]]
                        elif re.fullmatch(r"pay_[1-9][0-9]{0,17}", args[1]):
                            action = "order:" + args[1][4:]
                        elif re.fullmatch(r"web_[a-z0-9_]{1,48}", args[1]):
                            action = args[1]
                    t = ""
                if action and len(action.encode()) > 64:
                    return
                if action.startswith(
                    ("move:", "acancel:", "a:", "admin")
                ) and uid not in c.get("admins", (c["admin"],)):
                    return await send(bot, uid, "Доступно только администратору.")
                m = None
                if message and not action and (r := db.user(uid)):
                    state = unpack(r["session"])
                    count_needed = (
                        state.get("view") == "wizard" and state.get("step") == "source"
                    )
                    async with documents:
                        m = await extract(
                            bot, message, count_needed, state.get("view") == "receipt"
                        )
                previous = screen_ids(uid)
                current = []
                replies = Studio(db, c).handle(uid, user.username, action, t, m)
                for reply in replies:
                    to = reply.pop("to", uid)
                    try:
                        sent = await send(bot, to, db=db, **reply)
                    except TelegramRetryAfter as exc:
                        await asyncio.sleep(exc.retry_after + 1)
                        sent = await send(bot, to, db=db, **reply)
                    except TelegramBadRequest:
                        if not reply.get("media"):
                            raise
                        sent = await send(
                            bot,
                            uid,
                            "Не удалось показать вложение. Откройте его снова или свяжитесь с администратором.",
                        )
                    # Уведомления очереди, чужие сообщения и файлы заказа не относятся к навигации.
                    if (
                        to == uid
                        and isinstance(sent.message_id, int)
                        and not (reply.get("media") and action.startswith("a:files:"))
                    ):
                        current.append(sent.message_id)
                await replace_screen(bot, uid, previous, current)
            except Exception as exc:  # noqa: BLE001
                logger.error("Ошибка обработки — %s", type(exc).__name__)
                with contextlib.suppress(TelegramAPIError):
                    await send(
                        bot,
                        uid,
                        "Не удалось завершить действие. Откройте /menu и проверьте состояние заказа в /orders.",
                    )

    @dp.message()
    async def handle_msg(message: Message, bot: Bot):
        if message.chat.type == "private" and message.from_user:
            from portal import handle_login

            if await handle_login(db, c, bot, message):
                return
            await process(bot, message.from_user, message=message)

    @dp.callback_query()
    async def handle_cb(callback: CallbackQuery, bot: Bot):
        with contextlib.suppress(TelegramAPIError):
            await bot.answer_callback_query(callback_query_id=callback.id)
        if (
            callback.message
            and callback.message.chat.type == "private"
            and callback.message.chat.id == callback.from_user.id
            and callback.data
        ):
            await process(bot, callback.from_user, callback.data)

    return dp


async def check_site(url, name, attempts=1):
    from aiohttp import ClientSession, ClientTimeout, ClientError

    async with ClientSession(timeout=ClientTimeout(total=4)) as session:
        for i in range(attempts):
            try:
                async with session.get(url + "/") as r:
                    r.raise_for_status()
                    if "data-live" not in await r.text():
                        raise ValueError("получена другая страница")
                async with session.get(url + "/api/config") as r:
                    r.raise_for_status()
                    cfg = await r.json()
                    if (
                        not isinstance(cfg, dict)
                        or cfg.get("bot") != name
                        or not cfg.get("live")
                    ):
                        raise ValueError("неверный ответ сайта")
                print("Mini App доступен с этого компьютера ·", url, flush=True)
                return True
            except (ClientError, ValueError, asyncio.TimeoutError) as exc:
                reason = getattr(exc, "status", None) or type(exc).__name__
                if i + 1 < attempts:
                    await asyncio.sleep(2)
        print(
            f"Mini App не отвечает · {url} · {reason}. Проверьте ссылку в браузере.",
            flush=True,
        )
        return False


async def main(quick=None):
    os.umask(0o077)
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    c = config()
    if quick:
        c["url"], c["_socket"] = quick
    db = Store(ROOT / os.getenv("DATA_DIR", "data"))
    if not office():
        logger.warning("LibreOffice не найден. DOCX — только по статистике Word.")
    dp = dispatcher(db, c)
    async with Bot(c["token"]) as bot:
        await bot.set_my_commands(
            [
                BotCommand(command=k, description=v)
                for k, v in [
                    ("start", "Главное меню"),
                    ("orders", "Мои заказы"),
                    ("privacy", "Личный кабинет"),
                    ("id", "Мой Telegram ID"),
                ]
            ]
        )
        me = await bot.get_me()
        runner = None
        previous_menu = await bot.get_chat_menu_button() if quick else None
        from webapp import launch

        c["bot_name"] = me.username
        runner = await launch(db, c, bot)
        if quick:
            local = f"http://127.0.0.1:{quick[1].getsockname()[1]}"
            if not await check_site(local, me.username):
                await runner.cleanup()
                raise RuntimeError("Не запускается локальный сайт")
            await check_site(c["url"], me.username, 4)
        if c["url"]:
            await bot.set_chat_menu_button(
                menu_button=MenuButtonWebApp(
                    text="Студия", web_app=WebAppInfo(url=c["url"])
                )
            )
        print(f"Студия запущена · @{me.username}", flush=True)
        task = asyncio.create_task(worker(bot, db))
        try:
            await dp.start_polling(bot, close_bot_session=False)
        finally:
            if previous_menu:
                with contextlib.suppress(TelegramAPIError, TimeoutError):
                    await bot.set_chat_menu_button(menu_button=previous_menu)
            if runner:
                await runner.cleanup()
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
            db.db.close()


if __name__ == "__main__":
    asyncio.run(main())
