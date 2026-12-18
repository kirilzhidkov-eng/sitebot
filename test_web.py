"""Запросы к реальному HTTP-обработчику с локальной тестовой подписью."""

import hashlib
import hmac
import io
import json
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock
from urllib.parse import urlencode

from aiogram import Bot
from aiogram.types import Message, Update
from aiohttp import FormData
from aiohttp.test_utils import TestClient, TestServer
from pypdf import PdfWriter

from main import deliver_next, dispatcher
from storage import Store
from test_studio import CFG
from webapp import application

TOKEN = "123456:TEST_TEST_TEST"


def headers(u, offset=0):
    d = dict(
        auth_date=str(int(time.time()) + offset),
        user=json.dumps({"id": u, "first_name": "Sample", "is_bot": False}),
    )
    key = hmac.digest(b"WebAppData", TOKEN.encode(), "sha256")
    d["hash"] = hmac.new(
        key, "\n".join(f"{k}={v}" for k, v in sorted(d.items())).encode(), hashlib.sha256
    ).hexdigest()
    return {"X-Telegram-Init-Data": urlencode(d)}


def document():
    buf = io.BytesIO()
    w = PdfWriter()
    for _ in range(10):
        w.add_blank_page(10, 10)
    w.write(buf)
    form = FormData()
    form.add_field("file", buf.getvalue(), filename="ten.pdf", content_type="application/pdf")
    return form


