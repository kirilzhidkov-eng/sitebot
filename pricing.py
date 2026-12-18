"""Все денежные величины — целые рубли. Округление скидки до ближайшего рубля."""

KINDS = {
    "essay": "Реферат",
    "notes": "Конспект",
    "lab": "Лабораторная работа",
    "draw": "Черчение",
    "course": "Курсовая работа",
}
PAPER = {"grid": "Тетрадь в клетку", "line": "Тетрадь в линейку", "a4": "Листы А4"}
INK = {"blue": "Синяя", "black": "Чёрная"}
STYLE = {"std": "Стандартный", "new": "Добавить мой почерк", "saved": "Мой из базы"}
TAKE = {"self": "Самовывоз", "delivery": "Доставка"}
PRICES = {
    "essay": ("Реферат · минимум", 300),
    "side": ("Сторона в тетради", 18),
    "double": ("Работа на листе А4", 78),
    "lab": ("Лабораторная работа", 400),
    "draw": ("Черчение", 300),
    "course": ("Курсовая работа", 500),
    "topic": ("Подготовка текста без файла", 300),
    "book": ("Тетрадь", 100),
    "pen": ("Ручка", 80),
    "sheet": ("Бумага А4 за лист", 40),
    "sleeve": ("Прозрачный файл", 100),
    "new": ("Запись почерка", 500),
}


def calculate(d, p, discount=0):
    pages = d["pages"]
    if not isinstance(pages, int) or not 1 <= pages <= 1000 or not 0 <= discount <= 99:
        raise ValueError("Недопустимый объём или скидка")
    a4 = d["paper"] == "a4"
    sheets = (pages + 1) // 2
    lines = []

    def add(key, n=1):
        lines.append((PRICES[key][0], n, p[key], n * p[key]))

    if d["kind"] in ("lab", "draw", "course"):
        add(d["kind"])
    elif a4:
        add("double", sheets)
    else:
        add("side", pages * 2)
    if not d["files"]:
        add("topic")
    if a4:
        add("sheet", sheets)
    else:
        add("book", d.get("books", 1))
    add("pen", d.get("pens", 1))
    if d["sleeve"]:
        add("sleeve", int(d["sleeve"]))
    if d["style"] == "new":
        add("new")
    subtotal = sum(t[-1] for t in lines)
    if d["kind"] == "essay" and subtotal < p["essay"]:
        diff = p["essay"] - subtotal
        lines.append(("До минимума за реферат", 1, diff, diff))
        subtotal += diff
    reduction = (subtotal * discount + 50) // 100
    return {
        "lines": lines,
        "subtotal": subtotal,
        "percent": discount,
        "off": reduction,
        "total": subtotal - reduction,
    }


def bill(d, b):
    volume = f"{d['pages']} стр. → "
    if d["paper"] == "a4":
        volume += f"{(d['pages'] + 1) // 2} лист. А4, с двух сторон"
    else:
        volume += f"{d['pages'] * 2} тетрадных стр."
    rows = [volume, ""]
    for title, n, unit, total in b["lines"]:
        rows.append(
            f"{title} · {n} × {unit} = {total} ₽" if n > 1 else f"{title} · {total} ₽"
        )
    if b["percent"]:
        rows.append(f"Скидка {b['percent']}% ({d['promo']}) · −{b['off']} ₽")
    rows += ["", f"Итого к оплате  {b['total']:,} ₽".replace(",", " ")]
    if d["take"] == "delivery":
        rows.append("Доставка в сумму не входит. Условия уточните у администратора.")
    return "\n".join(rows)
