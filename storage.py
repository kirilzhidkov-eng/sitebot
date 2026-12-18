"""Одна локальная SQLite на один процесс бота. Все смены статуса атомарны."""

import json
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from pricing import PRICES

TZ = timezone(timedelta(hours=5))


def now():
    return datetime.now(TZ)


def stamp():
    return now().strftime("%Y-%m-%d %H:%M")


def pack(obj):
    return json.dumps(obj, ensure_ascii=False)


def unpack(obj):
    return json.loads(obj)


STATUS = {
    "pay": "🟡 Ожидается оплата",
    "check": "🟠 Оплата проверяется",
    "paid": "🟢 Оплата подтверждена",
    "work": "✍️ Работа выполняется",
    "ready": "📦 Готов к получению",
    "done": "✅ Заказ выдан",
    "cancel": "❌ Заказ отменён",
}
NEXT = {
    "pay": ("check", "cancel"),
    "check": ("paid", "pay", "cancel"),
    "paid": ("work", "cancel"),
    "work": ("ready", "cancel"),
    "ready": ("done", "cancel"),
}


class Store:
    def __init__(self, dir):
        self.dir = Path(dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.dir / "studio.sqlite", timeout=10)
        self.db.row_factory = sqlite3.Row
        self.run = self.db.execute
        self.db.executescript("""
        PRAGMA journal_mode=WAL;
        PRAGMA foreign_keys=ON;
        PRAGMA secure_delete=ON;
        CREATE TABLE IF NOT EXISTS users(
          uid INTEGER PRIMARY KEY, username TEXT, joined TEXT, consent TEXT, version TEXT,
          hand INTEGER DEFAULT 0, news INTEGER DEFAULT 0, erase INTEGER DEFAULT 0,
          session TEXT DEFAULT '{}');
        CREATE TABLE IF NOT EXISTS orders(
          id INTEGER PRIMARY KEY AUTOINCREMENT, uid INTEGER, created TEXT, updated TEXT,
          paid_at TEXT,status TEXT, details TEXT, bill TEXT, total INTEGER, receipt TEXT, attempt INTEGER DEFAULT 0,
          hand_added INTEGER DEFAULT 0,stars INTEGER, review TEXT, FOREIGN KEY(uid) REFERENCES users(uid) ON DELETE SET NULL);
        CREATE INDEX IF NOT EXISTS owner ON orders(uid,id);
        CREATE INDEX IF NOT EXISTS stage ON orders(status,id);
        CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY,v TEXT);
        CREATE TABLE IF NOT EXISTS promo(code TEXT PRIMARY KEY, pct INTEGER);
        CREATE TABLE IF NOT EXISTS gallery(id INTEGER PRIMARY KEY AUTOINCREMENT,media TEXT);
        CREATE TABLE IF NOT EXISTS queue(id INTEGER PRIMARY KEY AUTOINCREMENT,uid INTEGER,
        payload TEXT,owner INTEGER,tries INTEGER DEFAULT 0,due INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS screens(uid INTEGER PRIMARY KEY,ids TEXT,
            FOREIGN KEY(uid) REFERENCES users(uid) ON DELETE CASCADE);
        CREATE TABLE IF NOT EXISTS uploads(key TEXT PRIMARY KEY,owner INTEGER,bytes BLOB,
            FOREIGN KEY(owner) REFERENCES users(uid) ON DELETE CASCADE);
        CREATE TABLE IF NOT EXISTS account(uid INTEGER PRIMARY KEY REFERENCES users ON DELETE CASCADE, phone TEXT UNIQUE, draft TEXT DEFAULT '{}');
        CREATE TABLE IF NOT EXISTS login(token TEXT PRIMARY KEY, uid INTEGER REFERENCES account ON DELETE CASCADE, expires INTEGER);
        CREATE TABLE IF NOT EXISTS sitefiles(key TEXT PRIMARY KEY REFERENCES uploads ON DELETE CASCADE, meta TEXT, created INTEGER);
        CREATE TABLE IF NOT EXISTS rejections(oid INTEGER PRIMARY KEY REFERENCES orders, reason TEXT);
        CREATE TABLE IF NOT EXISTS submissions(uid INTEGER REFERENCES users ON DELETE CASCADE, nonce TEXT, oid INTEGER, PRIMARY KEY(uid,nonce));
        CREATE INDEX IF NOT EXISTS upcoming ON queue(due,id);
        """)
        with self.db:
            # Older databases have unclassified examples. Publish only verified ones.
            for table, field, kind in (
                ("gallery", "studio", "INTEGER DEFAULT 0"),
                ("account", "sample", "TEXT"),
            ):
                if field not in {r[1] for r in self.all(f"PRAGMA table_info({table})")}:
                    self.run(f"ALTER TABLE {table} ADD COLUMN {field} {kind}")
            for k, (_, v) in PRICES.items():
                self.run("INSERT OR IGNORE INTO settings VALUES(?,?)", (k, str(v)))

    def one(self, sql, *params):
        return self.run(sql, params).fetchone()

    def all(self, sql, *params):
        return self.run(sql, params).fetchall()

    def user(self, u):
        return self.one("SELECT * FROM users WHERE uid=?", u)

    def register(self, u, name):
        with self.db:
            self.run(
                "INSERT OR IGNORE INTO users(uid,username,joined,consent,version) VALUES(?,?,?,?,?)",
                (u, name, stamp(), stamp(), "1"),
            )

    def session(self, u, s):
        self.run("UPDATE users SET session=? WHERE uid=?", (pack(s), u))

    def order(self, i):
        return self.one("SELECT * FROM orders WHERE id=?", i)

    def prices(self):
        return {
            r["k"]: int(r["v"])
            for r in self.all("SELECT * FROM settings")
            if r["k"] in PRICES
        }

    def setting(self, k, default=""):
        r = self.one("SELECT v FROM settings WHERE k=?", k)
        return r[0] if r else default

    def pct(self, c):
        r = self.one("SELECT pct FROM promo WHERE code=?", c)
        return r[0] if r else 0

    def create(self, u, d, b):
        return self.run(
            "INSERT INTO orders(uid,created,updated,status,details,bill,total) VALUES(?,?,?,'pay',?,?,?)",
            (u, stamp(), stamp(), pack(d), pack(b), b["total"]),
        ).lastrowid

    def change(self, i, old, new, attempt, receipt=None):
        if new not in NEXT.get(old, ()):
            return False
        return bool(
            self.run(
                """UPDATE orders SET status=?,updated=?,attempt=attempt+?,
        receipt=CASE WHEN ?='check' THEN ? WHEN ?='pay' THEN NULL ELSE receipt END
        WHERE id=? AND status=? AND attempt=?""",
                (
                    new,
                    stamp(),
                    int(new == "check"),
                    new,
                    pack(receipt),
                    new,
                    i,
                    old,
                    attempt,
                ),
            ).rowcount
        )

    def queue(self, u, body="", buttons=None, media=None, owner=None, **extra):
        if isinstance(u, tuple):
            for target in u:
                self.queue(target, body, buttons, media, owner, **extra)
            return
        payload = dict(body=body, buttons=buttons, media=media, **extra)
        self.run(
            "INSERT INTO queue(uid,payload,owner) VALUES(?,?,?)",
            (u, pack(payload), owner or u),
        )

    def erase(self, u, connection=None):
        execute = (connection or self.db).execute
        # Оставляем только суммы и даты без привязки к клиенту.
        for name in ("login", "submissions", "account", "sitefiles", "rejections"):
            if not execute(
                "SELECT 1 FROM sqlite_master WHERE name=?", (name,)
            ).fetchone():
                continue
            if name == "sitefiles":
                execute(
                    "DELETE FROM sitefiles WHERE key IN (SELECT key FROM uploads WHERE owner=?)",
                    (u,),
                )
            elif name == "rejections":
                execute(
                    "DELETE FROM rejections WHERE oid IN (SELECT id FROM orders WHERE uid=?)",
                    (u,),
                )
            else:
                execute(f"DELETE FROM {name} WHERE uid=?", (u,))
        execute("DELETE FROM queue WHERE owner=? OR uid=?", (u, u))
        execute(
            "UPDATE orders SET uid=NULL,details=NULL,bill=NULL,receipt=NULL,stars=NULL,review=NULL WHERE uid=?",
            (u,),
        )
        # Старые резервные копии до появления Mini App могут не иметь этих таблиц.
        for table in ("screens", "uploads"):
            if execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
            ).fetchone():
                key = "uid" if table == "screens" else "owner"
                execute(f"DELETE FROM {table} WHERE {key}=?", (u,))
        execute("DELETE FROM users WHERE uid=?", (u,))

    def active(self, u):
        return self.one(
            "SELECT count(*) FROM orders WHERE uid=? AND status NOT IN ('done','cancel')",
            u,
        )[0]

    def clean_uploads(self, u):
        # Удаляем вложения, на которые больше не ссылается ни черновик, ни заказ.
        with self.db:
            self.run(
                """DELETE FROM uploads WHERE (owner=? OR owner IS NULL)
                AND NOT EXISTS(SELECT 1 FROM users WHERE uid=? AND instr(session,uploads.key))
                AND NOT EXISTS(SELECT 1 FROM orders WHERE uid=? AND
                  (instr(details,uploads.key) OR instr(receipt,uploads.key)))
                AND NOT EXISTS(SELECT 1 FROM sitefiles WHERE sitefiles.key=uploads.key AND (created>unixepoch()-86400 OR EXISTS(SELECT 1 FROM account WHERE uid=uploads.owner AND (instr(draft,uploads.key) OR sample=uploads.key))))
                AND NOT EXISTS(SELECT 1 FROM settings WHERE instr(v,uploads.key))
                AND NOT EXISTS(SELECT 1 FROM gallery WHERE instr(media,uploads.key))
                AND NOT EXISTS(SELECT 1 FROM queue WHERE instr(payload,uploads.key))""",
                (u, u, u),
            )

    def backup(self, purge=None, force=False):
        folder = self.dir / "backups"
        folder.mkdir(exist_ok=True)
        today = folder / (now().date().isoformat() + ".sqlite")
        if purge:
            for f in folder.glob("*.sqlite"):
                old = sqlite3.connect(f)
                try:
                    old.execute("PRAGMA secure_delete=ON")
                    with old:
                        self.erase(purge, old)
                    old.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                finally:
                    old.close()
            self.run("PRAGMA wal_checkpoint(TRUNCATE)")
        if force or not today.exists():
            tmp = folder / "writing.tmp"
            tmp.unlink(missing_ok=True)
            out = sqlite3.connect(tmp)
            try:
                self.db.backup(out)
            finally:
                out.close()
            tmp.replace(today)
        for f in sorted(folder.glob("*.sqlite"))[:-7]:
            f.unlink()
        with self.db:
            self.run(
                "DELETE FROM queue WHERE tries>=8 AND due<?",
                (int(time.time()) - 7 * 86400,),
            )
