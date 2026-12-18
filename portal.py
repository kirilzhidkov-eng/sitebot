"""Website API. Only a verified Telegram contact can receive a website login code."""

import asyncio, hashlib, hmac, re, secrets, time
from datetime import datetime
from aiohttp import web
from aiogram.types import ReplyKeyboardMarkup, KeyboardButton, ReplyKeyboardRemove
from storage import pack, unpack, now, STATUS, stamp
from pricing import KINDS, PAPER, INK, TAKE, STYLE, calculate
from studio import Studio, data_files, order_text, ident
from pages import LIMIT


def normalize(phone):
    digits = re.sub(r"[ ()+\-]", "", str(phone))
    if not re.fullmatch(r"[1-9][0-9]{7,14}", digits):
        raise ValueError("Введите телефон с кодом страны.")
    if digits.startswith("8") and len(digits) == 11:
        digits = "7" + digits[1:]
    return "+" + digits


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def clock():
    return int(time.time())


def check(test, msg):
    if not test:
        raise ValueError(msg)


def issue(c, phone):
    s = c["_otp"][phone]
    code = f"{secrets.randbelow(1000000):06d}"
    s.update(hash=digest(s["key"] + code), until=clock() + 60)
    return (
        "Код входа на сайт студии · "
        + code
        + "\nДействует 60 секунд. Никому не сообщайте код. Если вы его не запрашивали, проигнорируйте сообщение."
    )


async def handle_login(db, c, bot, msg):
    u = msg.from_user.id
    auth = c.setdefault("_otp", {})
    pending = c.setdefault("_binding", {})
    t = msg.text or ""
    if t.startswith("/start bind_"):
        token = t.split("bind_", 1)[1]
        phone = next(
            (
                p
                for p, s in auth.items()
                if s["key"] == token and s["binding"] > clock()
            ),
            None,
        )
        if not phone:
            await bot.send_message(
                u, "Ссылка устарела. Запросите вход на сайте ещё раз."
            )
        else:
            pending[u] = (phone, token)
            await bot.send_message(
                u,
                f"Для входа в студию подтвердите свой номер •••{phone[-4:]}. Нажимая кнопку, вы соглашаетесь на сохранение номера, Telegram ID и имени пользователя для авторизации и заказов. Оператор — {c['operator']}. Для отмены отправьте /start.",
                reply_markup=ReplyKeyboardMarkup(
                    keyboard=[
                        [
                            KeyboardButton(
                                text="Поделиться номером", request_contact=True
                            )
                        ]
                    ],
                    resize_keyboard=True,
                    one_time_keyboard=True,
                ),
            )
        return True
    if u not in pending:
        return False
    if t.startswith("/"):
        pending.pop(u, None)
        return False
    if not msg.contact:
        return False
    phone, token = pending[u]
    s = auth.get(phone, {})
    try:
        same = msg.contact.user_id == u and normalize(msg.contact.phone_number) == phone
    except ValueError:
        same = False
    if not same:
        await bot.send_message(
            u, "Номер не совпадает. Отправьте свой контакт кнопкой ниже."
        )
        return True
    pending.pop(u, None)
    if (
        s.get("key") != token
        or s.get("binding", 0) <= clock()
        or s.get("hash")
        or db.one("SELECT 1 FROM account WHERE phone=? OR uid=?", phone, u)
    ):
        text = "Привязка недоступна или ссылка устарела. Вернитесь на сайт и запросите код заново."
    else:
        db.register(u, msg.from_user.username)
        with db.db:
            db.run("INSERT INTO account(uid,phone) VALUES(?,?)", (u, phone))
        s["uid"] = u
        text = issue(c, phone)
    await bot.send_message(u, text, reply_markup=ReplyKeyboardRemove())
    return True


