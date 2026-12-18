"""Локальные проверки без токена и сетевых запросов."""

import asyncio
import io
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

from aiogram import Bot
from aiogram.types import CallbackQuery, Message, Update
from pypdf import PdfWriter

from main import deliver_next, dispatcher, keyboard
from pages import count, office
from pricing import calculate
from storage import Store, unpack
from studio import Studio

CFG = {
    "admin": 99,
    "operator": "Студия",
    "contact": "studio_example",
    "phone": "+70000000000",
    "bank": "Банк",
    "recipient": "Студия",
    "pickup": "По согласованию",
}
PDF = {
    "id": "source",
    "unique": "u",
    "n": 10,
    "type": "document",
    "ext": "pdf",
    "method": "PDF",
}
PIC = {"id": "image", "unique": "img", "ext": "jpg", "type": "photo"}


class Flow(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Store(self.temp.name)
        self.last = {}
        self.go("agree")
        self.go("agree", 99)

    def tearDown(self):
        self.db.db.close()
        self.temp.cleanup()

    def go(self, cmd="", uid=1, t="", m=None):
        if cmd.startswith("!"):
            token = unpack(self.db.user(uid)["session"])["rev"]
            cmd = "~" + token + ":" + cmd[1:]
            self.assertIn(
                cmd,
                [
                    v
                    for item in self.last[uid]
                    for row in item.get("buttons") or []
                    for _, v in row
                ],
                msg=str(self.last[uid]),
            )
        out = Studio(self.db, CFG).handle(uid, None, cmd, t, m)
        self.last[uid] = out
        self.assertTrue(out)
        for item in out:
            self.assertLessEqual(len(item["body"]), 1024 if item.get("media") else 4096)
            kb = keyboard(item.get("buttons"))
            for row in kb.inline_keyboard if kb else []:
                for b in row:
                    self.assertLessEqual(len((b.callback_data or "").encode()), 64)
        return out[-1]["body"]

    def sequence(self, seq, uid=1):
        for cmd in seq.split():
            self.go(cmd, uid)

    def draft(self, style="new"):
        self.sequence("start !v:essay")
        self.go(m=PDF)
        self.sequence(
            "!files !v:grid !v:blue !v:" + style + " !v:no !skip !v:self !skip !skip"
        )

    def paid(self):
        self.draft()
        self.sequence("!confirm pay:1")
        self.go(m=PIC)
        self.go("move:1:check:paid:1", 99)

    def test_registration(self):
        self.go("home", 2)
        self.go("deny", 2)
        self.assertIsNone(self.db.user(2))
        self.assertIsNone(self.db.user(1)["username"])
        self.assertIn("Прайс", self.go("home") + str(self.last[1]))
        self.go("price")
        self.assertEqual(self.last[1][0]["media"]["type"], "local")

    def test_price(self):
        d = {
            "files": [PDF],
            "paper": "a4",
            "pages": 5,
            "kind": "notes",
            "style": "std",
            "sleeve": True,
        }
        self.assertEqual(
            calculate(d, self.db.prices())["total"], 3 * (78 + 40) + 80 + 100
        )
        d.update(kind="lab", files=[])
        self.assertEqual(
            calculate(d, self.db.prices())["total"], 400 + 300 + 3 * 40 + 80 + 100
        )
        d.update(kind="draw", paper="grid", sleeve=False)
        self.assertEqual(calculate(d, self.db.prices(), 10)["total"], 702)

    def test_receipt(self):
        self.draft()
        self.assertIn("1 040 ₽", self.last[1][-1]["body"])
        confirm = self.last[1][-1]["buttons"][0][0][1]
        self.go(confirm)
        self.go(confirm)
        self.assertIsNone(self.db.order(2))
        self.sequence("pay:1 pay:1")
        self.go(t="Оплатил")
        self.assertEqual(self.db.order(1)["status"], "pay")
        self.go(m=PIC)
        self.go(m=PIC)
        self.go("pay:1")
        self.assertEqual(self.db.one("SELECT count(*) FROM queue")[0], 3)
        payload = [
            unpack(r[0]) for r in self.db.all("SELECT payload FROM queue ORDER BY id")
        ]
        self.assertEqual(payload[1]["media"]["id"], "source")
        self.assertEqual(payload[2]["media"]["id"], "image")
        approve = payload[2]["buttons"][0][0][1]
        self.go(approve)
        self.assertEqual(self.db.order(1)["status"], "check")
        self.go("move:1:check:pay:1", 99)
        self.go("", 99, t="Не видна сумма")
        self.go("pay:1")
        self.go(m=PIC)
        self.go(approve, 99)
        self.assertEqual(self.db.order(1)["status"], "check")
        self.go("move:1:check:paid:2", 99)
        self.go("move:1:check:paid:2", 99)
        self.assertEqual(self.db.order(1)["status"], "paid")
        self.assertEqual(
            self.db.one(
                "SELECT count(*) FROM queue WHERE payload LIKE '%Перевод одобрен%'"
            )[0],
            1,
        )
        self.assertIn("1 040", self.go("a:stats", 99))

    def test_status_and_feedback(self):
        self.paid()
        self.sequence("move:1:paid:work:1 move:1:work:ready:1 move:1:ready:done:1", 99)
        self.sequence("order:1 review:1 !stars:5")
        self.go(t="Всё отлично")
        self.assertEqual(self.db.order(1)["stars"], 5)
        self.assertIn("Всё отлично", self.go("a:reviews:0", 99))
        self.go("review:1")
        self.assertNotEqual(unpack(self.db.user(1)["session"])["view"], "stars")

    def test_hand(self):
        self.sequence("a:user:1 !a:hand:1:1", 99)
        self.draft("saved")
        self.go("!confirm")
        self.assertEqual(self.db.order(1)["total"], 540)

    def test_no_second_hand_fee(self):
        self.paid()
        self.draft()
        self.assertIn("не платить дважды", self.go("!confirm"))
        self.assertIsNone(self.db.order(2))
        self.sequence("a:user:1 !a:hand:1:1", 99)
        self.sequence("!resume !confirm")
        self.assertEqual(self.db.order(2)["total"], 540)

    def test_edited_cheque(self):
        from types import SimpleNamespace

        from main import extract

        bot = AsyncMock()
        bot.download.return_value = io.BytesIO(b"fake")
        f = SimpleNamespace(
            file_name="transfer.pdf", file_size=4, file_id="a", file_unique_id="b"
        )
        m = asyncio.run(
            extract(
                bot, SimpleNamespace(photo=None, video=None, document=f), False, True
            )
        )
        self.assertIn("error", m)

    def test_erase_no_orders(self):
        self.sequence("profile !delete !erase")
        self.assertIsNone(self.db.user(1))

    def test_old_buttons(self):
        self.sequence("start !v:essay")
        old = self.last[1][-1]["buttons"][0][0][1]
        self.go(m=PDF)
        self.assertIn("устарела", self.go(old))
        self.assertEqual(len(unpack(self.db.user(1)["session"])["draft"]["files"]), 1)

    def test_topic_and_discount(self):
        self.go("a:input:promo", 99)
        self.go(uid=99, t="STUDENT 10")
        self.sequence("start !v:notes !without")
        self.go(t="Тема")
        self.go(t="5")
        self.sequence("!v:a4 !v:black !v:std !v:yes")
        self.assertIn("будущую", self.go(t="01.01.2000"))
        self.go(t="03.04.2099")
        self.go("!v:delivery")
        self.go(t="Две главы")
        self.go(t="student")
        self.go("!confirm")
        self.assertEqual(self.db.order(1)["total"], 751)

    def test_edit_and_cancel(self):
        self.draft()
        self.sequence(
            "!edit !field:ink !v:black !confirm editpay:1 !editok:1 !field:paper !v:a4 !confirm"
        )
        self.assertEqual(self.db.order(1)["status"], "cancel")
        self.assertEqual(self.db.order(2)["total"], 5 * 118 + 80 + 500)
        self.assertEqual(unpack(self.db.order(2)["details"])["ink"], "black")
        self.sequence("cancel:2 !cancelok:2")
        self.assertEqual(self.db.order(2)["status"], "cancel")

    def test_edit_source(self):
        self.draft()
        self.sequence("!edit !field:source !pop !without")
        self.go(t="Структура")
        self.go(t="3")
        self.go("!confirm")
        self.assertEqual(self.db.order(1)["total"], 1088)

    def test_draft_restart(self):
        self.sequence("start !v:notes")
        self.go(m=PDF)
        self.assertIn("уже добавлен", self.go(m=PDF))
        self.db.db.close()
        self.db = Store(self.temp.name)
        self.sequence("home start !resume")
        self.go(m=dict(PIC, n=1, method="фото"))
        self.sequence(
            "!files !v:line !v:black !v:std !v:no !skip !v:self !skip !skip !confirm"
        )
        self.assertEqual(self.db.order(1)["total"], 576)

    def test_price_change(self):
        self.draft()
        self.go("a:input:pen", 99)
        self.go(uid=99, t="90")
        self.assertIn("1 050", self.go("!confirm"))
        self.assertIsNone(self.db.order(1))
        self.go("!confirm")
        self.assertEqual(self.db.order(1)["total"], 1050)
        self.go("a:input:bank", 99)
        self.go(uid=99, t="Новый банк")
        self.assertIn("Новый банк", self.go("order:1"))

    def test_access(self):
        self.paid()
        self.go("agree", 2)
        self.assertIn("не найден", self.go("order:1", 2))
        self.go("a:input:pen", 2)
        self.go(uid=2, t="50")
        self.assertEqual(self.db.prices()["pen"], 80)
        self.go("move:1:paid:work:1", 2)
        self.assertEqual(self.db.order(1)["status"], "paid")

    def test_delete(self):
        self.paid()
        self.go("a:backup", 99)
        self.sequence("profile !delete !erase")
        self.assertEqual(self.db.user(1)["erase"], 1)
        self.sequence("acancel:1:paid:1 !a:cancel:1:paid:1", 99)
        self.assertIsNone(self.db.user(1))
        self.assertIsNone(self.db.order(1)["receipt"])
        self.assertEqual(self.db.one("SELECT count(*) FROM queue WHERE owner=1")[0], 0)
        backup = sqlite3.connect(next(Path(self.temp.name).glob("backups/*.sqlite")))
        self.assertEqual(
            backup.execute("SELECT count(*) FROM users WHERE uid=1").fetchone()[0], 0
        )
        backup.close()

    def test_subscribe(self):
        self.sequence("profile !news")
        self.go("a:input:news", 99)
        self.go(uid=99, t="Скидка")
        self.go("!a:send", 99)
        self.assertEqual(self.db.one("SELECT count(*) FROM queue")[0], 1)
        self.sequence("profile !news")
        bot = AsyncMock()
        asyncio.run(deliver_next(bot, self.db))
        bot.send_message.assert_not_called()

    def test_gallery(self):
        for kind in ("photo", "video"):
            self.go("a:input:gallery", 99)
            self.go(uid=99, m=dict(PIC, type=kind))
        self.go("gallery:0")
        self.assertEqual(self.last[1][0]["media"]["type"], "video")
        self.sequence("a:delmedia:2 !a:del:2", 99)
        self.go("gallery:0")
        self.assertEqual(self.last[1][0]["media"]["type"], "photo")

    def test_queue(self):
        self.paid()
        bot = AsyncMock()

        async def run():
            while await deliver_next(bot, self.db):
                pass

        asyncio.run(run())
        bot.send_document.assert_awaited_once()
        bot.send_photo.assert_awaited_once()
        self.assertEqual(bot.send_photo.await_args.kwargs["chat_id"], 99)
        self.assertIn(
            "Подтвердить",
            bot.send_photo.await_args.kwargs["reply_markup"].inline_keyboard[0][0].text,
        )

    def test_pdf(self):
        w = PdfWriter()
        for _ in range(10):
            w.add_blank_page(150, 150)
        buf = io.BytesIO()
        w.write(buf)
        self.assertEqual(count(buf.getvalue(), "pdf"), (10, "PDF"))

    @unittest.skipUnless(office(), "Нужен LibreOffice")
    def test_docx(self):
        import zipfile

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr(
                "[Content_Types].xml",
                '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>',
            )
            z.writestr(
                "_rels/.rels",
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>',
            )
            z.writestr(
                "word/document.xml",
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>Один</w:t><w:br w:type="page"/><w:t>Два</w:t></w:r></w:p></w:body></w:document>',
            )
        self.assertEqual(count(buf.getvalue(), "docx"), (2, "LibreOffice"))

    def test_adapter(self):
        async def run():
            bot = Bot("1234567:LOCAL_TEST_ONLY")
            bot.send_message = AsyncMock()
            bot.answer_callback_query = AsyncMock()
            dp = dispatcher(self.db, CFG)
            user = {"id": 123, "is_bot": False, "first_name": "Тест"}
            msg = Message.model_validate(
                {
                    "message_id": 1,
                    "date": 1800000000,
                    "text": "/start",
                    "chat": {"id": 123, "type": "private"},
                    "from": user,
                }
            )
            await dp.feed_update(bot, Update(update_id=1, message=msg))
            self.assertIn("Согласие", bot.send_message.await_args.kwargs["text"])
            cb = CallbackQuery.model_validate(
                {
                    "id": "1",
                    "from": user,
                    "chat_instance": "test",
                    "message": msg,
                    "data": "agree",
                }
            )
            await dp.feed_update(bot, Update(update_id=2, callback_query=cb))
            self.assertTrue(self.db.user(123))
            bot.answer_callback_query.assert_called_once()
            await bot.session.close()

        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