class Mini(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Store(self.temp.name)
        self.bot = AsyncMock()
        self.c = dict(CFG, token=TOKEN, url="https://studio.example.com")
        self.http = TestClient(TestServer(application(self.db, self.c, self.bot)))
        await self.http.start_server()
        self.last = {}

    async def test_site_probe(self):
        from main import check_site
        self.c["bot_name"] = "studio_test"
        url = str(self.http.make_url("/")).rstrip("/")
        self.assertTrue(await check_site(url, "studio_test"))
        self.assertFalse(await check_site(url, "other_bot"))
        html = await (await self.http.get("/")).text()
        self.assertIn('script async src="https://telegram.org/', html)

    async def asyncTearDown(self):
        await self.http.close()
        self.db.db.close()
        self.temp.cleanup()

    async def event(self, a, uid=1, data=None):
        old = self.last.get(uid, {})
        if a.startswith("!"):
            a = next(
                val
                for block in old["blocks"]
                for row in block["buttons"]
                for _, val in row
                if val.startswith("~") and val.endswith(":" + a[1:])
            )
        res = await self.http.post(
            "/api/action",
            params={"action": a, "key": old.get("key", "")},
            headers=headers(uid),
            data=data,
        )
        self.assertEqual(res.status, 200, await res.text())
        self.last[uid] = await res.json()
        return self.last[uid]

    async def test_temporary_link(self):
        import asyncio

        from run_with_site import address

        stream = asyncio.StreamReader()
        stream.feed_data(b"Preparing...\n| https://test-studio.trycloudflare.com    |\n")
        stream.feed_eof()
        self.assertEqual(await address(stream), "https://test-studio.trycloudflare.com")

    async def test_restore_draft_from_chat(self):
        from studio import Studio

        for a in ["profile", "agree", "start", "!v:essay"]:
            await self.event(a)
        await self.event("input", data=document())
        replies = Studio(self.db, self.c).handle(1, None, "start")
        self.assertIn("черновик", replies[0]["body"])
        action = replies[0]["buttons"][0][0][1]
        r = Studio(self.db, self.c).handle(1, None, action)
        self.assertIn("10 стр.", r[0]["body"])
        self.assertEqual(self.db.one("SELECT count(*) FROM uploads")[0], 1)

    async def test_invalid_signature(self):
        for h in [{}, headers(1, -3700), headers(1, 500), {"X-Telegram-Init-Data": "abc"}]:
            self.assertEqual((await self.http.post("/api/action", headers=h)).status, 401)
        self.assertIsNone(self.db.user(1))

    async def test_static(self):
        r = await self.http.get("/")
        html = await r.text()
        self.assertIn("data-live", html)
        self.assertIn("telegram-web-app.js", html)
        self.assertEqual((await self.http.get("/.env")).status, 404)
        self.assertEqual((await self.http.get("/main.py")).status, 404)
        self.assertEqual((await self.http.get("/hero.webp")).status, 200)
        self.assertNotIn(TOKEN, await (await self.http.get("/api/config")).text())

    async def test_admin_guard(self):
        r = await self.http.post("/api/action?action=admin", headers=headers(1))
        self.assertEqual(r.status, 403)

    async def quoted(self):
        for a in ["profile", "agree", "start", "!v:essay"]:
            await self.event(a)
        r = await self.event("input", data=document())
        self.assertIn("10 стр.", str(r))
        for a in [
            "!files",
            "!v:grid",
            "!v:blue",
            "!v:new",
            "!v:no",
            "!skip",
            "!v:self",
            "!skip",
            "!skip",
        ]:
            await self.event(a)
        self.assertIn("Перейти к оплате в боте", str(self.last[1]))

    async def test_order(self):
        from studio import Studio
        from test_studio import PIC

        await self.quoted()
        r = await self.event("!confirm")
        self.assertEqual(r["handoff"], dict(order=1, status="sent"))
        self.assertEqual(self.db.order(1)["total"], 1040)
        self.assertNotIn(CFG["phone"], str(r))
        self.assertNotIn("Я оплатил", str(r))
        msg = self.bot.send_message.await_args.kwargs
        self.assertEqual(msg["chat_id"], 1)
        self.assertIn(CFG["phone"], msg["text"])
        self.assertIn("1 040", msg["text"])
        button = msg["reply_markup"].inline_keyboard[0][0]
        self.assertEqual(button.callback_data, "pay:1")
        self.assertEqual(self.db.order(1)["status"], "pay")
        self.assertEqual(self.db.one("SELECT count(*) FROM queue")[0], 0)
        Studio(self.db, self.c).handle(1, None, button.callback_data)
        Studio(self.db, self.c).handle(1, None, media={**PIC, "type": "document"})
        self.assertEqual(self.db.order(1)["status"], "check")
        while await deliver_next(self.bot, self.db):
            pass
        self.assertEqual(self.bot.send_document.await_count, 2)
        self.assertEqual(self.bot.send_document.await_args.kwargs["chat_id"], 99)
        for a in ["profile", "agree", "admin", "a:list:check:0", "a:order:1", "a:files:1"]:
            r = await self.event(a, 99)
        url = "/api/media/" + r["blocks"][0]["media"]["ticket"]
        self.assertEqual((await self.http.get(url, headers=headers(1))).status, 403)
        self.assertTrue(
            (await (await self.http.get(url, headers=headers(99))).read()).startswith(b"%PDF-")
        )
        await self.event("move:1:check:paid:1", 99)
        self.assertEqual(self.db.order(1)["status"], "paid")
        self.assertEqual((await self.http.get(url, headers=headers(99))).status, 403)

    async def test_retry_same_order_after_failure(self):
        await self.quoted()
        self.bot.send_message.side_effect = TimeoutError()
        r = await self.event("!confirm")
        self.assertEqual(r["handoff"]["status"], "retry")
        self.assertNotIn(CFG["phone"], str(r))
        self.bot.send_message.side_effect = None
        self.bot.send_message.return_value = SimpleNamespace(message_id=500)
        r = await self.event("chatpay:1")
        self.assertEqual(r["handoff"]["status"], "sent")
        self.assertEqual(self.db.one("SELECT count(*) FROM orders")[0], 1)
        await self.event("orders:0")
        r = await self.event("order:1")
        self.assertNotIn(CFG["phone"], str(r))
        self.assertIn("chatpay:1", str(r))
        self.assertEqual(self.bot.send_message.await_count, 2)

    async def test_only_chat_accepts_receipt(self):
        await self.quoted()
        r = await self.event("!confirm")
        for a in ["pay:1", "input"]:
            res = await self.http.post(
                "/api/action",
                headers=headers(1),
                params={"key": r["key"], "action": a},
                data=document(),
            )
            self.assertIn(res.status, [400, 403])
        self.assertEqual(self.db.order(1)["status"], "pay")
        self.assertIsNone(self.db.order(1)["receipt"])

    async def test_stale_confirm_and_no_repeat(self):
        await self.quoted()
        r = self.last[1]
        a = r["blocks"][0]["buttons"][0][0][1]
        await self.event("!confirm")
        res = await self.http.post(
            "/api/action", headers=headers(1), params={"key": r["key"], "action": a}
        )
        self.assertEqual(res.status, 409)
        self.assertEqual(self.bot.send_message.await_count, 1)
        self.assertIsNone(self.db.order(2))

    async def test_foreign_and_cancelled(self):
        from studio import Studio

        await self.quoted()
        await self.event("!confirm")
        await self.event("profile", 2)
        r = await self.event("agree", 2)
        res = await self.http.post(
            "/api/action", headers=headers(2), params={"key": r["key"], "action": "chatpay:1"}
        )
        self.assertEqual(res.status, 403)
        self.assertNotIn(CFG["phone"], str(Studio(self.db, self.c).handle(2, None, "order:1")))
        with self.db.db:
            self.db.change(1, "pay", "cancel", 0)
        r = await self.event("chatpay:1")
        self.assertIsNone(r["handoff"])
        self.assertNotIn(CFG["phone"], str(r))
        self.assertEqual(self.bot.send_message.await_count, 1)

    async def test_browser_link(self):
        from storage import unpack
        from studio import Studio

        link = "web_notes_a4_std_1_black_delivery_5"

        def step(a="", t=""):
            return Studio(self.db, self.c).handle(42, None, a, t)

        r = step(link)
        self.assertIsNone(self.db.user(42))
        r = step(r[0]["buttons"][0][0][1])
        self.assertIn("темы", str(r))
        r = step(t="Моя тема")
        for _ in range(3):
            s = unpack(self.db.user(42)["session"])
            r = step("~" + s["rev"] + ":skip")
        self.assertIn("834", str(r))
        d = unpack(self.db.user(42)["session"])["draft"]
        self.assertEqual(d["ink"], "black")
        self.assertEqual(d["take"], "delivery")
        self.assertEqual(d["pages"], 5)

    async def test_start_link_only_owner(self):
        await self.quoted()
        await self.event("!confirm")
        self.db.register(77, "another")
        async with Bot(TOKEN) as bot:
            bot.send_message = AsyncMock(return_value=SimpleNamespace(message_id=15))
            bot.delete_message = AsyncMock()
            dp = dispatcher(self.db, self.c)
            for uid in [1, 77]:
                msg = Message.model_validate(
                    dict(
                        message_id=18,
                        date=1800000000,
                        text="/start pay_1",
                        chat=dict(id=uid, type="private"),
                        from_user=dict(id=uid, is_bot=False, first_name="Тест"),
                    )
                )
                await dp.feed_update(bot, Update(update_id=uid, message=msg))
                self.assertEqual(
                    CFG["phone"] in bot.send_message.await_args.kwargs["text"], uid == 1
                )
        self.assertIsNone(self.db.order(2))

    async def test_stale(self):
        r = await self.event("profile")
        await self.event("agree")
        res = await self.http.post(
            "/api/action", headers=headers(1), params={"key": r["key"], "action": "agree"}
        )
        self.assertEqual(res.status, 409)

    async def test_cleanup(self):
        for a in ["profile", "agree", "start", "!v:notes"]:
            await self.event(a)
        await self.event("input", data=document())
        self.assertEqual(self.db.one("SELECT count(*) FROM uploads")[0], 1)
        await self.event("!pop")
        self.assertEqual(self.db.one("SELECT count(*) FROM uploads")[0], 0)

    async def test_screens(self):
        self.db.register(15, "client")
        async with Bot(TOKEN) as bot:
            bot.send_message = AsyncMock(
                side_effect=[SimpleNamespace(message_id=i) for i in [51, 52, 53]]
            )
            bot.delete_message = AsyncMock()
            dp = dispatcher(self.db, self.c)
            for i, cmd in enumerate(["/start", "/orders", "/menu"]):
                msg = Message.model_validate(
                    {
                        "message_id": 10 + i,
                        "date": 1800000000,
                        "text": cmd,
                        "chat": {"id": 15, "type": "private"},
                        "from": {"id": 15, "first_name": "Тест", "is_bot": False},
                    }
                )
                if i == 2:
                    dp = dispatcher(self.db, self.c)
                await dp.feed_update(bot, Update(update_id=i, message=msg))
            self.assertEqual(
                [x.kwargs["message_id"] for x in bot.delete_message.await_args_list], [51, 52]
            )
            self.assertEqual(
                bot.send_message.await_args.kwargs["reply_markup"]
                .inline_keyboard[0][0]
                .web_app.url,
                self.c["url"],
            )