def routes(app, db, c, bot, parse_file):
    codes = c.setdefault("_otp", {})
    admins = c.get("admins", (c["admin"],))
    throttle = {}
    convert = asyncio.Semaphore(2)

    def uid(req):
        row = db.one(
            "SELECT uid FROM login WHERE token=? AND expires>?",
            digest(req.cookies.get("studio", "")),
            clock(),
        )
        if not row:
            raise web.HTTPUnauthorized(text="Войдите на сайт ещё раз.")
        return row[0]

    def guard(req):
        if req.headers.get("X-Studio") != "1":
            raise web.HTTPForbidden()

    async def body(req):
        guard(req)
        check(
            req.content_type == "application/json"
            and (req.content_length or 0) < 65536,
            "Неверный формат.",
        )
        d = await req.json()
        check(isinstance(d, dict), "Нужен объект.")
        return d

    async def auth(req):
        data = await body(req)
        phone = normalize(data.get("phone"))
        ts = clock()
        s = codes.get(phone, {})
        if s.get("blocked", 0) > ts:
            raise ValueError("Слишком много попыток. Попробуйте через 10 минут.")
        if req.match_info["mode"] == "code":
            check(data.get("agree") is True, "Подтвердите согласие.")
            check(
                max(s.get("sent", 0) + 60, s.get("until", 0)) <= ts,
                "Следующий код можно запросить через 60 секунд.",
            )
            for k, v in list(codes.items()):
                if max(v["sent"] + 900, v.get("blocked", 0)) <= ts:
                    codes.pop(k)
            ip = req.remote
            if c.get("url") and not c.get("pages") and req.headers.get("X-Real-IP"):
                ip = req.headers["X-Real-IP"]
            for addr, deadline in list(throttle.items()):
                if deadline[0] <= ts:
                    throttle.pop(addr)
            limits = throttle.setdefault(ip, [ts + 600, 0])
            check(
                limits[1] < 40 and len(codes) < 5000,
                "Превышен лимит запросов. Попробуйте позже.",
            )
            limits[1] += 1
            key = secrets.token_urlsafe(24)
            codes[phone] = dict(key=key, sent=ts, binding=ts + 300, tries=0)
            row = db.one("SELECT uid FROM account WHERE phone=?", phone)
            if not row:
                return web.json_response(
                    {"bind": "https://t.me/" + c["bot_name"] + "?start=bind_" + key}
                )
            codes[phone]["uid"] = row[0]
            try:
                await bot.send_message(row[0], issue(c, phone))
            except Exception:
                codes[phone].pop("hash", None)
                raise ValueError(
                    "Бот не смог отправить код. Откройте его, нажмите /start и повторите через минуту."
                ) from None
            return web.json_response({"sent": True})
        check(
            s.get("until", 0) > ts and s.get("hash"), "Код ещё не выдан или уже истёк."
        )
        if not hmac.compare_digest(s["hash"], digest(s["key"] + str(data.get("code")))):
            s["tries"] += 1
            if s["tries"] >= 5:
                s.update(blocked=ts + 600, hash="")
                raise ValueError("Пять ошибок. Вход приостановлен на 10 минут.")
            raise ValueError("Неверный код.")
        row = db.one("SELECT uid FROM account WHERE phone=?", phone)
        check(row and row[0] == s.get("uid"), "Запросите код заново.")
        s["hash"] = ""
        token = secrets.token_urlsafe(36)
        with db.db:
            db.run(
                "UPDATE users SET consent=?,version=? WHERE uid=?",
                (stamp(), "site-2", row[0]),
            )
            db.run("DELETE FROM login WHERE expires<=?", (ts,))
            db.run(
                "INSERT INTO login VALUES(?,?,?)", (digest(token), row[0], ts + 2592000)
            )
        res = web.json_response({"ok": True})
        res.set_cookie(
            "studio",
            token,
            max_age=2592000,
            httponly=True,
            secure=bool(c.get("url")) or req.secure,
            samesite="Lax",
            path="/",
        )
        return res

    def blocked():
        return db.setting("blocked", "").split()

    async def public(req):
        return web.json_response(
            dict(
                prices=db.prices(),
                paused=db.setting("paused") == "1",
                blocked=blocked(),
                today=now().date().isoformat(),
                operator=c["operator"],
                address=c.get("operator_address"),
                email=c.get("privacy_email"),
                hosting=c.get("hosting_info"),
                contact="https://t.me/" + c["contact"],
                bot=c.get("bot_name", ""),
                gallery=[
                    dict(id=r["id"], video=unpack(r["media"])["type"] == "video")
                    for r in db.all(
                        "SELECT * FROM gallery WHERE studio=1 ORDER BY id DESC"
                    )
                ],
            )
        )

    def owned(u, i):
        row = db.one("SELECT * FROM orders WHERE uid=? AND id=?", u, i)
        if not row:
            raise web.HTTPNotFound(text="Заказ не найден.")
        return row

    def account(u):
        a = db.one("SELECT * FROM account WHERE uid=?", u)
        user = db.user(u)
        orders = []
        for r in db.all(
            "SELECT o.*,reason FROM orders o LEFT JOIN rejections ON oid=o.id WHERE uid=? ORDER BY id DESC",
            u,
        ):
            d = unpack(r["details"])
            files = []
            for j, m in enumerate(
                [
                    *d["files"],
                    d.get("sample"),
                    unpack(r["receipt"]) if r["receipt"] else None,
                ]
            ):
                if m:
                    files.append(
                        dict(
                            name=(
                                (
                                    "Чек · "
                                    if j > len(d["files"])
                                    else "Почерк · "
                                    if j == len(d["files"])
                                    else ""
                                )
                                + (m.get("filename") or "Вложение " + str(j + 1))
                            ),
                            preview=m.get("upload")
                            if m.get("ext") in ("jpg", "jpeg", "png")
                            else None,
                            url=f"/site/file/{r['id']}/{j}",
                        )
                    )
            orders.append(
                dict(
                    id=r["id"],
                    status=r["status"],
                    label=STATUS[r["status"]],
                    created=r["created"],
                    updated=r["updated"],
                    paid=r["paid_at"],
                    stars=r["stars"],
                    review=r["review"],
                    reason=r["reason"] if r["status"] == "pay" else None,
                    attempt=r["attempt"],
                    total=r["total"],
                    bill=unpack(r["bill"]),
                    details={
                        k: d.get(k)
                        for k in (
                            "kind",
                            "paper",
                            "pages",
                            "style",
                            "ink",
                            "take",
                            "date",
                            "wish",
                            "topic",
                            "books",
                            "pens",
                            "sleeve",
                        )
                    },
                    files=files,
                )
            )
        sample = media(u, a["sample"]) if a["sample"] else None
        return dict(
            sample=dict(key=a["sample"], name=sample["filename"]) if sample else None,
            phone=a["phone"],
            hand=bool(user["hand"]),
            deleting=bool(user["erase"]),
            draft=unpack(a["draft"]),
            orders=orders,
            payment=Studio(db, c).payinfo()
            if any(o["status"] == "pay" for o in orders)
            else {},
            pickup=c["pickup"],
        )

    async def me(req):
        return web.json_response(account(uid(req)))

    async def file(req):
        if "gallery" in req.match_info:
            row = db.one(
                "SELECT media FROM gallery WHERE studio=1 AND id=?",
                req.match_info["gallery"],
            )
            if not row:
                raise web.HTTPNotFound()
            m = unpack(row[0])
            mime = "video/mp4" if m["type"] == "video" else "image/jpeg"
            headers = {}
        else:
            r = owned(uid(req), req.match_info["order"])
            d = unpack(r["details"])
            items = [
                *d["files"],
                d.get("sample"),
                unpack(r["receipt"]) if r["receipt"] else None,
            ]
            j = int(req.match_info["index"])
            if j >= len(items) or not items[j]:
                raise web.HTTPNotFound()
            m = items[j]
            mime = "application/octet-stream"
            from urllib.parse import quote

            headers = {
                "Content-Disposition": "attachment; filename*=UTF-8''"
                + quote(m.get("filename") or "file." + m.get("ext", "bin"), safe="")
            }
        if m.get("upload"):
            row = db.one("SELECT bytes FROM uploads WHERE key=?", m["upload"])
            if not row:
                raise web.HTTPNotFound()
            data = row[0]
        else:
            try:
                data = (await bot.download(m["id"], timeout=35)).getvalue()
            except Exception:
                raise web.HTTPBadGateway(text="Не удалось загрузить файл.") from None
        return web.Response(body=data, headers=headers, content_type=mime)

    async def preview(req):
        key = req.match_info["key"]
        u = uid(req)
        m = media(u, key)
        if m["ext"] not in ("jpg", "jpeg", "png", "pdf"):
            raise web.HTTPNotFound()
        raw = db.one("SELECT bytes FROM uploads WHERE owner=? AND key=?", u, key)[0]
        mime = {"png": "image/png", "pdf": "application/pdf"}.get(
            m["ext"], "image/jpeg"
        )
        return web.Response(
            body=raw,
            content_type=mime,
            headers={
                "Content-Disposition": "attachment" if m["ext"] == "pdf" else "inline",
                "Cross-Origin-Resource-Policy": "same-origin",
            },
        )

    async def upload(req):
        guard(req)
        u = uid(req)
        check(
            (req.content_length or 0) <= LIMIT + 65536
            and req.content_type == "multipart/form-data",
            "Выберите файл до 15 МБ.",
        )
        part = await (await req.multipart()).next()
        check(part and part.filename, "Нет файла.")
        async with convert:
            m, raw = await parse_file(part, "website")
        check(uid(req) == u, "Повторите вход.")
        check(
            db.one(
                "SELECT coalesce(sum(length(bytes)),0) FROM uploads WHERE owner=?", u
            )[0]
            + len(raw)
            <= 500 * 1024**2,
            "Лимит вложений 500 МБ. Свяжитесь со студией.",
        )
        with db.db:
            db.run("INSERT INTO uploads VALUES(?,?,?)", (m["upload"], u, raw))
            db.run(
                "INSERT INTO sitefiles VALUES(?,?,?)", (m["upload"], pack(m), clock())
            )
        return web.json_response(dict(key=m["upload"], name=m["filename"], n=m["n"]))

    def media(u, key):
        row = db.one(
            "SELECT meta FROM sitefiles JOIN uploads USING(key) WHERE key=? AND owner=?",
            str(key),
            u,
        )
        check(row, "Файл недоступен. Загрузите его ещё раз.")
        return unpack(row[0])

    def num(n, low=1, high=1000):
        check(
            type(n) is int and low <= n <= high,
            f"Нужно целое число от {low} до {high}.",
        )
        return n

    def order(u, p, confirm):
        check(
            not db.user(u)["erase"] and db.setting("paused") != "1",
            "Сейчас нельзя оформить новый заказ.",
        )
        d = {}
        for k, options in [
            ("kind", KINDS),
            ("style", STYLE),
            ("ink", INK),
            ("paper", PAPER),
            ("take", TAKE),
        ]:
            check(str(p.get(k)) in options, "Выберите все параметры.")
            d[k] = p[k]
        for k in ["books", "pens", "sleeve"]:
            d[k] = num(p.get(k), int(k != "sleeve"), 100)
        for k, n in [("topic", 250), ("wish", 500), ("promo", 20)]:
            d[k] = str(p.get(k, "")).strip()
            check(len(d[k]) <= n, "Слишком длинный текст.")
        d["promo"] = d["promo"].upper()
        pct = db.pct(d["promo"])
        check(not d["promo"] or pct, "Промокод не найден.")
        d["files"] = []
        d["without"] = p.get("without") is True
        if d["without"]:
            check(d["topic"], "Укажите тему.")
            d["pages"] = num(p.get("pages"))
        else:
            files = p.get("files")
            check(
                isinstance(files, list) and 1 <= len(files) <= 30,
                "Прикрепите от 1 до 30 файлов.",
            )
            for f in files:
                check(isinstance(f, dict), "Выберите файл.")
                m = media(u, f.get("key"))
                m["n"] = m["n"] or num(f.get("n"))
                d["files"].append(m)
            d["pages"] = num(sum(x["n"] for x in d["files"]))
        if d["style"] == "saved":
            check(db.user(u)["hand"], "Почерк ещё не внесён в базу.")
        if d["style"] == "new":
            check(not db.user(u)["hand"], "Ваш почерк уже есть в базе.")
            for old in db.all(
                "SELECT details FROM orders WHERE uid=? AND status!='cancel' AND hand_added=0",
                u,
            ):
                check(
                    unpack(old[0])["style"] != "new",
                    "Внесение почерка уже заказано. Дождитесь подтверждения администратора.",
                )
            if p.get("sample"):
                d["sample"] = media(u, p["sample"])
                check(
                    d["sample"]["ext"] in ("jpg", "jpeg", "png", "pdf"),
                    "Нужен образец JPG, PNG или PDF.",
                )
        try:
            date = datetime.strptime(str(p.get("date")), "%Y-%m-%d").date()
        except ValueError:
            raise ValueError("Выберите дату.") from None
        d["date"] = date.strftime("%d.%m.%Y")
        check(
            date >= now().date() and d["date"] not in blocked(), "Эта дата недоступна."
        )
        b = calculate(d, db.prices(), pct)
        if not confirm:
            return dict(bill=b)
        check(
            b["total"] == p.get("total"),
            "Стоимость изменилась. Проверьте сумму заново.",
        )
        i = db.create(u, d, b)
        db.run("INSERT INTO submissions VALUES(?,?,?)", (u, p["nonce"], i))
        db.run("UPDATE account SET draft='{}' WHERE uid=?", (u,))
        db.queue(
            admins,
            "Новый заказ с сайта · "
            + ident(db.user(u))
            + "\n"
            + order_text(db.order(i)),
            [[("Открыть", f"a:order:{i}")]],
            owner=u,
        )
        db.queue(
            u, f"Заказ CS-{i:06} создан. Итог {b['total']} ₽. Прикрепите чек на сайте."
        )
        return dict(id=i)

    async def action(req):
        u = uid(req)
        p = await body(req)
        check(u == uid(req), "Войдите заново.")
        act = req.match_info["act"]
        with db.db:
            if act == "logout":
                db.run(
                    "DELETE FROM login WHERE token=?", (digest(req.cookies["studio"]),)
                )
                res = web.json_response({})
                res.del_cookie("studio")
                return res
            if act == "sample":
                key = p.get("key")
                if key is not None:
                    check(
                        isinstance(key, str)
                        and media(u, key)["ext"] in ("jpg", "jpeg", "png", "pdf"),
                        "Прикрепите JPG, PNG или PDF.",
                    )
                old = db.one("SELECT draft,sample FROM account WHERE uid=?", u)
                draft = unpack(old[0])
                if old[1] and draft.get("sample") == old[1]:
                    draft.pop("sample", None)
                    draft.pop("sampleName", None)
                db.run(
                    "UPDATE account SET sample=?,draft=? WHERE uid=?",
                    (key, pack(draft), u),
                )
                return web.json_response({"ok": True})
            if act == "draft":
                check(
                    isinstance(p.get("files"), list)
                    and len(p["files"]) <= 30
                    and all(
                        isinstance(f, dict) and isinstance(f.get("key"), str)
                        for f in p["files"]
                    ),
                    "Проверьте материалы.",
                )
                check(
                    type(p.get("nonce")) is str
                    and re.fullmatch("[a-zA-Z0-9-]{12,64}", p["nonce"]),
                    "Обновите страницу.",
                )
                check(
                    not db.one(
                        "SELECT 1 FROM submissions WHERE uid=? AND nonce=?",
                        u,
                        p["nonce"],
                    ),
                    "Заказ уже оформлен.",
                )

                db.run("UPDATE account SET draft=? WHERE uid=?", (pack(p), u))
            elif act in ("quote", "order"):
                if act == "order":
                    check(
                        re.fullmatch("[a-zA-Z0-9-]{12,64}", str(p.get("nonce", ""))),
                        "Обновите страницу.",
                    )
                    prior = db.one(
                        "SELECT oid FROM submissions WHERE uid=? AND nonce=?",
                        u,
                        p["nonce"],
                    )
                    if prior:
                        return web.json_response(dict(id=prior[0]))
                return web.json_response(order(u, p, act == "order"))
            elif act == "delete":
                if db.active(u):
                    db.run("UPDATE users SET erase=1,news=0 WHERE uid=?", (u,))
                    db.queue(
                        admins,
                        "Удаление после завершения заказов · " + ident(db.user(u)),
                        owner=u,
                    )
                    return web.json_response({"delayed": True})
                db.erase(u)
            else:
                r = owned(u, num(p.get("id"), 1, 2147483647))
                i = r["id"]
                if act == "review":
                    check(r["status"] == "done" and not r["stars"], "Отзыв недоступен.")
                    stars = num(p.get("stars"), 1, 5)
                    review = str(p.get("text", ""))[:500]
                    db.run(
                        "UPDATE orders SET stars=?,review=? WHERE id=?",
                        (stars, review, i),
                    )
                    db.queue(admins, f"Отзыв №{i} · {stars}/5\n{review}", owner=u)
                elif act == "receipt":
                    m = media(u, p.get("key"))
                    check(
                        m["ext"] in ("pdf", "jpg", "jpeg", "png"),
                        "Чек нужен в PDF, JPG или PNG.",
                    )
                    check(
                        db.change(i, "pay", "check", num(p.get("attempt"), 0), m),
                        "Этот чек уже обработан. Обновите заказы.",
                    )
                    r = db.order(i)
                    db.queue(
                        admins,
                        "Чек с сайта · " + ident(db.user(u)) + "\n" + order_text(r),
                        [[("Открыть", f"a:order:{i}")]],
                        owner=u,
                    )
                    for x in data_files(r):
                        db.queue(admins, owner=u, **x)
                    db.queue(u, f"Чек по заказу №{i} получен. Ждите проверки.")
                elif act == "cancel":
                    check(
                        db.change(i, "pay", "cancel", num(p.get("attempt"), 0)),
                        "Статус изменился.",
                    )
                    db.queue(admins, f"Заказ №{i} отменён клиентом.", owner=u)
                else:
                    raise web.HTTPNotFound()
        if act == "delete" or (
            act == "cancel" and db.user(u)["erase"] and not db.active(u)
        ):
            if db.user(u):
                with db.db:
                    db.erase(u)
            db.backup(purge=u)
        return web.json_response({})

    app.router.add_get("/site/config", public)
    app.router.add_get("/site/me", me)
    app.router.add_get(r"/site/preview/{key:[a-f0-9]+}", preview)
    app.router.add_get(r"/site/gallery/{gallery:\d+}", file)
    app.router.add_get(r"/site/file/{order:\d+}/{index:\d+}", file)
    app.router.add_post("/site/auth/{mode:code|verify}", auth)
    app.router.add_post("/site/upload", upload)
    app.router.add_post("/site/{act}", action)
