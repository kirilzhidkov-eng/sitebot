"use strict";
const $ = (q) => document.querySelector(q),
  panel = $("#panel"),
  page = $("#page"),
  err = $("#error");
const esc = (x) =>
  String(x ?? "").replace(
    /[&<>"']/g,
    (k) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[k],
  );
const money = (n) => Number(n).toLocaleString("ru-RU") + " ₽",
  idText = (i) => "CS-" + String(i).padStart(6, "0");
const kinds = {
    notes: "Конспект",
    essay: "Реферат",
    lab: "Лабораторная",
    draw: "Черчение",
    course: "Курсовая",
  },
  papers = { grid: "Тетрадь в клетку", line: "Тетрадь в линейку", a4: "Листы А4" },
  inks = { blue: "Синяя", black: "Чёрная" },
  styles = { std: "Почерк студии", new: "Добавить мой", saved: "Мой из базы" },
  takes = { self: "Самовывоз", delivery: "Доставка" };
const arts = [
  '<g transform="rotate(-12 50 42)"><rect x="20" y="12" width="56" height="65" rx="4" fill="#d9b894"/><rect x="17" y="8" width="56" height="65" rx="4" fill="#fff9ed"/><path d="M27 8v65M12 17h10m-10 9h10m-10 9h10m-10 9h10m-10 9h10m-10 9h10M34 22h28M34 30h25m-25 8h19m-19 8h28m-28 8h15"/></g><path fill="#d9b894" d="m51 69 5-15 33-38 7 6-33 38z"/><path d="m57 54 6 6m20-37 7 6"/>',
  '<g transform="rotate(10 52 42)"><path fill="#d9b894" d="M22 14h54v65H22z"/><path fill="#fff9ed" d="M28 7h44l12 12v54H28z"/><path d="M72 7v13h12M39 22h20m-20 8h32M39 38h32m-32 8h29M39 54h32m-32 8h21M35 14V8q0-9 9-5v12q-4 5-5 0V7"/></g>',
  '<path fill="#fff9ed" d="M30 11h29v5h-5v19l22 33q4 8-7 8H20q-11 0-7-8l22-33V16h-5z"/><path fill="#d9b894" d="M18 69 32 48q8-5 17 0l9 1 13 20q1 3-4 3H21z"/><path d="M35 16h19M35 24h7m-7 6h5m-8 9h7M66 31h9m-4-5v10M81 42h6m-3-3v6"/><circle cx="40" cy="58" r="4"/><circle cx="53" cy="64" r="2"/><circle cx="75" cy="14" r="5"/>',
  '<path fill="#fff9ed" fill-rule="evenodd" d="M10 73 70 8v65zM32 63h28V32z"/><path d="M22 73v-5m9 5v-6m9 6v-5m9 5v-6m9 6v-5M70 25h-4m4 8h-4m4 8h-4m4 8h-4"/><g transform="rotate(16 84 44)"><path fill="#d9b894" d="M80 9h9v55l-5 12-4-12z"/><path d="M80 64h9m-9-49h9m-4 0v48"/></g>',
  '<g transform="rotate(-8 52 42)"><rect x="22" y="6" width="57" height="70" rx="4" fill="#d9b894"/><rect x="27" y="5" width="56" height="68" rx="3" fill="#fff9ed"/><path d="M34 5v67M43 21h29m-29 7h26m-26 7h15"/><circle cx="66" cy="50" r="9" fill="#d9b894"/><path d="m60 57-3 10 8-4 6 5 1-11"/></g>',
];
let conf = {
    prices: {
      essay: 300,
      notes: 18,
      side: 18,
      double: 78,
      lab: 400,
      draw: 300,
      course: 500,
      topic: 300,
      book: 100,
      pen: 80,
      sheet: 40,
      sleeve: 100,
      new: 500,
    },
    contact: "https://t.me/THE_CALLIGRAPHER_STUDIO",
    gallery: [],
    blocked: [],
  },
  me = null,
  screen = "",
  active = 0,
  phone = "",
  retry = 0,
  afterLogin = "",
  bind = "",
  step = 0,
  quote,
  locked = false,
  timer,
  toastTimer,
  ready = false;
const startData = () => ({
  kind: "notes",
  paper: "grid",
  ink: "blue",
  take: "self",
  style: "std",
  sleeve: 0,
  pens: 1,
  books: 1,
  without: false,
  topic: "",
  pages: 5,
  date: "",
  wish: "",
  promo: "",
  files: [],
  nonce: Array.from(crypto.getRandomValues(new Uint32Array(4))).join("-"),
});
let calc = startData(),
  draft = startData(),
  incoming = null;
const button = (id, label, cls = "primary") =>
  '<button type="button" class="' + cls + '" data-do="' + id + '">' + label + "</button>";
const line = (a, b) => '<div class="line"><span>' + esc(a) + "</span><b>" + esc(b) + "</b></div>";
const actions = (...b) => '<div class="actions">' + b.join("") + "</div>";
const contact = () =>
  '<a href="' + esc(conf.contact) + '" target="_blank" rel="noopener">Связаться со студией</a>';
const link = (a, b) => button(a, b, "link");
function say(msg) {
  const t = $("#toast");
  panel.open ? panel.append(t) : document.body.append(t);
  clearTimeout(toastTimer);
  t.textContent = msg;
  t.hidden = false;
  toastTimer = setTimeout(() => (t.hidden = true), 3200);
}
function error(e) {
  if (!panel.open) return say(e.message);
  err.textContent = e.message;
  err.scrollIntoView({ block: "nearest" });
}
function show(mode, title, html, tag = "The Calligrapher’s Studio") {
  screen = mode;
  panel.className = mode === "calc" ? "calc" : mode === "wizard" ? "book" : "";
  remember(mode);
  err.textContent = "";
  $("#tag").textContent = tag;
  const content = '<h2 id="title">' + title + "</h2>" + html;
  page.innerHTML = mode === "wizard" ? spread(content) : content;
  if (!panel.open) panel.showModal();
  panel.scrollTop = 0;
  Reflect.get(window, "Telegram")?.WebApp?.BackButton?.show?.();
}
async function api(path, data) {
  const upload = data instanceof FormData;
  const res = await fetch(
    "/site/" + path,
    data === undefined
      ? { cache: "no-store" }
      : {
          method: "POST",
          keepalive: path === "draft",
          headers: { "X-Studio": "1", ...(upload ? {} : { "Content-Type": "application/json" }) },
          body: upload ? data : JSON.stringify(data),
        },
  );
  if (res.status === 401) {
    me = null;
    if (path === "me") return null;
  }
  if (!res.ok) {
    const msg = await res.text();
    throw Error(
      msg.length < 200 && !msg.includes("<") ? msg : "Сервер студии недоступен. Попробуйте позже.",
    );
  }
  return res.json();
}
function landing() {
  const p = conf.prices;
  $("#handPrice").textContent = money(p.new);
  $("#work").innerHTML = Object.entries(kinds)
    .map(([k, v], i) =>
      button(
        "kind:" + k,
        '<span class="jump"><svg><use href="#arrow"/></svg></span><svg class="art" viewBox="0 0 106 86">' +
          arts[i] +
          "</svg><h3>" +
          v +
          "</h3><p>" +
          (k === "notes"
            ? money(p.side) + " за страницу"
            : ["essay", "course", "draw"].includes(k)
              ? "от " + money(p[k]).replace(" ₽", "₽")
              : money(p[k])) +
          "</p>",
        "service",
      ),
    )
    .join("");
  $("#rates").innerHTML =
    "<div><h3>Работы</h3>" +
    [
      ["Лабораторная работа", "lab"],
      ["Реферат", "essay"],
      ["Черчение", "draw"],
      ["Курсовые", "course"],
      ["Тетрадный лист · 1 сторона", "side"],
      ["А4 · запись с двух сторон", "double"],
      ["Подготовка текста без файла", "topic"],
    ]
      .map(([l, k]) =>
        line(
          l,
          ["essay", "course", "draw"].includes(k)
            ? "от " + money(p[k]).replace(" ₽", "₽")
            : money(p[k]),
        ),
      )
      .join("") +
    "</div><div><h3>Материалы и услуги</h3>" +
    [
      ["Тетрадь в клетку или линейку", "book"],
      ["Синяя гелевая ручка", "pen"],
      ["Чёрная гелевая ручка", "pen"],
      ["Внесение почерка в базу", "new"],
      ["Лист бумаги А4", "sheet"],
      ["Прозрачный файл · 1 шт.", "sleeve"],
    ]
      .map(([l, k]) => line(l, money(p[k])))
      .join("") +
    "</div>";
  document.querySelectorAll("a.contact").forEach((a) => (a.href = conf.contact));
  $("#examples").innerHTML =
    conf.gallery
      .map((g) =>
        g.video
          ? '<video controls playsinline preload="none" src="/site/gallery/' + g.id + '"></video>'
          : '<img loading="lazy" alt="Пример работы студии" src="/site/gallery/' + g.id + '">',
      )
      .join("") ||
    '<p class="sub">Пока образцы готовятся к публикации, их можно запросить в студии. ' +
      contact() +
      "</p>";
  $("#notice").hidden = !conf.paused;
  $("#notice").textContent =
    "Приём заказов временно приостановлен. " +
    (conf.paused ? "Можно проверить статус уже оформленных работ." : "");
}
function field(name, title, type = "text", opts = "") {
  const val = screen === "calc" ? calc[name] : draft[name];
  let item =
    typeof type === "object"
      ? '<select name="' +
        name +
        '">' +
        Object.entries(type)
          .map(
            ([v, l]) =>
              '<option value="' +
              esc(v) +
              '" ' +
              (val === v ? "selected" : "") +
              ">" +
              esc(l) +
              "</option>",
          )
          .join("") +
        "</select>"
      : type === "textarea"
        ? '<textarea name="' + name + '" ' + opts + ">" + esc(val) + "</textarea>"
        : '<input type="' + type + '" name="' + name + '" value="' + esc(val) + '" ' + opts + ">";
  return '<label class="field">' + title + item + "</label>";
}
const number = (n, t, min = 1, max = 100) =>
  field(n, t, "number", 'min="' + min + '" max="' + max + '" required inputmode="numeric"');
const grid = (...fields) => '<div class="grid">' + fields.join("") + "</div>";
function materials(d) {
  return grid(
    field("paper", "Бумага", papers),
    field("ink", "Цвет ручки", inks),
    field(
      "style",
      "Почерк",
      screen === "wizard"
        ? me.hand
          ? { std: styles.std, saved: styles.saved }
          : { std: styles.std, new: styles.new }
        : styles,
    ),
    number("pens", "Ручек, шт."),
    d.paper !== "a4" ? number("books", "Тетрадей, шт.") : "",
    number("sleeve", "Прозрачных файлов", 0),
  );
}
function estimate(d) {
  const p = conf.prices,
    n = d.pages,
    sheets = Math.ceil(n / 2),
    a = d.paper === "a4",
    lines = [];
  const add = (l, k, q = 1) => lines.push([l, q, p[k], p[k] * q]);
  if (["draw", "lab", "course"].includes(d.kind)) add(kinds[d.kind], d.kind);
  else if (a) add("Запись А4", "double", sheets);
  else add("Тетрадные страницы", "side", 2 * n);
  if (d.without) add("Подготовка текста", "topic");
  if (a) add("Бумага А4", "sheet", sheets);
  else add("Тетрадь", "book", d.books);
  add("Ручка", "pen", d.pens);
  if (d.sleeve) add("Файл", "sleeve", d.sleeve);
  if (d.style === "new") add("Внесение почерка", "new");
  let total = lines.reduce((s, l) => s + l[3], 0);
  if (d.kind === "essay" && total < p.essay) {
    lines.push(["До минимума", 1, 0, p.essay - total]);
    total = p.essay;
  }
  return { lines, total };
}
function receipt(b) {
  return (
    b.lines.map(([l, q, , v]) => line(l + (q > 1 ? " × " + q : ""), money(v))).join("") +
    (b.off ? line("Скидка " + b.percent + "%", "−" + money(b.off)) : "") +
    '<div class="total">Итого <b>' +
    money(b.total) +
    "</b></div>"
  );
}
function calculator() {
  screen = "calc";
  show(
    "calc",
    "Калькулятор",
    '<div class="split"><div>' +
      field("kind", "Вид работы", kinds) +
      number("pages", "Страниц в исходном тексте", 1, 1000) +
      '<label class="check"><input type="checkbox" name="without" ' +
      (calc.without ? "checked" : "") +
      ">Нужна подготовка текста</label>" +
      materials(calc) +
      '</div><div class="receipt"><h3>Ваш расчёт</h3><div id="amount"></div><small>Без учёта доставки и промокода. Точную сумму проверим при оформлении.</small>' +
      button("transfer", "Оформить по расчёту", "primary full") +
      "</div></div>",
    "Предварительная стоимость",
  );
  refresh();
}
function refresh() {
  const valid = !page.querySelector(":invalid");
  $("#amount").innerHTML = valid
    ? receipt(estimate(calc))
    : "<p>Проверьте количество страниц и материалов.</p>";
  page.querySelector("[data-do=transfer]").disabled = !valid;
}
function auth(next) {
  afterLogin = next;
  show(
    "login",
    "Вход по телефону",
    '<p>Код придёт в Telegram от бота студии. При первом входе подтвердите свой номер в боте.</p><form data-form="code"><label class="field">Телефон<input type="tel" required autocomplete="tel" name="phone" placeholder="+7 999 123-45-67" value="' +
      esc(phone) +
      '"></label><label class="check"><input required type="checkbox" name="agree"><span>Даю согласие на обработку персональных данных для входа и заказов.</span></label>' +
      '<div class="documents">' +
      link("consent", "Полный текст согласия") +
      link("privacy", "Политика конфиденциальности") +
      link("policy", "Политика обработки персональных данных") +
      '</div><button class="primary full">Получить код</button></form>',
  );
}
function saveLogin() {
  try {
    sessionStorage.setItem(
      "pendingLogin",
      JSON.stringify({ phone, bind, retry, afterLogin, incoming }),
    );
  } catch {}
}
function forgetLogin() {
  try {
    sessionStorage.removeItem("pendingLogin");
  } catch {}
}
function restoreLogin() {
  try {
    const saved = JSON.parse(sessionStorage.getItem("pendingLogin"));
    if (
      !saved ||
      saved.retry < Date.now() - 240000 ||
      !["profile", "order", "orders"].includes(saved.afterLogin)
    ) {
      forgetLogin();
      return;
    }
    phone = saved.phone;
    retry = saved.retry;
    afterLogin = saved.afterLogin;
    incoming = saved.incoming;
    bind = saved.bind?.startsWith("https://t.me/" + conf.bot + "?start=bind_") ? saved.bind : "";
    codePage();
  } catch {
    forgetLogin();
  }
}
function codePage() {
  show(
    "code",
    "Введите код",
    "<p>" +
      esc(phone) +
      "</p>" +
      (bind
        ? '<p>Нажмите «Запустить» в боте, затем «Поделиться номером». Вернитесь сюда и введите полученный код.</p><a class="primary full" href="' +
          esc(bind) +
          '" target="_blank" rel="noopener">Подтвердить номер в Telegram</a>'
        : "<p>Проверьте сообщения бота. Код действует 60 секунд.</p>") +
      '<form data-form="verify"><label class="field">Код из Telegram<input name="code" autocomplete="one-time-code" inputmode="numeric" maxlength="6" pattern="[0-9]{6}" required></label><button class="primary full">Войти</button></form><div class="row between">' +
      link("change", "Изменить номер") +
      button("resend", "Повторить", "link") +
      "</div>",
  );
  tick();
}
function tick() {
  const b = page.querySelector("[data-do=resend]");
  if (!b) return;
  const n = Math.max(0, Math.ceil((retry - Date.now()) / 1000));
  b.textContent = n ? "Новый код через " + n + " с" : "Отправить ещё раз";
  b.disabled = !!n;
}
setInterval(tick, 500);
async function requestCode() {
  const r = await api("auth/code", { phone, agree: true });
  bind = r.bind;
  retry = Date.now() + 60000;
  saveLogin();
  codePage();
}
const uploadField = (name, text, multi = false) =>
  '<label class="file">' +
  esc(text) +
  '<input type="file" data-upload="' +
  name +
  '" ' +
  (multi
    ? 'multiple accept=".doc,.docx,.odt,.pptx,.txt,.rtf,.xlsx,.pdf,.png,.jpeg,.jpg"'
    : 'accept=".pdf,.jpg,.jpeg,.png"') +
  "></label>";
let saving = Promise.resolve();
function save() {
  if (!me) return;
  clearTimeout(timer);
  const snapshot = structuredClone(draft);
  me.draft = snapshot;
  saving = saving.catch(() => {}).then(() => api("draft", snapshot));
  saving.catch(error);
}
function schedule() {
  clearTimeout(timer);
  timer = setTimeout(save, 400);
}
function selected(d) {
  return (
    line("Работа", kinds[d.kind]) +
    line("Объём", d.pages + " стр.") +
    line("Бумага", papers[d.paper]) +
    line("Почерк", styles[d.style]) +
    line("Ручка", inks[d.ink]) +
    line("Получение", takes[d.take]) +
    line("Дата", d.date) +
    (d.topic && d.without
      ? "<p>" + (d.noTopic ? "Подобрать тему · " : "Тема · ") + esc(d.topic) + "</p>"
      : "") +
    (d.wish ? "<p>" + esc(d.wish) + "</p>" : "")
  );
}
let flip = "";
function spread(content) {
  const captions = ["Что будем писать?", "Как оформить?", "Когда заберёте?", "Всё верно?"];
  const hints = [
    "Выберите вид работы и приложите исходный текст. Если его нет, расскажите, на какую тему писать.",
    "Выберите бумагу, цвет ручки и почерк. Образец понадобится только для новой настройки.",
    "Отметьте удобную дату. Если есть требования к полям, заголовкам или оформлению, оставьте их в пожеланиях.",
    "Сверьте параметры и сумму. После подтверждения откроются реквизиты для оплаты.",
  ];
  return `<div class="spread ${flip}"><aside>
 <small>THE CALLIGRAPHER’S STUDIO</small><span class="chapter">0${step + 1}</span>
 <h3>${captions[step]}</h3><p>${hints[step]}</p><div id="bookSummary"></div>
 <div class="pageNo">— ${step * 2 + 1} —</div></aside>
 <div class="rightPage">${content}<div class="pageNo">— ${step * 2 + 2} —</div></div>
 ${flip ? '<div class="leaf" aria-hidden="true"><div class="front"><svg><use href="#pen"/></svg><i>Книга заказов</i><small>THE CALLIGRAPHER’S STUDIO</small></div><div class="reverse"></div></div>' : ""}</div>`;
}
function chapter() {
  const el = $("#bookSummary");
  if (!el) return;
  const n = draft.without ? draft.pages : draft.files.reduce((v, f) => v + (Number(f.n) || 0), 0);
  el.innerHTML =
    line("Работа", kinds[draft.kind]) +
    (n ? line("Страниц", n) : "") +
    (step ? line("Бумага", papers[draft.paper]) + line("Почерк", styles[draft.style]) : "") +
    (step === 3 ? line("Итого", money(quote.total)) : "");
}
function picture(key, name = "") {
  if (!key || !/^[a-f0-9]+$/.test(key)) return "";
  const url = "/site/preview/" + key;
  if (/\.pdf$/i.test(name)) return `<a download href="${url}">Скачать PDF</a>`;
  return !name || /\.(jpe?g|png)$/i.test(name)
    ? `<img class="preview" alt="${esc(name || "Вложение")}" src="${url}" loading="lazy">`
    : "";
}
function wizard(n) {
  flip = screen !== "wizard" ? "opening" : n > step ? "forward" : n < step ? "backward" : "";
  screen = "wizard";
  step = n;
  let h = "";
  if (n === 0) {
    h =
      field("kind", "Вид работы", kinds) +
      '<div class="tabs">' +
      button("source", "Есть текст", draft.without ? "" : "on") +
      button("topic", "Есть тема", draft.without && !draft.noTopic ? "on" : "") +
      button("noTopic", "Нет темы", draft.without && draft.noTopic ? "on" : "") +
      "</div>";
    if (draft.without)
      h +=
        `<div class="topicFee" role="status"><b>+${esc(conf.prices.topic)}₽ за тему</b><span>Включено в расчёт за подготовку текста</span></div>` +
        field(
          "topic",
          draft.noTopic ? "Предмет или направление" : "Название темы",
          "textarea",
          draft.noTopic
            ? 'maxlength="210" required placeholder="Например, история России. Тему подберёт студия"'
            : 'maxlength="250" required',
        ) +
        number("pages", "Сколько нужно страниц", 1, 1000);
    else
      h +=
        uploadField("source", "＋ Прикрепить материалы", true) +
        '<p class="hint small">До 30 файлов, до 15 МБ каждый. PDF, DOCX и фото считаем автоматически. Для остальных форматов укажите страницы вручную.</p>' +
        draft.files
          .map(
            (f, i) =>
              '<div class="box"><div class="row between"><span>' +
              esc(f.name) +
              "</span>" +
              link("remove:" + i, "Убрать") +
              "</div>" +
              picture(f.key, f.name) +
              (f.manual
                ? '<label class="field">Страниц<input name="manual' +
                  i +
                  '" type="number" value="' +
                  esc(f.n || "") +
                  '" min="1" max="1000" required></label>'
                : esc(f.n) + " стр.") +
              "</div>",
          )
          .join("");
  } else if (n === 1) {
    h =
      materials(draft) +
      '<p class="strict">Строгое правило: работаем только в своих тетрадях и своими ручками.</p>';
    if (draft.style === "new")
      h +=
        "<p><b>Внесение почерка · " +
        money(conf.prices.new) +
        '</b></p><details><summary>Как подготовить образец?</summary>Напишите весь алфавит и пару строк текста. Сфотографируйте лист целиком при хорошем освещении, без подписи.<p class="abc">' +
        $("#alphabet").textContent +
        "</p></details>" +
        (draft.sample
          ? picture(draft.sample, draft.sampleName) + link("clearsample", "Открепить от заказа")
          : me.sample
            ? button("useSample", "Прикрепить из профиля", "soft full")
            : "") +
        uploadField("sample", draft.sampleName || "＋ Загрузить образец") +
        '<p class="small">JPG, PNG или PDF до 15 МБ. Файл сохранится в профиле. Можно передать образец администратору позже.</p>';
  } else if (n === 2) {
    h =
      field("date", "Желаемая дата", "date", 'min="' + conf.today + '" required') +
      (conf.blocked.length
        ? '<p class="small">Нет записи · ' + conf.blocked.map(esc).join(", ") + "</p>"
        : "") +
      field("take", "Получение", takes) +
      (draft.take === "delivery" ? "<p>Доставка оплачивается отдельно. " + contact() + "</p>" : "") +
      field("wish", "Пожелания", "textarea", 'maxlength="500"') +
      field("promo", "Промокод, если есть", "text", 'maxlength="20"');
  } else
    h =
      selected(draft) +
      '<div class="box">' +
      receipt(quote) +
      "</div><small>После подтверждения вы увидите реквизиты СБП. Доставка в сумму не входит.</small>";
  show(
    "wizard",
    ["Материалы", "Оформление", "Срок и получение", "Проверка заказа"][n],
    '<div class="stepbar">' +
      [0, 1, 2, 3].map((i) => '<i class="' + (i <= n ? "on" : "") + '"></i>').join("") +
      "</div>" +
      h +
      actions(
        n ? button("back", "Назад", "border") : "",
        button("next", n === 3 ? "Подтвердить заказ" : "Продолжить"),
      ) +
      "<small>Черновик сохраняется автоматически</small>",
    "Заказ · шаг " + (n + 1) + " из 4",
  );
  chapter();
  panel
    .querySelector(".leaf")
    ?.addEventListener("animationend", (e) => e.currentTarget.remove(), { once: true });
}
async function start() {
  if (conf.paused || me.deleting) throw Error("Приём новых заказов недоступен.");
  if (me.draft?.nonce)
    return show(
      "resume",
      "Продолжить заказ?",
      "<p>У вас есть черновик. Новый заказ заменит его.</p>" +
        actions(button("resume", "Продолжить"), button("new", "Начать заново", "border")),
    );
  newOrder();
}
function newOrder() {
  draft = { ...startData(), ...incoming };
  incoming = null;
  if (draft.style !== "std") draft.style = me.hand ? "saved" : "new";
  wizard(0);
  save();
}
function profile() {
  show(
    "profile",
    "Личный кабинет",
    "<p>" +
      esc(me.phone) +
      '</p><div class="box">' +
      line("Заказов", me.orders.length) +
      line("Ваш почерк", me.hand ? "В базе" : "Не добавлен") +
      line("Оплачено", money(me.orders.filter((o) => o.paid).reduce((s, o) => s + o.total, 0))) +
      "</div>" +
      (me.deleting ? "<p>Профиль удалится после закрытия заказов.</p>" : "") +
      '<div class="box sampleBox"><h3>Образец почерка</h3>' +
      (me.sample
        ? picture(me.sample.key, me.sample.name) +
          "<p>" +
          esc(me.sample.name) +
          "</p>" +
          link("forgetSample", "Убрать из профиля")
        : "<p>Напишите алфавит от Аа до Яя и две строки текста. Сфотографируйте страницу сверху.</p>") +
      uploadField("profileSample", me.sample ? "Заменить образец" : "＋ Загрузить образец") +
      "<small>JPG, PNG или PDF до 15 МБ. Файл виден в кабинете. За настройку почерка платите только при заказе. Замена образца не меняет готовый почерк и оформленные заказы.</small></div>" +
      button("orders", "Мои заказы", "primary full") +
      (me.draft?.nonce ? button("resume", "Продолжить черновик", "soft full") : "") +
      button("payments", "История оплат", "soft full") +
      button("updates", "Уведомления", "soft full") +
      '<div class="row between">' +
      link("logout", "Выйти") +
      button("erase", "Удалить профиль", "link danger") +
      "</div>" +
      contact(),
  );
}
function list(view = "orders") {
  const paid = view === "payments";
  let items = me.orders.filter((o) => !paid || o.paid);
  if (view === "updates") items.sort((a, b) => b.updated.localeCompare(a.updated));
  show(
    view,
    { payments: "История оплат", orders: "Мои заказы", updates: "Уведомления" }[view],
    (view === "orders" && me.draft?.nonce ? button("resume", "Продолжить черновик", "soft full") : "") +
      (items
        .map((o) =>
          button(
            "detail:" + o.id,
            '<span class="row between"><b>' +
              idText(o.id) +
              "</b>" +
              money(o.total) +
              '</span><span class="row between">' +
              kinds[o.details.kind] +
              " · " +
              esc(paid ? o.paid : o.updated) +
              '</span><span class="badge">' +
              esc(paid ? "Перевод одобрен" : o.label) +
              "</span>" +
              (o.reason ? "<p>" + esc(o.reason) + "</p>" : ""),
            "entry",
          ),
        )
        .join("") || "<p>Здесь пока нет записей.</p>") +
      actions(button("order", "Новый заказ"), link("profile", "Профиль")),
  );
}
function detail(i) {
  active = i;
  const o = me.orders.find((v) => v.id === i);
  if (!o) return list();
  const p = me.payment;
  const seq = ["pay", "check", "paid", "work", "ready", "done"];
  let h =
    '<span class="badge">' +
    esc(o.label) +
    "</span><p>" +
    kinds[o.details.kind] +
    " · " +
    esc(o.created) +
    "</p>";
  if (o.status === "pay") {
    h +=
      (o.reason
        ? '<div class="warn">Чек отклонён. ' +
          esc(o.reason) +
          "<br>Если перевод выполнен, не платите повторно.</div>"
        : "") +
      '<div class="box"><h3>Перевод по СБП</h3>' +
      line("Банк", p.bank) +
      line("Получатель", p.recipient) +
      line("Телефон", p.phone) +
      link("copy:phone", "Скопировать номер") +
      line("Сумма", money(o.total)) +
      link("copy:total", "Скопировать сумму") +
      "</div><p>После перевода прикрепите чек. Подойдёт PDF, JPG или PNG до 15 МБ.</p>" +
      uploadField("receipt", "Я оплатил · прикрепить чек") +
      link("cancel", "Отменить заказ");
  } else if (o.status !== "cancel") {
    h +=
      '<div class="progress">' +
      ["Счёт создан", "Чек отправлен", "Оплата одобрена", "В работе", "Готов к выдаче", "Выдан"]
        .map(
          (l, j) =>
            '<p class="' +
            (j <= seq.indexOf(o.status) ? "done" : "") +
            '">' +
            (j <= seq.indexOf(o.status) ? "✓ " : "○ ") +
            l +
            "</p>",
        )
        .join("") +
      "</div>";
    if (o.details.style === "new" && !me.hand)
      h +=
        "<p>После проверки образца администратор отметит почерк в вашем профиле. Если вы ещё не отправили образец, напишите в студию. " +
        contact() +
        "</p>";
    if (o.status === "ready")
      h +=
        "<p>" +
        esc(o.details.take === "self" ? me.pickup : "Договоритесь с администратором о доставке.") +
        "</p>";
    if (o.status === "done")
      h += o.stars
        ? "<p>" + "★".repeat(o.stars) + " " + esc(o.review) + "</p>"
        : '<form data-form="review"><h3>Ваш отзыв</h3>' +
          field("stars", "Оценка", { 5: "5 ★", 4: "4 ★", 3: "3 ★", 2: "2 ★", 1: "1 ★" }) +
          field("text", "Комментарий", "textarea", 'maxlength="500"') +
          '<button class="soft">Отправить отзыв</button></form>';
  }
  h +=
    "<details><summary>Состав заказа</summary>" +
    selected(o.details) +
    receipt(o.bill) +
    "</details>" +
    o.files
      .map(
        (f) =>
          picture(f.preview) + '<p><a href="' + esc(f.url) + '" download>' + esc(f.name) + "</a></p>",
      )
      .join("") +
    actions(button("orders", "Все заказы", "border"), link("repeat", "Повторить заказ")) +
    "<p>" +
    contact() +
    "</p>";
  show("detail", idText(i), h, "Заказ");
}
async function loadMe() {
  me = await api("me");
  return me;
}
async function go(action) {
  const [a, b] = action.split(":");
  if (a === "close") {
    remember("");
    incoming = null;
    return panel.close();
  }
  if (a === "menu")
    return show(
      "menu",
      "Меню",
      ["services", "price", "gallery", "handwriting", "reviews", "faq"]
        .map(
          (k, i) =>
            '<p><a href="#' +
            k +
            '">' +
            ["Услуги", "Прайс-лист", "Примеры работ", "Собственный почерк", "Отзывы", "Вопросы"][i] +
            "</a></p>",
        )
        .join("") + contact(),
    );
  if (["privacy", "policy", "consent"].includes(a)) return openDocument(a, conf);
  if (a === "docClose") return $("#legal").close();
  if (a === "photoClose") return $("#photo").close();
  if (a === "prevReview" || a === "nextReview") {
    const feed = $("#reviewList");
    if (feed.children.length < 2) return;
    const size = feed.children[1].offsetLeft - feed.children[0].offsetLeft;
    feed.scrollBy({
      left: (a === "nextReview" ? 1 : -1) * size,
      behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth",
    });
    return;
  }
  if (
    a === "forgetSample" &&
    confirm("Убрать образец из профиля и черновика? Копии в оформленных заказах сохранятся.")
  ) {
    await saving;
    await api("sample", { key: null });
    await loadMe();
    return profile();
  }
  if (a === "useSample") {
    draft.sample = me.sample.key;
    draft.sampleName = me.sample.name;
    save();
    return wizard(1);
  }
  if (a === "calc") {
    incoming = null;
    return calculator();
  }
  if (a === "kind" || a === "transfer") {
    incoming = a === "kind" ? { kind: b } : { ...calc };
    return go("order");
  }
  if (["profile", "orders", "order", "payments", "updates"].includes(a)) {
    if (!ready) throw Error("Для входа нужен работающий сервер студии.");
    if (a === "order") {
      conf = await api("config");
      landing();
    }
    await saving.catch(() => {});
    if (!(await loadMe())) return auth(a);
    if (a === "order") return start();
    if (a === "profile") return profile();
    return list(a);
  }
  if (a === "change") {
    forgetLogin();
    return auth(afterLogin);
  }
  if (a === "resend") return requestCode();
  if (a === "new") return newOrder();
  if (a === "resume") {
    incoming = null;
    draft = { ...startData(), ...me.draft };
    if (draft.style !== "std") draft.style = me.hand ? "saved" : "new";
    return wizard(0);
  }
  if (a === "topic" || a === "noTopic" || a === "source") {
    draft.without = a !== "source";
    draft.noTopic = a === "noTopic";
    save();
    return wizard(0);
  }
  if (a === "clearsample") {
    delete draft.sample;
    delete draft.sampleName;
    save();
    return wizard(1);
  }
  if (a === "remove") {
    draft.files.splice(Number(b), 1);
    save();
    return wizard(0);
  }
  if (a === "back") return wizard(step - 1);
  if (a === "next") {
    const invalid = page.querySelector(":invalid");
    if (invalid) {
      page.inert = false;
      invalid.reportValidity();
      return;
    }
    if (!step && !draft.without && !draft.files.length)
      throw Error("Прикрепите текст или выберите «Есть тема» или «Нет темы».");
    if (!step && !draft.without) draft.pages = draft.files.reduce((s, f) => s + f.n, 0);
    if (!step && draft.pages > 1000) throw Error("Лимит заказа — 1000 страниц.");
    if (step === 2) {
      clearTimeout(timer);
      save();
      await saving;
      quote = (await api("quote", payload())).bill;
    }
    if (step === 3) {
      clearTimeout(timer);
      await saving;
      const r = await api("order", { ...payload(), total: quote.total });
      screen = "detail";
      draft = startData();
      await loadMe();
      detail(r.id);
      return say("Заказ создан");
    }
    clearTimeout(timer);
    save();
    return wizard(step + 1);
  }
  if (a === "detail") return detail(Number(b));
  const o = me?.orders.find((v) => v.id === active);
  if (a === "repeat") {
    incoming = {
      ...o.details,
      books: o.details.books || 1,
      pens: o.details.pens || 1,
      sleeve: Number(o.details.sleeve),
      without: !!o.details.topic,
      date: "",
      topic: o.details.topic || "",
      wish: o.details.wish || "",
    };
    return go("order");
  }
  if (a === "copy") {
    const v = b === "total" ? String(o.total) : me.payment.phone;
    try {
      await navigator.clipboard.writeText(v);
      say("Скопировано");
    } catch {
      window.prompt("Скопируйте значение", v);
    }
    return;
  }
  if (a === "cancel" && confirm("Отменить заказ? Если вы уже оплатили, свяжитесь со студией.")) {
    await api("cancel", { id: active, attempt: o.attempt });
    if (await loadMe()) detail(active);
    else panel.close();
  }
  if (
    a === "erase" &&
    confirm(
      "Удалить профиль и заказы? Если есть активные заказы, удаление произойдёт после их закрытия.",
    )
  ) {
    const r = await api("delete", {});
    if (r.delayed) {
      await loadMe();
      profile();
      say("Запрос принят");
    } else reset();
  }
  if (a === "logout") {
    await api("logout", {});
    reset();
  }
}
function reset() {
  forgetLogin();
  clearTimeout(timer);
  me = null;
  incoming = null;
  draft = startData();
  phone = "";
  panel.close();
  page.replaceChildren();
  say("Вы вышли из профиля");
}
function payload() {
  return {
    ...draft,
    topic: draft.without
      ? (draft.noTopic && draft.topic.trim() ? "Подобрать тему по направлению — " : "") + draft.topic
      : "",
    sample: draft.style === "new" ? draft.sample : "",
  };
}
async function busy(fn) {
  if (locked) return;
  locked = true;
  err.textContent = "";
  page.inert = true;
  panel.setAttribute("aria-busy", "true");
  try {
    await fn();
  } catch (e) {
    error(e);
  } finally {
    locked = false;
    page.inert = false;
    panel.removeAttribute("aria-busy");
  }
}
async function upload(el) {
  const role = el.dataset.upload;
  const pos = panel.scrollTop;
  for (const f of el.files) {
    if (f.size > 15 * 1024 * 1024) throw Error("Размер файла превышает 15 МБ.");
    if (["profileSample", "receipt", "sample"].includes(role) && !/\.(jpe?g|png|pdf)$/i.test(f.name))
      throw Error("Прикрепите JPG, PNG или PDF.");
    if (role === "source" && draft.files.length >= 30) throw Error("Можно прикрепить до 30 файлов.");
    const form = new FormData();
    form.append("file", f);
    const m = await api("upload", form);
    if (role === "receipt") {
      const o = me.orders.find((v) => v.id === active);
      await api("receipt", { id: active, attempt: o.attempt, key: m.key });
      await loadMe();
      detail(active);
      return say("Чек отправлен на проверку");
    }
    if (role === "sample" || role === "profileSample") {
      clearTimeout(timer);
      await saving.catch(() => {});
      await api("sample", { key: m.key });
      me.sample = m;
      if (role === "profileSample") {
        await loadMe();
        profile();
        return say("Образец сохранён");
      }
      draft.sample = m.key;
      draft.sampleName = m.name;
    } else draft.files.push({ ...m, manual: !m.n });
    save();
    await saving;
    wizard(step);
    panel.scrollTop = pos;
  }
}
document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-do]");
  if (b) {
    e.preventDefault();
    void busy(() => go(b.dataset.do));
  }
  if (e.target.closest('a[href^="#"]') && panel.open) panel.close();
});
panel.addEventListener("cancel", (e) => {
  if (locked) e.preventDefault();
});
panel.onclose = () => {
  remember("");
  forgetLogin();
  if (screen === "wizard") {
    clearTimeout(timer);
    save();
  }
  screen = "";
  document.body.append($("#toast"));
  Reflect.get(window, "Telegram")?.WebApp?.BackButton?.hide?.();
};
page.addEventListener("input", (e) => {
  const el = e.target,
    k = el.name;
  if (!k || !["calc", "wizard"].includes(screen)) return;
  const obj = screen === "calc" ? calc : draft;
  const v = el.type === "checkbox" ? el.checked : el.type === "number" ? Number(el.value) : el.value;
  if (k.startsWith("manual")) draft.files[Number(k.slice(6))].n = v;
  else obj[k] = v;
  if (screen === "calc") refresh();
  else {
    chapter();
    schedule();
  }
});
page.addEventListener("change", (e) => {
  const el = e.target;
  if (el.dataset.upload) return void busy(() => upload(el));
  if (el.name === "paper" && screen === "calc") calculator();
  if (screen === "wizard" && ["paper", "style", "take"].includes(el.name)) {
    const pos = panel.scrollTop;
    wizard(step);
    panel.scrollTop = pos;
  }
});
page.addEventListener("submit", (e) => {
  e.preventDefault();
  const form = e.target,
    data = Object.fromEntries(new FormData(form));
  void busy(async () => {
    if (form.dataset.form === "code") {
      phone = data.phone;
      await requestCode();
    } else if (form.dataset.form === "verify") {
      await api("auth/verify", { phone, code: data.code });
      forgetLogin();
      await go(afterLogin);
    } else {
      await api("review", { id: active, stars: Number(data.stars), text: data.text });
      await loadMe();
      detail(active);
      say("Спасибо за отзыв!");
    }
  });
});
async function update() {
  if (
    !ready ||
    document.hidden ||
    locked ||
    !["orders", "updates", "payments", "detail", "profile"].includes(screen)
  )
    return;
  const old = me,
    view = screen;
  try {
    const next = await api("me");
    if (!next && view === screen) {
      reset();
      return;
    }
    if (
      !next ||
      view !== screen ||
      locked ||
      old !== me ||
      JSON.stringify(old) === JSON.stringify(next)
    )
      return;
    const pos = panel.scrollTop;
    me = next;
    if (view === "detail") detail(active);
    else if (view === "profile") profile();
    else list(view);
    panel.scrollTop = pos;
    say("Данные обновлены");
  } catch {}
}
setInterval(update, 6000);
function telegram() {
  const tg = Reflect.get(window, "Telegram")?.WebApp;
  if (!tg) return;
  tg.ready();
  tg.expand?.();
  tg.BackButton?.onClick(() =>
    ($("#photo").open ? $("#photo") : $("#legal").open ? $("#legal") : panel).close(),
  );
}
function remember(view) {
  try {
    if (["profile", "detail", "orders", "payments", "updates", "wizard"].includes(view))
      sessionStorage.setItem(
        "studio.view",
        JSON.stringify({ view, id: view === "detail" ? active : 0, step }),
      );
    else sessionStorage.removeItem("studio.view");
  } catch {}
}
async function restoreView() {
  let state;
  try {
    state = JSON.parse(sessionStorage.getItem("studio.view"));
  } catch {}
  if (!state || !ready || panel.open) return;
  if (!(await loadMe())) {
    remember("");
    return;
  }
  if (panel.open) return;
  if (state.view === "profile") profile();
  else if (state.view === "detail") detail(state.id);
  else if (["orders", "payments", "updates"].includes(state.view)) list(state.view);
  else if (state.view === "wizard" && me.draft?.nonce && !conf.paused && !me.deleting) {
    draft = { ...startData(), ...me.draft };
    if (draft.style !== "std") draft.style = me.hand ? "saved" : "new";
    if (state.step === 3) {
      try {
        quote = (await api("quote", payload())).bill;
        return wizard(3);
      } catch {
        state.step = 2;
      }
    }
    wizard([1, 2].includes(state.step) ? state.step : 0);
  }
}
window.addEventListener("pagehide", () => {
  if (screen === "wizard" && me && !locked) {
    clearTimeout(timer);
    void api("draft", draft).catch(() => {});
  }
});
function decorations() {
  const feed = $("#reviewList");
  feed.innerHTML = reviews
    .map(
      (v, i) =>
        `<article><figure><img loading="lazy" src="${esc(v.image)}" alt="${esc(v.alt)}"></figure><div><small>${v.real ? "Отзыв" : "Пример"} · 0${i + 1}</small><h3>${esc(v.title)}</h3><p>«${esc(v.text)}»</p></div></article>`,
    )
    .join("");
  $("#reviewInfo").hidden = reviews.every((v) => v.real);
  const turns = document.querySelectorAll(".turns button");
  const limits = () => {
    turns[0].disabled = feed.scrollLeft < 2;
    turns[1].disabled = feed.scrollLeft + feed.clientWidth >= feed.scrollWidth - 2;
  };
  feed.addEventListener("scroll", limits, { passive: true });
  window.addEventListener("resize", limits);
  limits();
  if ("IntersectionObserver" in window) {
    const watch = new IntersectionObserver(
      (entries) =>
        entries.forEach((e) => {
          if (e.isIntersecting) {
            e.target.classList.add("entered");
            watch.unobserve(e.target);
          }
        }),
      { rootMargin: "50px" },
    );
    document.querySelectorAll("main .block").forEach((e) => watch.observe(e));
  }
  function photo(e) {
    const img = e.target.closest("#examples img,figure img,img.preview");
    if (!img) return;
    const viewer = $("#photo");
    viewer.querySelector("img").src = img.src;
    viewer.querySelector("img").alt = img.alt;
    viewer.showModal();
  }
  document.addEventListener("click", photo);
  document.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && e.target.matches("img")) photo(e);
  });
  const focusImages = () =>
    document.querySelectorAll("#examples img,figure img,img.preview").forEach((el) => {
      el.tabIndex = 0;
      el.setAttribute("role", "button");
      el.title = "Увеличить фото";
    });
  const observer = new MutationObserver(focusImages);
  for (const target of [$("#examples"), page])
    observer.observe(target, { childList: true, subtree: true });
  focusImages();
  $("#photo").addEventListener("close", () => $("#photo img").removeAttribute("src"));
}
decorations();
async function init() {
  landing();
  telegram();
  if ("serviceWorker" in navigator && location.protocol !== "file:")
    navigator.serviceWorker.register("./sw.js").catch(() => {});
  try {
    conf = await api("config");
    ready = true;
    landing();
    restoreLogin();
    if (!screen) await restoreView().catch(error);
  } catch {
    $("#notice").hidden = false;
    $("#notice").textContent = "Предпросмотр. Для входа и заказов откройте сайт через сервер студии.";
  }
}
document.querySelector("script[async]")?.addEventListener("load", telegram, { once: true });
void init();
