"""Mini App. Приватные действия и файлы доступны по проверенной подписи Telegram."""

import asyncio
import hashlib
import os
import re
import secrets
import time
from pathlib import Path
from urllib.parse import parse_qsl

from aiogram.utils.web_app import safe_parse_webapp_init_data
from aiohttp import web

from chat import send_handoff
from pages import LIMIT, count
from storage import unpack
from studio import Studio

ROOT = Path(__file__).resolve().parent / "web"
PUBLIC = {
    "index.html",
    "style.css",
    "app.js",
    "book.css",
    "legal.js",
    "reviews.js",
    *(f"note{i}.webp" for i in range(6)),
    "grain.webp",
    "logo.webp",
    "hero.webp",
    "price.jpg",
    "manifest.webmanifest",
    "icon192.png",
    "icon512.png",
    "sw.js",
}
NAV = {"home", "start", "orders:0", "profile", "price", "gallery:0", "admin"}
TYPES = {
    "pdf": "application/pdf",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "png": "image/png",
    "mp4": "video/mp4",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}


def identity(c, raw):
    try:
        if not raw or len(raw) > 10000:
            raise ValueError()
        pairs = parse_qsl(raw, strict_parsing=True)
        if len(pairs) != len(dict(pairs)):
            raise ValueError()
        init = safe_parse_webapp_init_data(c["token"], raw)
        if not init.user or not -60 <= time.time() - init.auth_date.timestamp() <= 3600:
            raise ValueError()
        return init.user.id, init.user.username
    except Exception:
        raise web.HTTPUnauthorized(
            text="Откройте студию заново через Telegram."
        ) from None


def input_type(s):
    v = s.get("view")
    if v == "wizard":
        return s.get("step", "")
    if v == "ainput":
        return "admin_" + s["input"]
    return v or "consent"


async def parse_file(part, mode):
    name = Path(part.filename or "file").name
    ext = Path(name).suffix.lower()[1:]
    valid = {
        "source": ["docx", "pdf", "jpg", "jpeg", "png"],
        "admin_gallery": ["jpg", "jpeg", "png", "mp4"],
        "admin_photo": ["jpg", "jpeg", "png"],
    }
    valid["website"] = valid["source"] + ["txt", "doc", "rtf", "pptx", "odt", "xlsx"]
    if ext not in valid.get(mode, []):
        raise ValueError("Этот формат не подходит для текущего шага.")
    raw = bytearray()
    while chunk := await part.read_chunk(65536):
        raw.extend(chunk)
        if len(raw) > LIMIT:
            raise ValueError("Размер файла превышает 15 МБ.")
    raw = bytes(raw)
    if (
        not raw
        or not {
            "jpg": raw.startswith(b"\xff\xd8\xff"),
            "jpeg": raw.startswith(b"\xff\xd8\xff"),
            "png": raw.startswith(b"\x89PNG\r\n\x1a\n"),
            "mp4": raw[4:8] == b"ftyp",
            "pdf": b"%PDF-" in raw[:1024],
            "docx": raw.startswith(b"PK"),
            "txt": True,
            "doc": raw.startswith(bytes.fromhex("d0cf11e0")),
            "rtf": raw.startswith(b"{\\rtf"),
            "pptx": raw.startswith(b"PK"),
            "xlsx": raw.startswith(b"PK"),
            "odt": raw.startswith(b"PK"),
        }[ext]
    ):
        raise ValueError("Не удалось проверить формат файла.")
    key = secrets.token_hex(24)
    kind = (
        ("video" if ext == "mp4" else "photo")
        if mode.startswith("admin_")
        else "document"
    )
    m = dict(
        id=key,
        upload=key,
        type=kind,
        ext=ext,
        filename=(re.sub(r"[^\w .()-]", "_", name) or "file")[-100:],
        unique=hashlib.sha256(raw).hexdigest(),
    )
    if mode == "website" and ext not in ("pdf", "docx", "png", "jpg", "jpeg"):
        m.update(n=0, method="вручную")
    elif mode in ("website", "source"):
        if ext in ("pdf", "docx"):
            try:
                m["n"], m["method"] = await asyncio.to_thread(count, raw, ext)
            except Exception:
                if mode == "website":
                    m.update(n=0, method="вручную")
                    return m, raw
                raise ValueError(
                    "Не удалось прочитать файл. Пришлите PDF без пароля или фото."
                ) from None
        else:
            m.update(n=1, method="фото")
    return m, raw


