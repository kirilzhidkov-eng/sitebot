"""Integration tests with real SQLite, HTTP and mock Telegram delivery."""

import re
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from aiohttp.test_utils import TestClient, TestServer
from aiohttp import FormData, CookieJar
from test_studio import CFG
from webapp import application
from storage import Store, unpack
from studio import Studio
from portal import handle_login

PHONE = "+79990001122"


class Portal(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Store(self.temp.name)
        self.bot = AsyncMock()
        self.c = dict(CFG, admins=(99, 98), bot_name="TestBot", url="")
        self.clock = patch("portal.clock", return_value=1800000000)
        self.now = self.clock.start()
        self.http = TestClient(
            TestServer(application(self.db, self.c, self.bot)),
            cookie_jar=CookieJar(unsafe=True),
        )
        await self.http.start_server()
        for u in (98, 99):
            self.db.register(u, None)

    async def asyncTearDown(self):
        self.clock.stop()
        await self.http.close()
        self.db.db.close()
        self.temp.cleanup()

    async def post(self, path, data, status=200):
        r = await self.http.post("/site/" + path, json=data, headers={"X-Studio": "1"})
        self.assertEqual(r.status, status, await r.text())
        if status == 200:
            return await r.json()

    async def me(self):
        return await (await self.http.get("/site/me")).json()

    async def bind(self):
        r = await self.post("auth/code", dict(phone=PHONE, agree=True))
        msg = SimpleNamespace(
            from_user=SimpleNamespace(id=1, username="tester"),
            text="/start " + r["bind"].split("start=")[1],
            contact=None,
        )
        await handle_login(self.db, self.c, self.bot, msg)
        msg.text = None
        msg.contact = SimpleNamespace(phone_number=PHONE, user_id=2)
        await handle_login(self.db, self.c, self.bot, msg)
        self.assertIsNone(self.db.user(1))
        msg.contact.user_id = 1
        await handle_login(self.db, self.c, self.bot, msg)
        return re.search(r"[0-9]{6}", self.bot.send_message.call_args.args[1])[0]

    async def upload(self, data, name):
        form = FormData()
        form.add_field("file", data, filename=name)
        r = await self.http.post("/site/upload", data=form, headers={"X-Studio": "1"})
        self.assertEqual(r.status, 200, await r.text())
        return await r.json()

    async def test_saved_sample(self):
        await self.post("auth/verify", dict(phone=PHONE, code=await self.bind()))
        self.assertEqual(self.db.user(1)["version"], "site-2")
        img = b"\x89PNG\r\n\x1a\n" + bytes(56)
        pic = await self.upload(img, "letters.png")
        txt = await self.upload(b"secret", "book.txt")
        await self.post("sample", txt, 400)
        await self.post("sample", pic)
        self.db.run("UPDATE sitefiles SET created=0")
        self.db.clean_uploads(1)
        self.assertEqual((await self.me())["sample"]["key"], pic["key"])
        url = "/site/preview/" + pic["key"]
        self.assertEqual(await (await self.http.get(url)).read(), img)
        with self.db.db:
            self.db.run("INSERT INTO account(uid,phone) VALUES(98,'+79999990098')")
            self.db.run("UPDATE login SET uid=98")
        await self.post("sample", pic, 400)
        self.assertEqual((await self.http.get(url)).status, 400)
        self.assertIsNone((await self.me())["sample"])
        self.db.run("UPDATE login SET uid=1")
        await self.post("sample", {"key": None})
        self.db.clean_uploads(1)
        self.assertIsNone((await self.me())["sample"])
        self.assertEqual((await self.http.get(url)).status, 400)
        await self.post("logout", {})
        self.assertEqual((await self.http.get(url)).status, 401)

    async def test_studio_gallery(self):
        with self.db.db:
            self.db.run(
                """INSERT INTO gallery(media) VALUES('{"type":"photo","id":"previous"}')"""
            )

        async def gallery():
            return (await (await self.http.get("/site/config")).json())["gallery"]

        self.assertEqual(await gallery(), [])
        self.assertEqual((await self.http.get("/site/gallery/1")).status, 404)
        Studio(self.db, self.c).handle(98, None, "a:publish:1:1:0")
        self.assertEqual(await gallery(), [{"id": 1, "video": False}])
        Studio(self.db, self.c).handle(99, None, "a:publish:1:0:0")
        self.assertEqual(await gallery(), [])

    async def test_coursework(self):
        await self.post("auth/verify", dict(phone=PHONE, code=await self.bind()))
        d = dict(
            files=[],
            nonce="coursework-test",
            kind="course",
            without=True,
            topic="История",
            pages=5,
            books=1,
            pens=1,
            sleeve=0,
            style="new",
            paper="grid",
            ink="blue",
            take="self",
            date="2099-01-05",
        )
        self.assertEqual((await self.post("quote", d))["bill"]["total"], 1480)
        await self.post("order", dict(d, total=1480))
        self.assertEqual((await self.me())["orders"][0]["details"]["kind"], "course")

    async def test_public_assets(self):
        for name in [
            "book.css",
            "reviews.js",
            "legal.js",
            *[f"note{i}.webp" for i in range(6)],
        ]:
            response = await self.http.get("/" + name)
            self.assertEqual(response.status, 200)
            await response.read()

    async def test_login(self):
        code = await self.bind()
        await self.post("auth/code", dict(phone=PHONE, agree=True), 400)
        self.now.return_value += 60
        await self.post("auth/verify", dict(phone=PHONE, code=code), 400)
        await self.post("auth/code", dict(phone=PHONE, agree=True))
        for _ in range(5):
            await self.post("auth/verify", dict(phone=PHONE, code="invalid"), 400)
        self.now.return_value += 61
        await self.post("auth/code", dict(phone=PHONE, agree=True), 400)
        self.now.return_value += 600
        await self.post("auth/code", dict(phone=PHONE, agree=True))
        code = re.search(r"[0-9]{6}", self.bot.send_message.call_args.args[1])[0]
        await self.post("auth/verify", dict(phone=PHONE, code=code))
        await self.post("auth/verify", dict(phone=PHONE, code=code), 400)
        self.assertEqual((await self.me())["phone"], PHONE)
        await self.post("logout", {})
        self.assertEqual((await self.http.get("/site/me")).status, 401)

    async def test_flow(self):
        await self.post("auth/verify", dict(phone=PHONE, code=await self.bind()))
        pic = b"\x89PNG\r\n\x1a\n" + bytes(50)
        one = await self.upload(pic, "pic.png")
        two = await self.upload(b"sample", "test.txt")
        two["n"] = 1
        d = dict(
            files=[one, two],
            nonce="nonce-for-order",
            kind="essay",
            books=1,
            pens=1,
            sleeve=0,
            style="std",
            paper="grid",
            ink="blue",
            take="self",
            date="2099-01-05",
        )
        await self.post("draft", d)
        self.assertEqual((await self.me())["draft"], d)
        self.assertEqual((await self.post("quote", d))["bill"]["total"], 300)
        await self.post("order", dict(d, total=1), 400)
        d["total"] = 300
        for _ in range(2):
            self.assertEqual((await self.post("order", d))["id"], 1)
        self.assertEqual(len((await self.me())["orders"]), 1)
        self.assertEqual((await self.http.get("/site/file/1/1")).status, 200)
        rec = await self.upload(pic, "check.png")
        await self.post("receipt", dict(id=1, key=rec["key"], attempt=0))
        for u in (98, 99):
            self.assertTrue(
                any(
                    unpack(r[0]).get("buttons") and "Чек №1" in unpack(r[0])["body"]
                    for r in self.db.all("SELECT payload FROM queue WHERE uid=?", u)
                )
            )

        def move(u, a, t=""):
            return Studio(self.db, self.c).handle(u, None, a, t)

        move(98, "move:1:check:pay:1")
        move(98, "", "Нужна дата")
        self.assertEqual((await self.me())["orders"][0]["reason"], "Нужна дата")
        await self.post("receipt", dict(id=1, key=rec["key"], attempt=1))
        move(99, "move:1:check:paid:1")
        self.assertEqual(self.db.order(1)["status"], "check")
        move(99, "move:1:check:paid:2")
        move(98, "move:1:check:paid:2")
        self.assertEqual(
            self.db.one(
                "SELECT count(*) FROM queue WHERE payload LIKE '%Перевод одобрен%'"
            )[0],
            1,
        )
        for a, b in [("paid", "work"), ("work", "ready"), ("ready", "done")]:
            move(98, f"move:1:{a}:{b}:2")
        await self.post("review", dict(id=1, stars=5, text="Хорошо"))
        self.db.backup()
        await self.post("delete", {})
        self.assertIsNone(self.db.user(1))
        self.assertFalse(self.db.all("SELECT * FROM account"))
        self.assertEqual((await self.http.get("/site/file/1/1")).status, 401)
