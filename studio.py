"""Диалоги. Вход — нормализованное событие, выход — список ответов Telegram."""

import re
import secrets
from datetime import datetime

from pricing import INK, KINDS, PAPER, PRICES, STYLE, TAKE, bill, calculate
from storage import STATUS, Store, now, pack, stamp, unpack

BRAND = "The Calligrapher’s Studio"
HOME = ("🏠 Главное меню", "home")
ADMIN = ("⚙️ Админ-панель", "admin")
BACK = ("← Назад", "!back")
SKIP = ("Пропустить", "!skip")
FIELDS = {
    "kind": "Вид работы",
    "source": "Материалы",
    "paper": "Бумага",
    "ink": "Ручка",
    "style": "Почерк",
    "sleeve": "Файл для бумаг",
    "date": "Срок",
    "take": "Получение",
    "wish": "Пожелания",
    "promo": "Промокод",
}
OPTIONS = {
    "kind": KINDS,
    "paper": PAPER,
    "ink": INK,
    "style": STYLE,
    "take": TAKE,
    "sleeve": {"yes": "Да", "no": "Нет"},
}
PAY_KEYS = {"phone": "Номер телефона СБП", "bank": "Банк", "recipient": "Получатель"}
MOVE = {
    "check": ("paid", "✅ Подтвердить оплату"),
    "paid": ("work", "✍️ Взять в работу"),
    "work": ("ready", "📦 Заказ готов"),
    "ready": ("done", "✅ Выдан"),
}


def line(*items):
    return [[x] for x in items]


def money(v):
    return f"{v:,} ₽".replace(",", " ")


def ident(user):
    return (
        ("@" + user["username"] + " · ") if user["username"] else ""
    ) + f"ID {user['uid']}"


def summary(d, b):
    src = f"Материалы · {len(d['files'])} шт." if d["files"] else "Тема · " + d["topic"]
    return "\n".join(
        [
            KINDS[d["kind"]],
            src,
            PAPER[d["paper"]] + " · " + INK[d["ink"]].lower() + " ручка",
            "Почерк · " + STYLE[d["style"]],
            "Файл для бумаг · " + ("да" if d["sleeve"] else "нет"),
            "Желаемая дата · " + d["date"],
            "Получение · " + TAKE[d["take"]],
            "Пожелания · " + d["wish"],
            "",
            bill(d, b),
        ]
    )


def order_text(o):
    return (
        f"Заказ CS-{o['id']:06}  ·  {o['created']}\n{STATUS[o['status']]}\n\n"
        + summary(unpack(o["details"]), unpack(o["bill"]))
    )


def controls(o):
    i = o["id"]
    s = o["status"]
    a = o["attempt"]
    rows = []
    if s in MOVE:
        dest, label = MOVE[s]
        rows += [[(label, f"move:{i}:{s}:{dest}:{a}")]]
    if s == "check":
        rows += [[("↩️ Отклонить чек", f"move:{i}:check:pay:{a}")]]
    if s not in ("done", "cancel"):
        rows += [[("Отменить заказ", f"acancel:{i}:{s}:{a}")]]
    return rows


def data_files(o):
    for j, f in enumerate(unpack(o["details"])["files"], 1):
        yield {"media": f, "body": f"№{o['id']} · Материал {j} · {f['n']} стр."}
    if sample := unpack(o["details"]).get("sample"):
        yield {"media": sample, "body": f"№{o['id']} · Образец почерка"}
    if o["receipt"]:
        yield {
            "media": unpack(o["receipt"]),
            "body": f"Чек №{o['id']} · {money(o['total'])} · попытка {o['attempt']}",
            "buttons": controls(o) if o["status"] == "check" else None,
        }