@web.middleware
async def protections(request, handler):
    try:
        r = await handler(request)
    except ValueError as exc:
        r = web.Response(status=400, text=str(exc))
    except web.HTTPException as e:
        r = web.Response(status=e.status, text=e.text)
    r.headers["X-Content-Type-Options"] = "nosniff"
    r.headers["Referrer-Policy"] = "no-referrer"
    r.headers["Cache-Control"] = "no-store"
    r.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self' https://telegram.org; style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; media-src 'self' blob:; frame-ancestors https://web.telegram.org https://*.telegram.org 'self'; object-src 'none'; base-uri 'none'"
    )
    return r


def application(db, c, bot):
    app = web.Application(client_max_size=LIMIT + 65536, middlewares=[protections])
    locks = c.setdefault("_locks", [asyncio.Lock() for _ in range(257)])
    convert = asyncio.Semaphore(2)
    sessions = {}

    def state(u):
        user = db.user(u)
        return unpack(user["session"]) if user else {}

    def basic(u):
        return dict(
            prices=db.prices(),
            contact="https://t.me/" + c["contact"],
            admin=u in c.get("admins", (c["admin"],)),
            registered=bool(db.user(u)),
            bot=c.get("bot_name", ""),
        )

    async def static(request):
        name = request.match_info.get("name") or "index.html"
        if name not in PUBLIC:
            raise web.HTTPNotFound()
        return web.FileResponse(ROOT / name)

    async def config(request):
        return web.json_response(
            {
                "live": True,
                "bot": c.get("bot_name", ""),
                "prices": db.prices(),
                "contact": "https://t.me/" + c["contact"],
            }
        )

    async def media(request):
        u, _ = identity(c, request.headers.get("X-Telegram-Init-Data"))
        entry = sessions.get(u, {})
        m = entry.get("media", {}).get(request.match_info["ticket"])
        if not m or not db.user(u) or entry["rev"] != state(u).get("rev"):
            raise web.HTTPForbidden()
        ext = m.get("ext", "jpg")
        if m["type"] == "local":
            return web.FileResponse(ROOT / "price.jpg")
        if m.get("upload"):
            row = db.one("SELECT bytes FROM uploads WHERE key=?", m["upload"])
            if not row:
                raise web.HTTPNotFound()
            data = row[0]
        else:
            try:
                data = (await bot.download(m["id"], timeout=35)).getvalue()
            except Exception:
                raise web.HTTPBadGateway(text="Файл доступен в чате бота.") from None
        return web.Response(
            body=data, content_type=TYPES.get(ext, "application/octet-stream")
        )

    async def event(request):
        u, name = identity(c, request.headers.get("X-Telegram-Init-Data"))
        async with locks[u % len(locks)]:
            if request.query.get("open") == "1":
                return web.json_response(basic(u))
            session = sessions.get(u, {})
            s = state(u)
            action = request.query.get("action", "")
            m = None
            t = ""
            if action not in NAV:
                if (
                    not session
                    or session.get("rev") != s.get("rev")
                    or request.query.get("key") != session.get("key")
                ):
                    raise web.HTTPConflict(
                        text="Этот шаг изменился. Вернитесь в меню и откройте нужный раздел."
                    )
                if action == "input":
                    mode = input_type(s)
                    if mode == "receipt":
                        raise web.HTTPConflict(
                            text="Чек нужно прикрепить в личном чате с ботом."
                        )
                    action = ""
                    if request.content_type == "multipart/form-data":
                        if (
                            not db.user(u)
                            or (request.content_length or 0) > LIMIT + 65536
                        ):
                            raise ValueError("Файл слишком большой.")
                        reader = await request.multipart()
                        part = await reader.next()
                        if not part or part.name != "file":
                            raise ValueError("Выберите файл.")
                        async with convert:
                            m, raw = await parse_file(part, mode)
                        if state(u).get("rev") != session.get("rev"):
                            raise web.HTTPConflict(text="Повторите загрузку.")
                        with db.db:
                            db.run(
                                "INSERT INTO uploads VALUES(?,?,?)",
                                (
                                    m["upload"],
                                    None if mode.startswith("admin_") else u,
                                    raw,
                                ),
                            )
                    else:
                        if not request.content_length or request.content_length > 16000:
                            raise ValueError("Проверьте длину текста.")
                        t = (await request.text()).strip()
                else:
                    if action not in session["allowed"]:
                        raise web.HTTPForbidden()
            if action == "admin" and u not in c.get("admins", (c["admin"],)):
                raise web.HTTPForbidden()
            try:
                studio = Studio(db, {**c, "_web": True})
                replies = studio.handle(u, name, action, t, m)
            finally:
                if m:
                    db.clean_uploads(u)
            handoff = None
            if studio.handoff:
                status = await send_handoff(bot, db, c, u, studio.handoff)
                handoff = dict(status=status, order=studio.handoff["id"])
                if status == "closed":
                    replies = studio.handle(u, name, "orders:0")
            s = state(u)
            entry = dict(
                rev=s.get("rev"),
                key=secrets.token_hex(12),
                allowed=set(),
                media={},
                ts=time.time(),
            )
            if len(sessions) > 1000:
                for k in list(sessions):
                    if sessions[k]["ts"] < time.time() - 3600:
                        del sessions[k]
            sessions[u] = entry
            output = []
            for item in replies:
                if "to" in item:
                    await bot.send_message(chat_id=item["to"], text=item["body"])
                    continue
                rows = []
                for row in item.get("buttons") or []:
                    buttons = []
                    for label, v in row:
                        if v.startswith("webapp:"):
                            continue
                        if not v.startswith("https://"):
                            entry["allowed"].add(v)
                        buttons.append([label, v])
                    if buttons:
                        rows.append(buttons)
                block = dict(text=item["body"], buttons=rows)
                if f := item.get("media"):
                    ticket = secrets.token_urlsafe(20)
                    entry["media"][ticket] = f
                    block["media"] = dict(
                        ticket=ticket,
                        ext=f.get("ext", "jpg"),
                        name=f.get("filename", "Вложение"),
                    )
                output.append(block)
            return web.json_response(
                dict(
                    **basic(u),
                    key=entry["key"],
                    mode=input_type(s),
                    view=s.get("view"),
                    blocks=output,
                    handoff=handoff,
                )
            )

    from portal import routes

    routes(app, db, c, bot, parse_file)
    app.router.add_get("/api/config", config)
    app.router.add_post("/api/action", event)
    app.router.add_get("/api/media/{ticket}", media)
    app.router.add_get("/{name:.*}", static)
    return app


async def launch(db, c, bot):
    runner = web.AppRunner(application(db, c, bot), access_log=None)
    await runner.setup()
    if os.getenv("RENDER_EXTERNAL_URL") or os.getenv("RENDER") == "true":
        host = "0.0.0.0"
        port = int(os.getenv("PORT", "10000"))
    else:
        host = os.getenv("WEB_HOST", "127.0.0.1")
        port = int(os.getenv("WEB_PORT", "8080"))
    if c.get("_socket"):
        await web.SockSite(runner, c["_socket"]).start()
    else:
        await web.TCPSite(runner, host, port).start()
    print(f"Mini App · {c.get('url') or f'http://{host}:{port}'}", flush=True)
    return runner