class Studio:
    def __init__(self, store: Store, config):
        self.db = store
        self.c = config
        self.admin = config.get("admins", (config["admin"],))
        self.contact = (
            "💬 Написать администратору",
            "https://t.me/" + config["contact"],
        )

    def handle(self, uid, username, action="", text="", media=None):
        self.u = uid
        self.name = username
        self.isadmin = uid in self.admin
        self.out = []
        self.purge = False
        self.handoff = None
        self.web = self.c.get("_web", False)
        self.user = self.db.user(uid)
        self.s = unpack(self.user["session"]) if self.user else {}
        self.d = self.s.setdefault("draft", {})
        self.rev = secrets.token_hex(4)
        self.view = self.s.get("view", "")
        with self.db.db:
            if not self.user:
                self.consent(action)
            else:
                if username != self.user["username"]:
                    self.db.run(
                        "UPDATE users SET username=? WHERE uid=?", (username, uid)
                    )
                    self.user = self.db.user(uid)
                if action.startswith("~"):
                    token, _, action = action[1:].partition(":")
                    if token != self.s.get("rev"):
                        return [
                            {
                                "body": "Эта кнопка устарела. Вернитесь к последнему сообщению или откройте меню.",
                                "buttons": [[HOME]],
                            }
                        ]
                    action = "!" + action
                elif action.startswith("!"):
                    return []
                self.route(action, text, media)
            if self.db.user(uid):
                self.s["rev"] = self.rev
                self.db.session(uid, self.s)
        if self.isadmin and getattr(self, "force_backup", False):
            self.db.backup(force=True)
        if self.purge:
            self.db.backup(purge=self.purge)
        self.db.clean_uploads(uid)
        return self.out

    def say(self, body, rows=None, media=None):
        buttons = []
        for row in rows or []:
            buttons.append(
                [
                    (
                        label,
                        ("~" + self.rev + ":" + key[1:])
                        if key.startswith("!")
                        else key,
                    )
                    for label, key in row
                ]
            )
        self.out.append({"body": body, "buttons": buttons, "media": media})

    def screen(self, view, body, rows=None, nav=True):
        self.s["view"] = view
        self.say(body, (rows or []) + ([[HOME]] if nav else []))

    def consent(self, a):
        selection = a.removeprefix("agree:")
        valid = bool(preset(selection))
        if a == "agree" or (a.startswith("agree:") and valid):
            self.db.register(self.u, self.name)
            self.user = self.db.user(self.u)
            if valid:
                return self.from_browser(selection)
            self.home("✅ Согласие сохранено. Добро пожаловать!")
        elif a == "deny":
            self.say(
                "Регистрация отменена. Данные в базу не записаны. Для возврата нажмите /start."
            )
        else:
            self.say(
                f"{BRAND}\n\nСогласие на обработку данных\n\nОператор — {self.c['operator']}. Для оформления заказов и связи сохраняем Telegram ID, username (если есть), дату регистрации и согласие. При заказе сохраняем черновик, параметры и историю заказов, идентификаторы чеков и других вложений из Telegram, файлы, загруженные через сайт, статус почерка и отзывы. Материалы и чек получает администратор для выполнения заказа и проверки оплаты. Образец почерка передаётся лично администратору.\n\nДанные хранятся до удаления профиля. При активном заказе удаление произойдёт после его закрытия. Отозвать согласие можно в личном кабинете. Копии сообщений в Telegram и образец у администратора удаляются отдельно по обращению. Рассылка подключается отдельно.\n\nСогласны на обработку этих данных?",
                line(
                    ("✅ Согласен", "agree:" + selection if valid else "agree"),
                    ("❌ Отказаться", "deny"),
                    self.contact,
                ),
            )

    def home(self, intro=""):
        rows = line(
            ("📝 Оформить заказ", "start"),
            ("💰 Прайс-лист", "price"),
            ("📸 Примеры работ", "gallery:0"),
            ("📦 Мои заказы", "orders:0"),
            ("👤 Личный кабинет", "profile"),
            self.contact,
        )
        if self.c.get("url"):
            rows.insert(0, [("✒️ Открыть студию", "webapp:" + self.c["url"])])
        if self.isadmin:
            rows += [[ADMIN]]
        self.s.pop("input", None)
        self.screen(
            "home",
            (intro + "\n\n" if intro else "") + BRAND + "\n\nВыберите действие.",
            rows,
            False,
        )

    def from_browser(self, a):
        values = preset(a)
        if not values:
            return self.home()
        if self.user["erase"]:
            return self.profile()
        if self.d and not a.startswith("replace:"):
            return self.screen(
                "choice",
                "У вас уже есть черновик. Заменить его расчётом с сайта?",
                line(
                    ("Использовать расчёт с сайта", "!replace:" + a),
                    ("Продолжить прежний заказ", "!resume"),
                ),
            )
        self.s.clear()
        self.d = self.s["draft"] = {"files": [], "promo": "", "kind": values["kind"]}
        self.s["preset"] = values
        if values["pages"]:
            self.d.update(without=True, pages=values["pages"])
            return self.ask("topic")
        return self.ask("source")

    def route(self, a, t, m):
        if a.startswith(("web_", "!replace:web_")):
            return self.from_browser(a.removeprefix("!"))
        if self.web and a.startswith("chatpay:"):
            o = self.db.order(int(a.split(":")[1]))
            if not o or o["uid"] != self.u:
                return self.home("Заказ не найден.")
            return self.detail(o, send_chat=True)

        if a in ("home", "agree", "deny"):
            return self.home()
        if a == "profile":
            return self.profile()
        if a == "!news":
            self.db.run("UPDATE users SET news=1-news WHERE uid=?", (self.u,))
            self.user = self.db.user(self.u)
            return self.profile()
        if a == "!delete":
            return self.screen(
                "delete",
                "Удалить профиль, черновик и историю? При активных заказах заявка на удаление исполнится после их закрытия. Отдельно попросите администратора удалить образец почерка и личные сообщения.",
                line(("Да, удалить", "!erase"), ("← Назад", "profile"), self.contact),
            )
        if a == "!erase":
            if self.db.active(self.u):
                self.db.run("UPDATE users SET erase=1,news=0 WHERE uid=?", (self.u,))
                self.s.clear()
                self.db.queue(
                    self.admin,
                    "Запрос на удаление после закрытия заказов · " + ident(self.user),
                    owner=self.u,
                )
                return self.home("Заявка на удаление принята. Рассылка отключена.")
            self.remove(self.u)
            return self.say(
                "Профиль удалён. Повторная регистрация через /start.", [[self.contact]]
            )
        if a == "!remain":
            self.db.run("UPDATE users SET erase=0 WHERE uid=?", (self.u,))
            return self.home("Заявка на удаление отозвана.")
        if a == "price":
            p = self.db.prices()
            photo = self.db.setting("photo")
            self.say(
                "Прайс студии · актуальный расчёт ниже",
                media=unpack(photo) if photo else {"type": "local", "id": "price.jpg"},
            )
            return self.screen(
                "price",
                "Действующие цены\n\n"
                + "\n".join(
                    f"{title} · {'от ' if k in ('course', 'draw') else ''}{p[k]} ₽"
                    for k, (title, _) in PRICES.items()
                )
                + "\n\nМинимум для реферата применяется к сумме до скидки. Для черчения и курсовой указана базовая стоимость. Бумага и ручка оплачиваются отдельно. Строгое правило · работаем только в своих тетрадях и своими ручками.",
                [[("Оформить заказ", "start")]],
            )
        if a.startswith("gallery:"):
            return self.gallery(int(a.split(":")[1]), False)
        if a == "start":
            if self.user["erase"]:
                return self.profile()
            if self.d:
                return self.screen(
                    "resume",
                    "Сохранён черновик. Продолжить оформление?",
                    line(("Продолжить", "!resume"), ("Начать заново", "!fresh")),
                )
            return self.fresh()
        if a == "!fresh":
            return self.fresh()
        if a == "!resume":
            return self.ask(self.s.get("step", "kind"))
        if (
            a.startswith(
                (
                    "orders:",
                    "order:",
                    "pay:",
                    "cancel:",
                    "editpay:",
                    "!cancelok:",
                    "!editok:",
                    "review:",
                    "!stars:",
                )
            )
            or (not a and self.view in ("receipt", "reviewtext"))
            or a == "!noComment"
        ):
            return self.customer(a, t, m)
        if self.isadmin and (
            a.startswith(("admin", "a:", "move:", "acancel:", "!a:"))
            or (not a and self.view == "ainput")
        ):
            return self.management(a, t, m)
        if self.view == "wizard":
            return self.wizard(a, t, m)
        return self.home()

    def profile(self):
        r = self.user
        stats = self.db.one(
            "SELECT count(*),coalesce(sum(CASE WHEN status='done' THEN total ELSE 0 END),0) FROM orders WHERE uid=?",
            self.u,
        )
        rows = line(("📦 Мои заказы", "orders:0"), self.contact)
        if r["erase"]:
            rows += [[("Отозвать заявку на удаление", "!remain")]]
        else:
            rows += line(
                (
                    "Отключить рассылку"
                    if r["news"]
                    else "Подписаться на новости студии",
                    "!news",
                ),
                ("Удалить мои данные", "!delete"),
            )
        self.screen(
            "profile",
            f"Личный кабинет\n\n{ident(r)}\nРегистрация · {r['joined']}\nСогласие · {r['consent']}\nВсего заказов · {stats[0]}\nПолучено на {money(stats[1])}\nПочерк в базе · {'да' if r['hand'] else 'нет'}\n"
            + ("Запланировано удаление после закрытия заказов." if r["erase"] else ""),
            rows,
        )

    def remove(self, u):
        self.db.erase(u)
        self.purge = u

    def fresh(self):
        if self.user["erase"]:
            return self.profile()
        self.s.clear()
        self.d = self.s["draft"] = {"files": [], "promo": ""}
        self.ask("kind")

    def steps(self):
        fields = list(FIELDS)
        if self.d.get("without"):
            fields[2:2] = ["topic", "pages"]
        return fields + ["summary"]

    def ask(self, k, error=""):
        d = self.d
        p = self.db.prices()
        self.s["step"] = k
        rows = []
        prompts = {
            "kind": "Какую работу нужно выполнить?",
            "source": f"Пришлите готовый текст в PDF или DOCX либо фото страниц. Можно отправить несколько файлов. Одно фото = одна страница. До 15 МБ на документ.\n\nЕсли готового текста нет, укажите тему на следующем шаге. Доплата {p['topic']} ₽.",
            "topic": "Напишите название темы (до 250 знаков).",
            "pages": "Сколько нужно страниц исходного текста? Укажите число от 1 до 1000. Каждая страница соответствует двум тетрадным страницам или одной стороне А4.",
            "paper": "На чём писать? Используем свои тетради, бумагу и ручки.",
            "ink": "Выберите цвет гелевой ручки.",
            "style": "Выберите почерк. Если добавляете свой впервые, напишите весь алфавит парами Аа Бб Вв … Яя, включая Ёё. Отправьте чёткое фото листа без подписи в личные сообщения администратору. Он подтвердит внесение в базу. Повторное использование бесплатно.",
            "sleeve": f"Добавить прозрачный файл для бумаг за {p['sleeve']} ₽?",
            "date": "Укажите желаемую дату готовности в формате ДД.ММ.ГГГГ. Срок согласуется с администратором.",
            "take": "Как получите работу? Доставку и её стоимость обсудите лично с администратором.",
            "wish": "Есть пожелания к оформлению? Напишите до 500 знаков.",
            "promo": "Если есть промокод, отправьте его одним сообщением.",
            "summary": "Проверьте заказ перед оплатой.",
            "edit": "Что хотите изменить?",
        }
        msg = prompts[k]
        if k in OPTIONS:
            for v, label in OPTIONS[k].items():
                if k == "style":
                    if (v == "saved" and not self.user["hand"]) or (
                        v == "new" and self.user["hand"]
                    ):
                        continue
                    label += f" · {p['new']} ₽" if v == "new" else " · бесплатно"
                rows += [[(label, "!v:" + v)]]
            if k in ("take", "style"):
                rows += [[self.contact]]
        if k == "source" and self.s.get("preset"):
            opts = self.s["preset"]
            msg = (
                f"С сайта · {KINDS[d['kind']]}, {PAPER[opts['paper']].lower()}. Сумму пересчитаем по фактическому объёму.\n\n"
                + msg
            )
        if k == "source":
            if d["files"]:
                msg += (
                    "\n\nЗагружено · "
                    + str(len(d["files"]))
                    + " шт. · "
                    + str(sum(f["n"] for f in d["files"]))
                    + " стр."
                )
                msg += "\n" + "\n".join(
                    f"{j}. {f['n']} стр. · {f['method']}"
                    for j, f in enumerate(d["files"], 1)
                )
                rows += line(
                    ("Готово, продолжить", "!files"), ("Убрать последний файл", "!pop")
                )
            else:
                rows += [[("Нет текста · +" + str(p["topic"]) + " ₽", "!without")]]
        if k in ("wish", "promo"):
            rows += [[SKIP]]
        if k == "date":
            rows += [[("По договорённости", "!skip")]]
        if k == "edit":
            rows = line(*[(v, "!field:" + f) for f, v in FIELDS.items()])
        if k == "summary":
            if d["style"] == "saved" and not self.user["hand"]:
                return self.ask("style", "Почерк пока не подтверждён.")
            if d["style"] == "new" and self.user["hand"]:
                d["style"] = "saved"
            if d["promo"] and not self.db.pct(d["promo"]):
                d["promo"] = ""
                error = "Промокод больше не действует. Сумма пересчитана."
            b = calculate(d, p, self.db.pct(d["promo"]))
            self.s["quote"] = pack(b)
            if self.web:
                msg += "\nРеквизиты придут в личный чат с ботом. После перевода отправьте чек туда же."
            msg += "\n\n" + summary(d, b)
            rows = line(
                (
                    ("Перейти к оплате в боте · " if self.web else "✅ Подтвердить · ")
                    + money(b["total"]),
                    "!confirm",
                ),
                ("✏️ Изменить заказ", "!edit"),
            )
            if d["style"] == "new" or d["take"] == "delivery":
                rows += [[self.contact]]
        if k != "kind" or self.s.get("editing"):
            rows += [[BACK]]
        if k not in ("summary", "edit"):
            msg = (
                f"Шаг {self.steps().index(k) + 1} из {len(self.steps()) - 1}\n\n" + msg
            )
        self.screen("wizard", ("⚠️ " + error + "\n\n" if error else "") + msg, rows)

    def wizard(self, a, t, m):
        if self.user["erase"]:
            return self.profile()
        d = self.d
        k = self.s["step"]
        editing = self.s.get("editing")
        if a == "!edit" and k == "summary":
            return self.ask("edit")
        if a.startswith("!field:") and k == "edit":
            field = a.split(":")[1]
            if field not in FIELDS:
                return self.ask("edit")
            self.s["editing"] = pack(d)
            return self.ask(field)
        if a == "!back":
            if editing and k not in ("topic", "pages"):
                self.d = self.s["draft"] = unpack(self.s.pop("editing"))
                return self.ask("edit")
            if k == "edit":
                return self.ask("summary")
            return self.ask(self.steps()[max(0, self.steps().index(k) - 1)])
        if k == "summary" and a == "!confirm":
            if self.db.setting("paused") == "1":
                return self.home("Приём заказов временно приостановлен.")
            if d.get("date") in self.db.setting("blocked", "").split():
                return self.ask("date", "На эту дату запись закрыта.")
            if d["style"] == "new" and not self.user["hand"]:
                for pending in self.db.all(
                    "SELECT id,details FROM orders WHERE uid=? AND status!='cancel' AND hand_added=0",
                    self.u,
                ):
                    if (
                        pending["details"]
                        and unpack(pending["details"])["style"] == "new"
                    ):
                        return self.screen(
                            "wizard",
                            f"Добавление почерка уже есть в заказе №{pending['id']}. Чтобы не платить дважды, дождитесь отметки администратора или выберите стандартный почерк.",
                            line(
                                self.contact,
                                ("Обновить расчёт", "!resume"),
                                ("Изменить заказ", "!edit"),
                            ),
                        )

            b = calculate(d, self.db.prices(), self.db.pct(d["promo"]))
            if self.s.get("quote") != pack(b) or (
                d["style"] != "std"
                and bool(self.user["hand"]) != (d["style"] == "saved")
            ):
                return self.ask(
                    "summary", "Условия изменились. Проверьте сумму ещё раз."
                )
            if not b["total"]:
                return self.ask("summary", "Уточните цены у администратора.")
            i = self.db.create(self.u, d, b)
            self.s.clear()
            return self.detail(self.db.order(i), send_chat=True)
        if k in OPTIONS and a.startswith("!v:"):
            v = a.split(":")[1]
            if v not in OPTIONS[k]:
                return self.ask(k)
            if (
                k == "style"
                and v != "std"
                and bool(self.user["hand"]) != (v == "saved")
            ):
                return self.ask(k, "Статус почерка изменился.")
            d[k] = v == "yes" if k == "sleeve" else v
        elif k == "source":
            if a == "!without" and not d["files"]:
                d["without"] = True
            elif a == "!pop" and d["files"]:
                d["files"].pop()
                return self.ask(k)
            elif a == "!files" and d["files"]:
                d.update(without=False, pages=sum(f["n"] for f in d["files"]), topic="")
            elif m and m.get("n"):
                if (
                    len(d["files"]) >= 30
                    or sum(f["n"] for f in d["files"]) + m["n"] > 1000
                ):
                    return self.ask(k, "Максимум 30 файлов и 1000 страниц.")
                if any(f["unique"] == m["unique"] for f in d["files"]):
                    return self.ask(k, "Этот файл уже добавлен.")
                d["files"].append(m)
                d["without"] = False
                return self.ask(k)
            else:
                return self.ask(
                    k, (m or {}).get("error", "Нужны PDF, DOCX, JPG, PNG или фото.")
                )
        elif k == "topic" and 1 <= len(t) <= 250:
            d["topic"] = t
        elif k == "pages" and re.fullmatch(r"[0-9]{1,4}", t) and 1 <= int(t) <= 1000:
            d["pages"] = int(t)
        elif k == "date":
            if a == "!skip":
                d[k] = "По договорённости"
            else:
                try:
                    date = datetime.strptime(t, "%d.%m.%Y").date()
                    if (
                        date < now().date()
                        or date.strftime("%d.%m.%Y")
                        in self.db.setting("blocked", "").split()
                    ):
                        raise ValueError()
                except ValueError:
                    return self.ask(k, "Введите сегодняшнюю или будущую дату.")
                d[k] = date.strftime("%d.%m.%Y")
        elif k == "wish" and (a == "!skip" or 1 <= len(t) <= 500):
            d[k] = t or "Нет"
        elif k == "promo":
            if a != "!skip" and not self.db.pct(t.upper()):
                return self.ask(k, "Промокод не найден.")
            d[k] = t.upper()
        else:
            return self.ask(k, "Проверьте ответ или выберите кнопку.")
        if editing and k != "topic" and not (k == "source" and d["without"]):
            self.s.pop("editing")
            return self.ask("summary")
        if (
            k == "source"
            and d.get("files")
            or k == "pages"
            or (k == "topic" and self.s.get("preset", {}).get("pages"))
        ) and self.s.get("preset"):
            opts = self.s.pop("preset")
            requested = opts["style"]
            if requested != "std":
                opts["style"] = "saved" if self.user["hand"] else "new"
            d.update(
                {key: opts[key] for key in ("paper", "ink", "style", "sleeve", "take")}
            )
            self.s["take_from_site"] = True
            return self.ask("date")
        if k == "date" and self.s.pop("take_from_site", False):
            return self.ask("wish")
        return self.ask(self.steps()[self.steps().index(k) + 1])

    def payinfo(self):
        return {k: self.db.setting(k, self.c[k]) for k in PAY_KEYS}

    def detail(self, o, note="", send_chat=False):
        i = o["id"]
        s = o["status"]
        d = unpack(o["details"])
        msg = order_text(o)
        rows = []
        if s == "pay":
            info = self.payinfo()
            msg += f"\n\nПеревод по СБП\n{info['phone']}\n{info['bank']} · {info['recipient']}\nСумма · {money(o['total'])}\n\nПосле перевода нажмите «Я оплатил» и прикрепите чек. Если уже перевели деньги, не платите повторно."
            rows = line(
                ("💳 Я оплатил", f"pay:{i}"),
                ("✏️ Изменить до оплаты", f"editpay:{i}"),
                ("Отменить заказ", f"cancel:{i}"),
            )
        if s == "done" and not o["stars"]:
            rows += [[("⭐ Оставить отзыв", f"review:{i}")]]
        if d["style"] == "new" and not self.user["hand"]:
            msg += f"\n\nПришлите образец почерка администратору в личные сообщения и укажите номер заказа {i}."
        if d["take"] == "self":
            msg += "\n\n" + self.c["pickup"]
        rows += line(self.contact, ("← Мои заказы", "orders:0"))
        if self.web and s == "pay":
            if send_chat:
                self.handoff = {
                    "id": i,
                    "text": "Заказ с сайта\n\n" + msg,
                    "buttons": rows + [[HOME]],
                }
            # Платёжные реквизиты остаются только в личном чате.
            msg = (
                order_text(o)
                + "\n\nРеквизиты и отправка чека доступны в чате с ботом. Если перевод уже сделан, не оплачивайте заказ повторно."
            )
            rows[0] = [("Перейти к оплате в боте", f"chatpay:{i}")]
        self.screen("detail", (note + "\n\n" if note else "") + msg, rows)

    def customer(self, a, t, m):
        parts = a.split(":")
        cmd = parts[0]
        if cmd == "orders":
            return self.list_orders("my", int(parts[1]))
        i = (
            int(parts[1])
            if cmd
            in ("order", "pay", "cancel", "editpay", "!cancelok", "!editok", "review")
            else self.s.get("target", 0)
        )
        o = self.db.order(i)
        if not o or o["uid"] != self.u:
            return self.home("Заказ не найден.")
        back = [[("← К заказу", f"order:{i}")]]
        if cmd == "order":
            return self.detail(o)
        if cmd == "review" and o["status"] == "done" and not o["stars"]:
            self.s["target"] = i
            return self.screen(
                "stars",
                f"Оцените заказ №{i} от 1 до 5.",
                [[(str(j), f"!stars:{j}") for j in range(1, 6)]] + back,
            )
        if cmd == "!stars" and self.view == "stars" and 1 <= int(parts[1]) <= 5:
            self.s["rating"] = int(parts[1])
            return self.screen(
                "reviewtext",
                "Напишите отзыв до 500 знаков или сохраните только оценку.",
                [[("Без комментария", "!noComment")]] + back,
            )
        if (
            self.view == "reviewtext"
            and cmd in ("", "!noComment")
            and o["status"] == "done"
            and not o["stars"]
        ):
            if cmd != "!noComment" and not 1 <= len(t) <= 500:
                return self.screen("reviewtext", "Нужен текст до 500 знаков.", back)
            stars = self.s["rating"]
            self.db.run("UPDATE orders SET stars=?,review=? WHERE id=?", (stars, t, i))
            self.db.queue(
                self.admin, f"Отзыв по заказу №{i}\n{'⭐' * stars}\n{t}", owner=self.u
            )
            return self.home("Спасибо за отзыв!")
        if o["status"] != "pay":
            return self.detail(o)
        if cmd in ("cancel", "editpay"):
            edit = cmd == "editpay"
            if edit and self.user["erase"]:
                return self.profile()
            msg = (
                "Этот счёт будет отменён. Заказ откроется для редактирования и заменит текущий черновик."
                if edit
                else "Отменить заказ?"
            )
            return self.screen(
                "confirmcancel",
                f"№{i} · {msg}\nЕсли деньги уже переведены, обратитесь к администратору.",
                [[("Подтверждаю", f"!{'editok' if edit else 'cancelok'}:{i}")]]
                + back
                + [[self.contact]],
            )
        if cmd in ("!editok", "!cancelok"):
            self.db.change(i, "pay", "cancel", o["attempt"])
            if self.check_remove(self.u):
                return self.say("Заказ отменён. Профиль удалён по вашей заявке.")
            if cmd == "!editok":
                self.s.clear()
                self.d = self.s["draft"] = unpack(o["details"])
                return self.ask("edit")
            return self.home(f"Заказ №{i} отменён.")
        if cmd == "pay" or (self.view == "receipt" and cmd == ""):
            self.s["target"] = i
            if (
                cmd == "pay"
                or not m
                or m.get("ext") not in ("jpg", "jpeg", "png", "pdf")
                or m.get("error")
            ):
                return self.screen(
                    "receipt",
                    f"Заказ №{i} · {money(o['total'])}\n\nПрикрепите чек перевода одним сообщением. Подойдёт фотография, скриншот JPG/PNG или PDF до 15 МБ. Убедитесь, что видны сумма и дата.",
                    back,
                )
            if not self.db.change(i, "pay", "check", o["attempt"], m):
                return self.detail(self.db.order(i))
            o = self.db.order(i)
            self.db.queue(
                self.admin,
                "🧾 Новый чек на проверку\n" + ident(self.user) + "\n" + order_text(o),
                [[("Открыть заказ", f"a:order:{i}")]],
                owner=self.u,
            )
            for x in data_files(o):
                self.db.queue(self.admin, owner=self.u, **x)
            return self.detail(
                o,
                "Чек принят. Администратор проверит перевод. Повторно платить не нужно.",
            )
        return self.detail(o)

    def check_remove(self, u):
        if self.db.user(u)["erase"] and not self.db.active(u):
            self.remove(u)
            return True
        return False

    def list_orders(self, stage, page):
        rows = []
        page = max(0, page)
        if stage == "my":
            where = "uid=?"
            args = [self.u]
        elif stage == "all":
            where = "uid IS NOT NULL"
            args = []
        else:
            where = "uid IS NOT NULL AND status=?"
            args = [stage]
        os = self.db.all(
            f"SELECT * FROM orders WHERE {where} ORDER BY id DESC LIMIT 9 OFFSET ?",
            *args,
            page * 8,
        )
        for o in os[:8]:
            label = f"№{o['id']} · {KINDS[unpack(o['details'])['kind']]} · {o['total']} ₽ · {STATUS[o['status']].split()[0]}"
            rows += [
                [(label, ("order:" if stage == "my" else "a:order:") + str(o["id"]))]
            ]
        rows += pager(
            page, len(os) > 8, "orders" if stage == "my" else "a:list:" + stage
        )
        if stage != "my":
            rows += [[ADMIN]]
        self.screen(
            "list",
            STATUS.get(stage, "Мои заказы" if stage == "my" else "Все заказы")
            + (f" · стр. {page + 1}" if os else "\nЗдесь пока нет заказов."),
            rows,
        )

    def gallery(self, page, admin):
        clause = "" if admin else " WHERE studio=1"
        count = self.db.one("SELECT count(*) FROM gallery" + clause)[0]
        page = max(0, min(page, count - 1))
        rows = []
        if count:
            r = self.db.one(
                "SELECT * FROM gallery" + clause + " ORDER BY id DESC LIMIT 1 OFFSET ?",
                page,
            )
            self.say(f"Пример работы {page + 1} из {count}", media=unpack(r["media"]))
            rows = pager(page, page + 1 < count, "a:gallery" if admin else "gallery")
            if admin:
                label = (
                    "Скрыть образец"
                    if r["studio"]
                    else "Опубликовать как почерк студии"
                )
                rows += [[(label, f"a:publish:{r['id']}:{1 - r['studio']}:{page}")]]
                rows += [[("Удалить пример", f"a:delmedia:{r['id']}")]]
        if admin:
            rows += line(("➕ Добавить почерк студии", "a:input:gallery"), ADMIN)
        else:
            rows += [[("📝 Оформить заказ", "start")]]
        self.screen(
            "gallery",
            "Примеры работ"
            if count
            else "Скоро здесь появятся фото и видео работ студии.",
            rows,
        )

    def admin_order(self, o):
        if not o or not o["uid"]:
            return self.panel("Заказ недоступен.")
        i = o["id"]
        rows = controls(o) + line(
            ("Материалы и чек", f"a:files:{i}"),
            ("Профиль клиента", f"a:user:{o['uid']}"),
            ADMIN,
        )
        account = self.db.one("SELECT phone FROM account WHERE uid=?", o["uid"])
        msg = (
            (account[0] + " · " if account else "")
            + ident(self.db.user(o["uid"]))
            + "\n"
            + order_text(o)
        )
        if o["stars"]:
            msg += "\n\n" + "⭐" * o["stars"] + " " + o["review"]
        self.screen("admin", msg, rows, False)

    def panel(self, note=""):
        rows = [
            [("🆕 Ожидают оплаты", "a:list:pay:0"), ("🧾 Чеки", "a:list:check:0")],
            [("💳 Оплачены", "a:list:paid:0"), ("✍️ В работе", "a:list:work:0")],
            [("📦 Готовы", "a:list:ready:0"), ("✅ Выданы", "a:list:done:0")],
            [("❌ Отменены", "a:list:cancel:0"), ("Все заказы", "a:list:all:0")],
            [("👥 Клиенты и почерки", "a:users:0"), ("📊 Статистика", "a:stats")],
            [("💰 Цены", "a:prices"), ("СБП", "a:payment")],
            [("📸 Примеры", "a:gallery:0"), ("Промокоды", "a:promos:0")],
            [("📢 Рассылка", "a:input:news"), ("Отзывы", "a:reviews:0")],
            [
                (
                    "Открыть приём"
                    if self.db.setting("paused") == "1"
                    else "Приостановить приём",
                    "!a:pause",
                ),
                ("Закрытые даты", "a:input:blocked"),
            ],
            [("Резервная копия", "a:backup"), ("Уведомления", "a:queue")],
        ]
        self.screen(
            "admin", (note + "\n\n" if note else "") + "⚙️ Управление студией", rows
        )

    def management(self, a, t, m):
        if a == "admin":
            return self.panel()
        if not a:
            return self.admin_input(t, m)
        p = a.split(":")
        cmd = p[1]
        back = [[ADMIN]]
        if cmd == "pause" and p[0] == "!a":
            self.db.run(
                "INSERT OR REPLACE INTO settings VALUES('paused',?)",
                ("0" if self.db.setting("paused") == "1" else "1",),
            )
            return self.panel("Настройки приёма обновлены.")
        if p[0] in ("move", "acancel"):
            i = int(p[1])
            o = self.db.order(i)
            if not o or not o["uid"]:
                return self.panel("Заказ недоступен.")
            if p[0] == "acancel":
                return self.screen(
                    "admin",
                    f"Отменить заказ №{i}? Если деньги получены, возврат нужно согласовать отдельно.",
                    line(
                        ("Да, отменить", f"!a:cancel:{i}:{p[2]}:{p[3]}"),
                        ("Назад", f"a:order:{i}"),
                    ),
                )
            if (
                p[2:4] == ["check", "pay"]
                and o["status"] == "check"
                and o["attempt"] == int(p[4])
            ):
                self.s.update(input="reject", reject=[i, int(p[4])])
                return self.screen(
                    "ainput", f"Заказ №{i} · Укажите причину отклонения чека.", back
                )
            return self.move(o, p[2], p[3], int(p[4]))
        if cmd == "cancel":
            return self.move(self.db.order(int(p[2])), p[3], "cancel", int(p[4]))
        if cmd == "list":
            return self.list_orders(p[2], int(p[3]))
        if cmd in ("order", "files"):
            o = self.db.order(int(p[2]))
            if cmd == "files" and o and o["uid"]:
                self.out.extend(data_files(o))
            return self.admin_order(o)
        if cmd == "stats":
            lines = [
                "Статистика студии",
                f"Пользователей · {self.db.one('SELECT count(*) FROM users')[0]}",
            ]
            for s, label in STATUS.items():
                lines.append(
                    f"{label} · {self.db.one('SELECT count(*) FROM orders WHERE status=?', s)[0]}"
                )
            for title, cut in [
                ("всего", ""),
                ("с начала месяца", stamp()[:7]),
                ("за сегодня", stamp()[:10]),
            ]:
                amount = self.db.one(
                    "SELECT coalesce(sum(total),0) FROM orders WHERE status IN ('paid','work','ready','done') AND coalesce(paid_at,created)>=?",
                    cut,
                )[0]
                lines.append(f"Подтверждено {title} · {money(amount)}")
            lines.append("Отменённые заказы исключены.")
            return self.screen("admin", "\n".join(lines), back)
        if cmd == "users":
            page = int(p[2])
            users = self.db.all(
                "SELECT * FROM users ORDER BY joined DESC,uid DESC LIMIT 9 OFFSET ?",
                page * 8,
            )
            rows = line(
                *[
                    (("🖋 " if u["hand"] else "") + ident(u), f"a:user:{u['uid']}")
                    for u in users[:8]
                ]
            )
            return self.screen(
                "admin",
                "Клиенты · 🖋 означает, что почерк в базе",
                rows
                + pager(page, len(users) > 8, "a:users")
                + [[("По ID или телефону", "a:input:find")]]
                + back,
            )
        if cmd in ("user", "hand"):
            uid = int(p[2])
            u = self.db.user(uid)
            if not u:
                return self.panel("Профиль не найден.")
            if cmd == "hand":
                val = int(p[3])
                if u["hand"] != val:
                    self.db.run("UPDATE users SET hand=? WHERE uid=?", (val, uid))
                    if val:
                        self.db.run(
                            "UPDATE orders SET hand_added=1 WHERE uid=?", (uid,)
                        )
                    self.db.queue(
                        uid,
                        "🖋 Почерк внесён в базу. При следующем заказе выберите «Мой из базы» бесплатно."
                        if val
                        else "Отметка о сохранённом почерке снята.",
                        [[HOME]],
                    )
                u = self.db.user(uid)
            n = self.db.one("SELECT count(*) FROM orders WHERE uid=?", uid)[0]
            rows = line(
                (
                    "Снять отметку почерка"
                    if u["hand"]
                    else "Подтвердить внесение почерка",
                    f"!a:hand:{uid}:{1 - u['hand']}",
                ),
                ("← Клиенты", "a:users:0"),
                ADMIN,
            )
            phone = self.db.one("SELECT phone FROM account WHERE uid=?", uid)
            rows[:0] = line(
                *[
                    (f"Заказ №{o['id']} · {o['total']} ₽", f"a:order:{o['id']}")
                    for o in self.db.all(
                        "SELECT id,total FROM orders WHERE uid=? ORDER BY id DESC LIMIT 10",
                        uid,
                    )
                ]
            )
            return self.screen(
                "admin",
                ident(u)
                + (("\n" + phone[0]) if phone else "")
                + f"\nЗаказов · {n}\nСогласие · {u['consent']}\nПочерк · {'в базе' if u['hand'] else 'нет'}\nОтметку ставьте после получения образца и проверки оплаты.",
                rows,
            )
        if cmd in ("prices", "payment"):
            if cmd == "prices":
                prices = self.db.prices()
                rows = line(
                    *[
                        (f"{name} · {prices[k]} ₽", "a:input:" + k)
                        for k, (name, _) in PRICES.items()
                    ]
                )
                rows += [[("Заменить фото прайса", "a:input:photo")]]
            else:
                rows = line(
                    *[
                        (PAY_KEYS[k] + " · " + v, "a:input:" + k)
                        for k, v in self.payinfo().items()
                    ]
                )
            return self.screen(
                "admin",
                "Нажмите на значение для изменения. Суммы уже выставленных счетов сохраняются. Фото прайса обновляется отдельно.",
                rows + back,
            )
        if cmd == "gallery":
            return self.gallery(int(p[2]), True)
        if cmd == "publish":
            self.db.run(
                "UPDATE gallery SET studio=? WHERE id=?", (int(p[3]) == 1, int(p[2]))
            )
            return self.gallery(int(p[4]), True)
        if cmd == "delmedia":
            return self.screen(
                "admin",
                "Удалить этот пример?",
                [[("Да, удалить", "!a:del:" + p[2])]] + back,
            )
        if cmd == "del":
            self.db.run("DELETE FROM gallery WHERE id=?", (int(p[2]),))
            return self.gallery(0, True)
        if cmd == "promos":
            page = int(p[2])
            codes = self.db.all(
                "SELECT * FROM promo ORDER BY code LIMIT 9 OFFSET ?", page * 8
            )
            rows = line(
                *[
                    (f"Удалить {r['code']} · {r['pct']}%", "!a:drop:" + r["code"])
                    for r in codes[:8]
                ]
            )
            return self.screen(
                "admin",
                "Промокоды действуют до удаления. Скидка на всю сумму, один код на заказ.",
                rows
                + pager(page, len(codes) > 8, "a:promos")
                + [[("Добавить или изменить", "a:input:promo")]]
                + back,
            )
        if cmd == "drop":
            self.db.run("DELETE FROM promo WHERE code=?", (p[2],))
            return self.management("a:promos:0", "", None)
        if cmd == "reviews":
            page = int(p[2])
            rs = self.db.all(
                "SELECT * FROM orders WHERE stars IS NOT NULL ORDER BY id DESC LIMIT 6 OFFSET ?",
                page * 5,
            )
            msg = "\n\n".join(
                f"№{r['id']} · {r['stars']}/5\n{r['review']}" for r in rs[:5]
            )
            return self.screen(
                "admin",
                msg or "Отзывов пока нет.",
                pager(page, len(rs) > 5, "a:reviews") + back,
            )
        if cmd == "backup":
            self.force_backup = True
            return self.panel("Локальная копия базы за сегодня обновлена.")
        if cmd == "queue":
            pending = self.db.one("SELECT count(*) FROM queue WHERE tries<8")[0]
            failed = self.db.one("SELECT count(*) FROM queue WHERE tries>=8")[0]
            return self.screen(
                "admin",
                f"В очереди · {pending}\nНе доставлено · {failed}",
                [[("Повторить неудачные", "!a:retry")]] + back,
            )
        if cmd == "retry":
            self.db.run("UPDATE queue SET tries=0,due=0 WHERE tries>=8")
            return self.panel("Неудачные отправки возвращены в очередь.")
        if cmd == "input":
            k = p[2]
            self.s["input"] = k
            msg = {
                "gallery": "Пришлите только образец почерка студии без данных клиента. Фото или видео сразу появится в публичной галерее.",
                "photo": "Пришлите новое фото прайса.",
                "promo": "Код и процент скидки через пробел, например STUDENT 10. Допустимо 1–99%.",
                "find": "Введите Telegram ID или телефон с кодом страны.",
                "blocked": "Закрытые даты · "
                + self.db.setting("blocked", "нет")
                + "\nПришлите весь список через пробел в формате ДД.ММ.ГГГГ или минус для очистки.",
                "news": "Отправьте текст рассылки до 3000 знаков. Перед отправкой будет предпросмотр.",
            }.get(k)
            if k in PRICES:
                msg = PRICES[k][0] + " · введите цену в рублях от 1 до 100 000."
            if k in PAY_KEYS:
                msg = PAY_KEYS[k] + " · отправьте новое значение."
            return self.screen("ainput", msg, back)
        if cmd == "send":
            msg = self.s.pop("broadcast", "")
            if not msg:
                return self.panel("Черновик рассылки отсутствует.")
            subs = self.db.all("SELECT uid FROM users WHERE news=1")
            for r in subs:
                self.db.queue(
                    r[0],
                    BRAND + "\n\n" + msg,
                    [[("Управление подпиской", "profile")]],
                    news=True,
                )
            return self.panel(f"Сообщений в очереди · {len(subs)}")
        return self.panel()

    def admin_input(self, t, m):
        k = self.s["input"]

        def invalid(msg):
            return self.screen("ainput", msg, [[ADMIN]])

        if k == "reject":
            if not 1 <= len(t) <= 400:
                return invalid("Введите причину до 400 знаков.")
            i, attempt = self.s["reject"]
            self.reason = t
            return self.move(self.db.order(i), "check", "pay", attempt)
        if k == "blocked":
            try:
                dates = (
                    []
                    if t == "-"
                    else [
                        datetime.strptime(x, "%d.%m.%Y").strftime("%d.%m.%Y")
                        for x in t.split()
                    ]
                )
                if len(dates) > 200 or not t:
                    raise ValueError()
            except ValueError:
                return invalid("Пришлите до 200 дат в формате ДД.ММ.ГГГГ.")
            self.db.run(
                "INSERT OR REPLACE INTO settings VALUES('blocked',?)",
                (" ".join(sorted(set(dates))),),
            )
            return self.panel("Календарь обновлён.")
        if k == "find":
            from portal import normalize

            try:
                row = self.db.one("SELECT uid FROM account WHERE phone=?", normalize(t))
                if row:
                    return self.management("a:user:" + str(row[0]), "", None)
            except ValueError:
                pass
            if not re.fullmatch("[0-9]{1,18}", t):
                return invalid("Нужен числовой ID.")
            return self.management("a:user:" + t, "", None)
        if k == "news":
            if not 1 <= len(t) <= 3000:
                return invalid("Пришлите от 1 до 3000 знаков.")
            self.s["broadcast"] = t
            n = self.db.one("SELECT count(*) FROM users WHERE news=1")[0]
            return self.screen(
                "admin",
                f"Предпросмотр · подписчиков {n}\n\n" + BRAND + "\n\n" + t,
                line(("Отправить подписчикам", "!a:send"), ADMIN),
            )
        if k == "promo":
            match = re.fullmatch(r"([A-ZА-ЯЁ0-9_-]{2,20})\s+([1-9][0-9]?)%?", t.upper())
            if not match:
                return invalid("Пример формата — STUDENT 10")
            self.db.run("INSERT OR REPLACE INTO promo VALUES(?,?)", match.groups())
            return self.management("a:promos:0", "", None)
        if k == "gallery":
            if not m or m["type"] not in ("photo", "video"):
                return invalid("Пришлите как фото или видео.")
            self.db.run("INSERT INTO gallery(media,studio) VALUES(?,1)", (pack(m),))
            return self.gallery(0, True)
        if k == "photo":
            if not m or m["type"] != "photo":
                return invalid("Пришлите изображение как фотографию.")
            t = pack(m)
        elif k in PRICES:
            if not re.fullmatch("[0-9]{1,6}", t) or not 1 <= int(t) <= 100000:
                return invalid("Допустимо целое число от 1 до 100 000.")
        elif k in PAY_KEYS:
            if not 2 <= len(t) <= 80 or "\n" in t:
                return invalid("Нужна одна строка от 2 до 80 символов.")
            if k == "phone" and not valid_phone(t):
                return invalid("Проверьте номер СБП.")
        else:
            return self.panel()
        self.db.run("INSERT OR REPLACE INTO settings VALUES(?,?)", (k, t))
        return self.management("a:payment" if k in PAY_KEYS else "a:prices", "", None)

    def move(self, o, s, dest, attempt):
        if not o or not o["uid"]:
            return self.panel("Заказ не найден.")
        i = o["id"]
        u = o["uid"]
        if dest == "check" or not self.db.change(i, s, dest, attempt):
            self.say("Статус уже изменился или чек заменён. Действие пропущено.")
            return self.admin_order(self.db.order(i))
        if dest == "paid":
            self.db.run("UPDATE orders SET paid_at=? WHERE id=?", (stamp(), i))
        msg = f"Заказ №{i}\n" + STATUS[dest]
        d = unpack(o["details"])
        buttons = [[("Открыть заказ", f"order:{i}")]]
        if dest == "pay":
            self.db.run(
                "INSERT OR REPLACE INTO rejections VALUES(?,?)", (i, self.reason)
            )
            msg += "\nПричина · " + self.reason
            msg += "\nЧек отклонён. Проверьте данные и пришлите корректный чек. Если перевод уже сделан, не платите повторно, свяжитесь с администратором."
        if dest == "paid":
            msg += "\nПеревод одобрен. Спасибо за оплату!"
            if d["style"] == "new" and not d.get("sample"):
                msg += "\nОтправьте образец почерка администратору в личные сообщения с номером заказа."
        if dest == "ready":
            msg += "\n" + (
                self.c["pickup"]
                if d["take"] == "self"
                else "Свяжитесь с администратором для согласования доставки."
            )
        if dest == "done":
            buttons += [[("⭐ Оставить отзыв", f"review:{i}")]]
        buttons += [[self.contact]]
        if self.check_remove(u):
            self.say("Заявка на удаление исполнена. Профиль удалён.")
            self.out.append(
                {"to": u, "body": msg + "\nПрофиль удалён по вашей заявке."}
            )
            return self.panel()
        self.db.queue(u, msg, buttons)
        return self.admin_order(self.db.order(i))


def pager(page, more, prefix):
    row = []
    if page:
        row.append(("←", f"{prefix}:{page - 1}"))
    if more:
        row.append(("→", f"{prefix}:{page + 1}"))
    return [row] if row else []


def valid_phone(v):
    return bool(
        re.fullmatch(r"[+0-9() -]+", v) and 10 <= len(re.sub(r"\D", "", v)) <= 15
    )


def preset(code):
    """Открытая ссылка переносит только варианты выбора. Цену и объём определяет сервер."""
    match = re.fullmatch(
        r"web_(essay|notes|lab|draw|course)_(grid|line|a4)_(std|new|saved)_([01])_(blue|black)_(self|delivery)_([0-9]{1,4})",
        code.removeprefix("replace:"),
    )
    if not match:
        return None
    kind, paper, style, sleeve, ink, take, pages = match.groups()
    if int(pages) > 1000:
        return None
    return dict(
        kind=kind,
        paper=paper,
        style=style,
        sleeve=sleeve == "1",
        ink=ink,
        take=take,
        pages=int(pages),
    )
