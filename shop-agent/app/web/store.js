"use strict";
const $ = (id) => document.getElementById(id);
const paths = {
  mic: "M9 5a3 3 0 0 1 6 0v7a3 3 0 0 1-6 0V5m-4 6v1a7 7 0 0 0 14 0v-1m-7 8v3m-3 0h6",
  preferences:
    "M3 6h4m4 0h10M3 12h10m4 0h4M3 18h4m4 0h10M7 6a2 2 0 1 0 4 0 2 2 0 1 0-4 0m6 6a2 2 0 1 0 4 0 2 2 0 1 0-4 0m-6 6a2 2 0 1 0 4 0 2 2 0 1 0-4 0",
  bag: "M4 8h16l1 13H3L4 8zm4 2V7a4 4 0 0 1 8 0v3",
  plus: "M5 12h14M12 5v14",
  box: "m3 7 9-5 9 5v10l-9 5-9-5V7Zm0 0 9 5 9-5m-9 5v10M8 5l9 5v4",
  help: "M3 13v-1a9 9 0 0 1 18 0v4a5 5 0 0 1-5 5h-4M5 12h2v6H5c-3 0-3-6 0-6Zm14 0h-2v6h2c3 0 3-6 0-6Z",
  lang: "M3 6h12M9 3v3m3 0C10 13 8 15 3 17m3-8c1 3 3 5 6 6m0 6 5-12 5 12m-8-4h6",
  left: "m14 5-7 7 7 7",
  right: "m10 5 7 7-7 7",
  lens: "M17 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0Zm-2 5 6 6",
  send: "M12 20V4m-7 7 7-7 7 7",
  spark:
    "M10 3C9 10 8 11 2 12c6 1 7 2 8 9 1-7 2-8 8-9-6-1-7-2-8-9Zm9-1v6m-3-3h6",
  compare: "M9 4h6M12 4v16M7 20h10M3 7h18M6 7l-4 8h8L6 7Zm12 0-4 8h8l-4-8Z",
  truck:
    "M2 6h13v11H8m-4 0H2V6m13 3h4l3 5v3h-2m-4 0h-1M8 17a2 2 0 1 1-4 0 2 2 0 0 1 4 0Zm12 0a2 2 0 1 1-4 0 2 2 0 0 1 4 0Z",
  back: "M4 10a8 8 0 1 1 1 7M4 4v6h6",
};
let lang = localStorage.lang === "en" ? "en" : "ar",
  token = sessionStorage.customerToken || localStorage.shopToken,
  shop,
  me,
  seq = 0,
  page = 0,
  busy = false,
  timer,
  refreshId = 0;
const tr = (ar, en) => (lang === "ar" ? ar : en);
const memoryStore = () => (me?.customer_linked ? sessionStorage : localStorage);
const icon = (name) =>
  '<svg aria-hidden="true" class="ico" viewBox="0 0 24 24"><path d="' +
  paths[name] +
  '"/></svg>';
const esc = (s) =>
  String(s ?? "").replace(
    /[&<>"']/g,
    (x) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        x
      ],
  );
const money = (n, cur = shop.currency) =>
  "<bdi>" +
  (n / 100).toLocaleString("en-US") +
  " " +
  esc(cur === "EGP" ? tr("ج.م", "EGP") : cur) +
  "</bdi>";
const get = (k) => shop.items.find((x) => x.sku === k);
const label = (node, text) => {
  node.title = text;
  node.setAttribute("aria-label", text);
};
const state = (k) =>
  ({
    confirmed: tr("تم التأكيد", "Confirmed"),
    packing: tr("قيد التجهيز", "Packing"),
    shipped: tr("خرج للشحن", "Shipped"),
    delivered: tr("تم التسليم", "Delivered"),
    cancelled: tr("ملغي", "Cancelled"),
  })[k];
const issue = (code) =>
  ({
    "payment pending": tr(
      "فيه عملية دفع جارية. راجع حالة الدفع قبل تعديل السلة.",
      "A payment is in progress. Check its status before editing your bag.",
    ),
    "payment retry": tr(
      "لسه ما وصلناش رد من بوابة الدفع. أعد المحاولة بنفس البيانات.",
      "No response from the payment service yet. Retry with the same details.",
    ),
    size: tr("اختار ملف أصغر من ٢٫٨ ميجابايت.", "Select a file under 2.8 MB."),
    "media unavailable": tr(
      "تعذّر تحليل الملف. جرّب وصف المنتج في الشات.",
      "We couldn't analyze the file. Try describing the product in chat.",
    ),
    stock: tr(
      "الكمية دي مش متاحة دلوقتي. عدّل السلة.",
      "Not enough stock. Update your bag.",
    ),
    changed: tr(
      "السعر أو السلة اتغيّروا. راجع السلة تاني.",
      "Price or cart changed. Review again.",
    ),
    expired: tr(
      "انتهت صلاحية الملخص. حدّث السلة.",
      "The quote expired. Refresh your bag.",
    ),
    state: tr(
      "الطلب دخل التجهيز. تواصل مع الموظف.",
      "Please contact our team.",
    ),
    ticket: tr(
      "رابط الدخول منتهي أو مستخدم. اطلب رابط جديد من المحادثة.",
      "This link expired. Ask for another in chat.",
    ),
    limit: tr("جرّب تاني بعد دقيقة.", "Please retry in one minute."),
    session: tr(
      "الجلسة انتهت. افتح الصفحة من جديد.",
      "Session expired. Reload the page.",
    ),
  })[code] ||
  tr(
    "تعذّر إتمام العملية. راجع البيانات والاتصال.",
    "Could not complete that. Check your details and connection.",
  );
async function api(path, data) {
  const r = await fetch("/api/" + path, {
    method: data ? "POST" : "GET",
    headers: {
      "Content-Type": "application/json",
      Authorization: "Bearer " + (token || ""),
    },
    body: data ? JSON.stringify(data) : undefined,
  });
  if (!r.ok) {
    let error = await r.json().catch(() => ({}));
    throw new Error(typeof error.detail === "string" ? error.detail : "failed");
  }
  return r.json();
}
function note(text) {
  clearTimeout(timer);
  $("toast").textContent = text;
  $("toast").hidden = false;
  timer = setTimeout(() => ($("toast").hidden = true), 3800);
}
function fail(e) {
  const text = issue(e.message);
  if ($("modal").open && $("error")) $("error").textContent = text;
  else note(text);
}
function browse(flag) {
  document.querySelector("main").classList.toggle("browse", flag);
  $("toChat").setAttribute("aria-pressed", !flag);
  $("toProducts").setAttribute("aria-pressed", flag);
}
function art(p) {
  const a = ["watch", "buds", "dark", "headphones", "light", "box"].includes(
    p.art,
  )
    ? p.art
    : "other";
  const id = { light: "headphones", dark: "buds" }[a] || a;
  return (
    '<button class="art ' +
    a +
    '" data-product="' +
    esc(p.sku) +
    '" aria-label="' +
    esc(p[lang]) +
    '">' +
    (p.image
      ? '<img alt="" referrerpolicy="no-referrer" src="' + esc(p.image) + '">'
      : '<svg aria-hidden="true"><use href="/static/art.svg#' +
        id +
        '"/></svg>') +
    "</button>"
  );
}
function searchText(value) {
  return value
    .toLowerCase()
    .replace(/[أإآ]/g, "ا")
    .replace(/ة/g, "ه")
    .replace(/ى/g, "ي")
    .replace(/[ـً-ْ]/g, "");
}
function grid() {
  const category = $("category");
  const selected = category.value;
  const groups = [
    ...new Set(shop.items.map((p) => p.category).filter(Boolean)),
  ].sort();
  category.hidden = !groups.length;
  const all = tr("كل الأقسام", "All categories");
  category.setAttribute("aria-label", all);
  category.replaceChildren(
    new Option(all, ""),
    ...groups.map((name) => new Option(name, name)),
  );
  if (groups.includes(selected)) category.value = selected;
  const query = searchText($("search").value.trim()).split(/\s+/);
  const items = shop.items.filter((p) => {
    if (category.value && category.value !== p.category) return false;
    const text = searchText([p.ar, p.en, p.sku, p.tags].join(" "));
    return query.every((term) => text.includes(term));
  });
  const max = Math.max(1, Math.ceil(items.length / 4));
  page = Math.min(max - 1, page);
  $("grid").innerHTML =
    items
      .slice(page * 4, page * 4 + 4)
      .map(
        (p) =>
          '<article class="item">' +
          art(p) +
          '<div class="bottom"><button data-product="' +
          esc(p.sku) +
          '"><b>' +
          esc(p[lang]) +
          "</b><small>" +
          (p.stock ? money(p.price) : tr("نفد المخزون", "Sold out")) +
          "</small></button><button " +
          (!p.stock ? "disabled" : "") +
          ' data-add="' +
          esc(p.sku) +
          '" class="plus" aria-label="' +
          tr("أضف ", "Add ") +
          esc(p[lang]) +
          '">' +
          icon("plus") +
          "</button></div></article>",
      )
      .join("") || "<p>" + tr("مفيش نتائج", "No items found") + "</p>";
  $("page").textContent =
    items.length +
    tr(" منتج · ", " items · ") +
    tr(
      "صفحة " + (page + 1) + " من " + max,
      "Page " + (page + 1) + " of " + max,
    );
  $("prev").disabled = !page;
  $("next").disabled = page + 1 >= max;
}
function header() {
  document.documentElement.dir = tr("rtl", "ltr");
  document.documentElement.lang = lang;
  $("brand").textContent = shop.brand[lang];
  $("service").textContent = tr("مساعد التسوّق", "Shopping assistant");
  document.title = shop.brand[lang] + " | " + $("service").textContent;
  $("language").innerHTML = icon("lang") + tr("English", "العربية");
  $("orders").innerHTML = icon("box") + tr("طلباتي", "My orders");
  $("orders").title = me.customer_linked
    ? tr("سجل حسابك", "Your purchase history")
    : "";
  $("toChat").textContent = tr("المحادثة", "Chat");
  $("toProducts").textContent = tr("المنتجات", "Products");
  $("shelf").textContent = tr("تصفّح المنتجات", "Browse products");
  $("next").innerHTML = icon(tr("left", "right"));
  $("prev").innerHTML = icon(tr("right", "left"));
  label($("next"), tr("التالي", "Next"));
  label($("prev"), tr("السابق", "Previous"));
  $("lens").innerHTML = icon("lens");
  $("search").placeholder = tr("ابحث في الكتالوج", "Search the catalog");
  $("input").placeholder = tr(
    "اكتب سؤالك هنا…",
    "Ask me anything about the store…",
  );
  $("privacy").textContent = tr(
    "راجع تفاصيل الطلب قبل التأكيد. ما تبعتش بيانات الدفع هنا.",
    "Review your order before confirming. Never send payment details here.",
  );
  $("prefs").innerHTML = icon("preferences");
  $("record").innerHTML = icon("mic");
  label($("prefs"), tr("تفضيلاتي", "Preferences"));
  $("record").hidden =
    !shop.media.audio || !window.MediaRecorder || !navigator.mediaDevices;
  label($("record"), tr("تسجيل رسالة صوتية", "Record a voice message"));
  $("attach").hidden = !(shop.media.audio || shop.media.image);
  label(
    $("attach"),
    tr("رفع صورة أو ملف صوتي", "Upload a photo or audio file"),
  );
  $("upload").accept = [
    shop.media.audio ? "audio/*" : "",
    shop.media.image ? "image/jpeg,image/png,image/webp" : "",
  ]
    .filter(Boolean)
    .join(",");
  $("sendBtn").innerHTML = icon("send");
  label($("sendBtn"), tr("إرسال", "Send"));
  $("typing").textContent = tr(
    "لحظة، براجع بيانات المتجر…",
    "Checking the store…",
  );
  controls();
  grid();
}
function controls() {
  const n = Object.values(me.cart).reduce((a, b) => a + b, 0);
  $("bag").innerHTML =
    icon("bag") + "<span>" + tr("السلة", "Bag") + "</span><b>" + n + "</b>";
  $("online").textContent = me.human
    ? tr("تم التحويل لفريق الدعم", "Assigned to support")
    : tr("مساعد المتجر متصل", "Assistant online");
  $("handoff").innerHTML = icon("help") + tr("كلّم موظف", "Talk to a person");
  $("handoff").hidden = me.human;
}
const mascot =
  '<svg class="mascot" aria-hidden="true" viewBox="0 0 120 96"><g transform="rotate(-9 57 51)"><path d="M16 35Q16 13 42 13H74Q99 13 99 36V56Q99 77 74 77H54L31 91V76Q16 73 16 55Z" fill="#10493e"/><path d="M34 43c0-9 7-16 16-16h20a16 16 0 0 1 0 32H50a16 16 0 0 1-16-16" fill="#d3f8aa"/><path d="M51 39v8m17-8v8" stroke="#10493e" stroke-width="5" stroke-linecap="round"/></g><path d="M100 1Q103 16 116 17 103 20 100 34 97 20 84 17 97 15 100 1" fill="#f3924e"/><path d="M12 16Q13 23 20 24 13 25 12 32 11 25 4 24 11 23 12 16" fill="#9cca80"/></svg>';
function welcome() {
  const prompts = [
    [
      "spark",
      tr("رشّح لي منتج", "Recommend an item"),
      tr("رشحلي منتجات متاحة", "Show available products"),
    ],
    [
      "compare",
      tr("قارن بين المنتجات", "Compare items"),
      tr("قارن بين المنتجات", "Compare products"),
    ],
    [
      "truck",
      tr("تكلفة الشحن", "Shipping fees"),
      tr("الشحن بكام؟", "What is the shipping cost?"),
    ],
    [
      "back",
      tr("سياسة الاسترجاع", "Return policy"),
      tr("ايه سياسة الاسترجاع؟", "What is your return policy?"),
    ],
  ];
  if (me.customer_linked) {
    prompts[0] = [
      "spark",
      tr("ترشيحات ليك", "For you"),
      tr("رشحلي على ذوقي", "My recommendations"),
    ];
    prompts[1] = [
      "box",
      tr("مشترياتي السابقة", "Past purchases"),
      tr("اشتريت إيه قبل كده؟", "My purchase history"),
    ];
  }
  return (
    '<div class="welcome">' +
    mascot +
    "<h1>" +
    tr("أهلًا، أساعدك تختار إيه؟", "What can I help you find?") +
    "</h1><p>" +
    tr(
      "قولّي بتدور على إيه وميزانيتك كام، أو اسألني عن الشحن ومتابعة طلبك.",
      "Tell me your budget and what you need, or ask about delivery and your orders.",
    ) +
    '</p><div class="shortcuts">' +
    prompts
      .map(
        ([i, name, q]) =>
          '<button data-prompt="' +
          esc(q) +
          '"><i>' +
          icon(i) +
          "</i>" +
          name +
          "</button>",
      )
      .join("") +
    "</div></div>"
  );
}
function renderChat() {
  const last = me.messages.at(-1);
  seq = last?.seq || 0;
  $("thread").innerHTML =
    me.messages
      .map((m) => {
        const d = m.data || {};
        let actions = "";
        if (m === last && !me.human) {
          let buttons = (d.skus || [])
            .map(get)
            .filter(Boolean)
            .map(
              (p) =>
                '<button data-product="' +
                esc(p.sku) +
                '">' +
                esc(p[lang]) +
                "</button>",
            )
            .join("");
          for (const prompt of d.suggestions || [])
            buttons +=
              '<button data-prompt="' +
              esc(prompt) +
              '">' +
              esc(prompt) +
              "</button>";
          if (d.kind === "cart")
            buttons +=
              '<button data-action="bag">' +
              tr("مراجعة السلة", "Review bag") +
              "</button>";
          if (d.kind === "status" || d.show_orders)
            buttons +=
              '<button data-action="orders">' +
              tr("طلباتي", "My orders") +
              "</button>";
          if (d.kind === "unanswered")
            buttons +=
              '<button data-action="handoff">' +
              tr("كلّم موظف", "Talk to a person") +
              "</button>";
          if (buttons) actions = '<div class="actions">' + buttons + "</div>";
        }
        return (
          '<div class="entry ' +
          m.role +
          '">' +
          (["assistant", "staff"].includes(m.role)
            ? '<span class="avatar">' +
              icon(m.role === "staff" ? "help" : "spark") +
              "</span>"
            : "") +
          '<div class="bubble" dir="auto">' +
          esc(m.body) +
          (d.source ? "<small>" + esc(d.source) + "</small>" : "") +
          "</div></div>" +
          actions
        );
      })
      .join("") || welcome();
  $("thread").scrollTop = $("thread").scrollHeight;
  controls();
}
async function sync(full = false) {
  if (busy && !full) return;
  const current = ++refreshId;
  const delta = await api("me?after=" + (full ? 0 : seq));
  if (current !== refreshId) return;
  const changed = full || delta.messages.length;
  if (!full) delta.messages = me.messages.concat(delta.messages).slice(-80);
  me = delta;
  if (changed) renderChat();
  else controls();
}
async function say(text) {
  text = text.trim();
  if (!text || busy) return;
  busy = true;
  refreshId++;
  browse(false);
  $("input").value = "";
  $("sendBtn").disabled = true;
  $("typing").hidden = false;
  const thread = $("thread");
  if (!seq) thread.innerHTML = "";
  thread.insertAdjacentHTML(
    "beforeend",
    '<div class="entry customer"><div class="bubble" dir="auto">' +
      esc(text) +
      "</div></div>",
  );
  thread.scrollTop = thread.scrollHeight;
  const prev = sessionStorage.pending
    ? JSON.parse(sessionStorage.pending)
    : null;
  const data =
    prev?.text === text ? prev : { text, event: crypto.randomUUID() };
  sessionStorage.pending = JSON.stringify(data);
  try {
    me = await api("chat", data);
    sessionStorage.removeItem("pending");
  } catch (e) {
    fail(e);
    $("input").value = text;
  } finally {
    busy = false;
    $("typing").hidden = true;
    $("sendBtn").disabled = false;
    renderChat();
    $("input").focus();
  }
}
function modal(title, body) {
  $("title").textContent = title;
  $("content").innerHTML =
    body + '<div id="error" role="alert" class="error"></div>';
  if (!$("modal").open) $("modal").showModal();
}
function detail(sku) {
  const p = get(sku);
  if (!p) return;
  modal(
    p[lang],
    art(p) +
      "<h2>" +
      money(p.price) +
      "</h2><p>" +
      esc(p["description_" + lang]) +
      (p.category && lang === "ar"
        ? '</p><p lang="en" dir="ltr">' + esc(p.description_en)
        : "") +
      "</p><small>" +
      tr("الكمية المتاحة ", "Stock ") +
      p.stock +
      "</small>" +
      (p.url
        ? '<a class="product-link" rel="noopener noreferrer" target="_blank" href="' +
          esc(p.url) +
          '">' +
          tr("صفحة المنتج", "Product page") +
          "</a>"
        : "") +
      '<button class="primary" data-add="' +
      esc(sku) +
      '" ' +
      (!p.stock ? "disabled" : "") +
      ">" +
      icon("plus") +
      tr("أضف للسلة", "Add to bag") +
      "</button>",
  );
}
async function change(sku, qty, show) {
  if (busy) return;
  busy = true;
  refreshId++;
  try {
    const result = await api("cart", {
      sku,
      qty,
      current: me.quote?.id || null,
    });
    Object.assign(me, result);
    me.reminder = false;
    controls();
    if (show) bag();
    else {
      $("modal").close();
      note(tr("اتضاف للسلة", "Added to bag"));
    }
  } catch (e) {
    await sync(true);
    if (show) bag();
    fail(e);
  } finally {
    busy = false;
  }
}
function summary(q) {
  return (
    '<div class="row"><span>' +
    tr("المنتجات", "Subtotal") +
    '</span><div class="fill"></div>' +
    money(q.subtotal, q.currency) +
    (q.discount
      ? '</div><div class="row"><span>' +
        tr("الخصم", "Discount") +
        '</span><div class="fill"></div>−' +
        money(q.discount, q.currency)
      : "") +
    '</div><div class="row"><span>' +
    tr("الشحن", "Shipping") +
    (q.zone ? " · " + esc(q.zone) : "") +
    '</span><div class="fill"></div>' +
    money(q.fee, q.currency) +
    '</div><div class="row total">' +
    tr("الإجمالي", "Total") +
    '<div class="fill"></div>' +
    money(q.total, q.currency) +
    "</div>"
  );
}
function bag() {
  const q = me.quote;
  if (!q) {
    modal(
      tr("سلّتك", "Your bag"),
      "<p>" +
        tr("لسه ما اخترتش أي منتجات.", "Your bag is empty.") +
        '</p><button class="primary" data-action="browse">' +
        tr("تصفح المنتجات", "Browse products") +
        "</button>",
    );
    return;
  }
  const lines = q.lines
    .map(
      (l) =>
        '<div class="row"><b>' +
        esc(l[lang]) +
        '</b><div class="fill"></div>' +
        money(l.price * l.qty) +
        '<button class="mini" data-key="' +
        esc(l.sku) +
        '" data-qty="' +
        (l.qty - 1) +
        '">−</button>' +
        l.qty +
        '<button class="mini" data-key="' +
        esc(l.sku) +
        '" data-qty="' +
        (l.qty + 1) +
        '">+</button></div>',
    )
    .join("");
  modal(
    tr("مراجعة السلة", "Review bag"),
    lines +
      (Object.keys(shop.zones).length
        ? "<label>" +
          tr("منطقة التوصيل", "Delivery area") +
          '<select id="zone"><option value="" disabled ' +
          (q.zone ? "" : "selected") +
          ">" +
          tr("اختار المنطقة", "Choose an area") +
          "</option>" +
          Object.keys(shop.zones)
            .map(
              (z) =>
                "<option " +
                (z === q.zone ? "selected" : "") +
                ">" +
                esc(z) +
                "</option>",
            )
            .join("") +
          "</select></label>"
        : "") +
      summary(q) +
      (shop.carrier
        ? '<button class="line" data-action="rate">' +
          (q.rate
            ? tr("تحديث سعر شركة الشحن", "Refresh carrier rate")
            : tr(
                "التكلفة تقديرية · احسب مع شركة الشحن",
                "Estimate only · Get carrier rate",
              )) +
          "</button>"
        : "") +
      '<button class="line" data-action="remind">' +
      (me.reminder
        ? tr("إلغاء تذكير السلة", "Cancel reminder")
        : tr(
            "فكّرني هنا مرة واحدة بعد " + me.reminder_minutes + " دقيقة",
            "Remind me here once in " + me.reminder_minutes + " min",
          )) +
      "</button>" +
      "<small>" +
      tr(
        "الدفع عند الاستلام · التوفر بيتراجع قبل التأكيد.",
        "Cash on delivery · Availability checked at confirmation.",
      ) +
      '</small><button class="primary" data-action="checkout" ' +
      ((Object.keys(shop.zones).length && !q.zone) || (shop.carrier && !q.rate)
        ? "disabled"
        : "") +
      ">" +
      tr("بيانات التوصيل", "Delivery details") +
      '</button><div class="row"><button class="line" data-key="' +
      esc(q.lines[0].sku) +
      '" data-qty="' +
      q.lines[0].qty +
      '">' +
      tr("تحديث السعر", "Refresh quote") +
      '</button><button class="warn" data-key="" data-qty="0">' +
      tr("تفريغ السلة", "Clear bag") +
      "</button></div>",
  );
}
function checkout() {
  const q = me.quote;
  if (!q) return bag();
  modal(
    tr("تأكيد الطلب", "Confirm order"),
    '<form class="stack" id="address"><div class="notice">' +
      q.lines.map((l) => esc(l[lang]) + " × " + l.qty).join(" · ") +
      "</div><label>" +
      tr("الاسم", "Name") +
      '<input name="name" required minlength="2" maxlength="80" autocomplete="name"></label><label>' +
      tr("رقم الموبايل", "Phone number") +
      '<input name="phone" type="tel" required pattern="[+]?[0-9]{8,15}" autocomplete="tel" placeholder="01xxxxxxxxx"></label><label>' +
      tr("عنوان التوصيل بالتفصيل", "Full delivery address") +
      '<textarea name="address" minlength="6" maxlength="300" required autocomplete="street-address"></textarea></label>' +
      summary(q) +
      '<button class="primary" type="submit">' +
      tr("تأكيد الطلب والدفع عند الاستلام", "Confirm · Pay on delivery") +
      "</button>" +
      (shop.hosted_payment
        ? '<button class="line" type="submit" value="hosted">' +
          tr(
            "احجز الكمية وانتقل للدفع الإلكتروني",
            "Reserve stock and pay online",
          ) +
          "</button>"
        : "") +
      '<button type="button" data-action="bag">' +
      tr("تعديل السلة", "Edit bag") +
      "</button></form>",
  );
  $("address").onsubmit = async (e) => {
    e.preventDefault();
    const btn = e.submitter;
    const submits = [...e.target.querySelectorAll("button[type=submit]")];
    submits.forEach((b) => (b.disabled = true));
    const hosted = btn.value === "hosted";
    try {
      const order = await api(hosted ? "payments" : "orders", {
        ...Object.fromEntries(new FormData(e.target)),
        quote: q.id,
        confirmed: true,
      });
      if (hosted) {
        location.assign(order.url);
        return;
      }
      modal(
        tr("اتسجّل طلبك", "Order confirmed"),
        "<h2>" +
          esc(order.number) +
          "</h2><p>" +
          tr(
            "تابع حالته من طلباتي في نفس المتصفح.",
            "Track it from My orders in this browser.",
          ) +
          '</p><button class="primary" data-action="orders">' +
          tr("متابعة الطلب", "View my orders") +
          "</button>",
      );
      await refresh();
    } catch (err) {
      fail(err);
      submits.forEach((b) => (b.disabled = false));
    }
  };
}
async function refresh() {
  shop = await api("catalog");
  grid();
  await sync(true);
}
async function myOrders() {
  await sync(true);
  const requests = await api("exchanges");
  const returns = await api("returns");
  const payment = shop.hosted_payment ? await api("payment-status") : {};
  const purchases = me.customer_linked ? (await api("purchases")).orders : [];
  modal(
    tr("طلباتي", "My orders"),
    me.orders
      .map(
        (o) =>
          '<article class="stack line"><div class="row"><b>' +
          esc(o.number) +
          '</b><div class="fill"></div>' +
          state(o.state) +
          "</div><small>" +
          new Date(o.created * 1000).toLocaleString(tr("ar-EG", "en-GB")) +
          "</small>" +
          o.quote.lines.map((l) => esc(l[lang]) + " × " + l.qty).join(" · ") +
          summary(o.quote) +
          (o.tracking
            ? '<p dir="auto">' + esc(o.carrier + " · " + o.tracking) + "</p>"
            : "") +
          (o.tracking && shop.carrier
            ? '<button class="line" data-track="' +
              esc(o.number) +
              '">' +
              tr("تحديث من شركة الشحن", "Refresh carrier tracking") +
              "</button>"
            : "") +
          (o.quote.paid
            ? "<b>" + tr("مدفوع إلكترونيًا", "Paid online") + "</b>"
            : "") +
          (o.state === "delivered"
            ? o.quote.lines
                .map((l) => {
                  const refund = returns.find(
                    (r) => r.number === o.number && r.sku === l.sku,
                  );
                  if (refund)
                    return (
                      "<p>" +
                      esc(l[lang]) +
                      " · " +
                      tr("استرجاع", "Return") +
                      " · " +
                      returnLabel(refund.state) +
                      " · " +
                      money(refund.amount, o.quote.currency) +
                      "<br>" +
                      esc(refund.reply) +
                      "</p>"
                    );
                  const entry = requests.find(
                    (r) => r.number === o.number && r.sku === l.sku,
                  );
                  const status = entry
                    ? {
                        open: tr("قيد المراجعة", "Under review"),
                        approved: tr("مقبول", "Approved"),
                        declined: tr("مرفوض", "Declined"),
                      }[entry.state]
                    : "";
                  return (
                    (entry
                      ? "<span>" +
                        esc(l[lang]) +
                        " · " +
                        status +
                        " " +
                        esc(entry.reply) +
                        "</span>"
                      : "") +
                    (!entry || entry.state === "declined"
                      ? '<button class="line" data-return="' +
                        esc(o.number) +
                        '" data-sku="' +
                        esc(l.sku) +
                        '" data-max="' +
                        l.qty +
                        '">' +
                        tr("طلب استرجاع", "Request return") +
                        " · " +
                        esc(l[lang]) +
                        "</button>"
                      : "") +
                    (entry?.state === "open"
                      ? ""
                      : '<button class="line" data-exchange="' +
                        esc(o.number) +
                        '" data-sku="' +
                        esc(l.sku) +
                        '">' +
                        (entry
                          ? tr("إعادة فتح الطلب", "Reopen request")
                          : tr("طلب استبدال", "Request exchange")) +
                        " · " +
                        esc(l[lang]) +
                        "</button>")
                  );
                })
                .join("")
            : "") +
          (o.state === "confirmed" && !o.quote.paid
            ? '<button class="warn" data-cancel="' +
              esc(o.number) +
              '">' +
              tr("إلغاء الطلب", "Cancel order") +
              "</button>"
            : "") +
          "</article>",
      )
      .join("") ||
      (me.customer_linked
        ? ""
        : "<p>" +
          tr("مفيش طلبات في الجلسة دي.", "No orders in this session.") +
          "</p>"),
  );
  if (me.customer_linked) {
    $("content").insertAdjacentHTML(
      "beforeend",
      "<h3>" +
        tr("سجل الشراء", "Purchase history") +
        "</h3>" +
        (purchases
          .map(
            (order) =>
              '<article class="stack line"><bdi>' +
              esc(order.date) +
              "</bdi>" +
              order.lines
                .map(
                  (line) =>
                    '<div dir="auto">' +
                    esc(line[lang]) +
                    " × " +
                    line.qty +
                    " · " +
                    money(line.price * line.qty, order.currency) +
                    "</div>",
                )
                .join("") +
              "</article>",
          )
          .join("") ||
          "<p>" +
            tr("لسه مفيش مشتريات مسجّلة.", "No recorded purchases yet.") +
            "</p>") +
        '<button class="primary" data-action="personal">' +
        tr("رشحلي على ذوقي", "Recommend something for me") +
        "</button>",
    );
  }
  $("content").insertAdjacentHTML(
    "beforeend",
    (payment.state ? paymentCard(payment) : "") +
      '<button data-action="logout" class="line">' +
      tr("إنهاء الجلسة على الجهاز", "Sign out on this device") +
      "</button>",
  );
}
$("category").onchange = $("search").oninput = () => {
  page = 0;
  grid();
};
$("prev").onclick = () => {
  page--;
  grid();
};
$("next").onclick = () => {
  page++;
  grid();
};
$("close").onclick = () => $("modal").close();
$("toProducts").onclick = () => browse(true);
$("toChat").onclick = () => browse(false);
$("language").onclick = () => {
  lang = tr("en", "ar");
  localStorage.lang = lang;
  header();
  renderChat();
};
$("handoff").onclick = () => say(tr("عايز أكلم موظف", "Talk to a person"));
$("bag").onclick = bag;
$("orders").onclick = () => myOrders().catch(fail);
$("send").onsubmit = (e) => {
  e.preventDefault();
  say($("input").value);
};
document.addEventListener("click", async (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  const d = b.dataset;
  try {
    if (d.return) returnForm(d.return, d.sku, d.max);
    if (d.track) {
      b.disabled = true;
      try {
        const result = await api("orders/" + d.track + "/tracking");
        b.textContent = state(result.state) + " · " + result.event;
      } finally {
        b.disabled = false;
      }
    }
    if (d.action === "remind") {
      me.reminder = (
        await api("reminder", { enabled: !me.reminder })
      ).scheduled;
      bag();
    }
    if (d.action === "rate") {
      b.disabled = true;
      try {
        me.quote = await api("shipping/rate", {});
        bag();
      } finally {
        b.disabled = false;
      }
    }
    if (d.exchange) exchangeForm(d.exchange, d.sku);
    if (d.prompt) await say(d.prompt);
    if (d.product) detail(d.product);
    if (d.add) await change(d.add, (me.cart[d.add] || 0) + 1, false);
    if (d.qty != null) await change(d.key, +d.qty, true);
    if (
      d.action === "logout" &&
      confirm(
        tr(
          "بعد الخروج مش هتقدر تتابع طلبات الجلسة من المتصفح ده. متأكد؟",
          "You will lose access to this session’s orders. Sign out?",
        ),
      )
    ) {
      await api("logout", {});
      if (me.customer_linked) sessionStorage.removeItem("customerToken");
      else localStorage.removeItem("shopToken");
      memoryStore().removeItem("shopMemory");
      sessionStorage.removeItem("pending");
      location.reload();
      return;
    }
    if (d.action === "browse") {
      $("modal").close();
      browse(true);
    }
    if (d.action === "bag") bag();
    if (d.action === "orders") await myOrders();
    if (d.action === "personal") {
      $("modal").close();
      await say(tr("رشحلي على ذوقي", "My recommendations"));
    }
    if (d.action === "checkout") checkout();
    if (d.action === "handoff") $("handoff").click();
    if (d.cancel)
      modal(
        tr("تأكيد الإلغاء", "Cancel order?"),
        "<p>" +
          esc(d.cancel) +
          '</p><button class="warn line" data-confirm="' +
          esc(d.cancel) +
          '">' +
          tr("نعم، الغي الطلب", "Yes, cancel this order") +
          '</button><button data-action="orders">' +
          tr("رجوع", "Back") +
          "</button>",
      );
    if (d.confirm) {
      await api("orders/" + d.confirm + "/cancel", {});
      await refresh();
      await myOrders();
    }
  } catch (e) {
    fail(e);
  }
});
async function init() {
  const ticket = new URLSearchParams(location.hash.slice(1)).get("ticket");
  if (ticket) history.replaceState(null, "", location.pathname);
  shop = await api("catalog");
  if (token && !ticket) {
    try {
      me = await api("me");
    } catch (e) {
      if (!["session", "token"].includes(e.message)) throw e;
      sessionStorage.removeItem("customerToken");
      token = null;
    }
  }
  if (!token || ticket) {
    token = (await api("session", { lang, ticket: ticket || "" })).token;
    me = await api("me");
    sessionStorage.removeItem("customerToken");
    sessionStorage.removeItem("shopMemory");
    sessionStorage.removeItem("pending");
    if (me.customer_linked) sessionStorage.customerToken = token;
    else localStorage.shopToken = token;
  }
  if (!ticket && memoryStore().shopMemory && !me.preferences) {
    try {
      me.preferences = (
        await api("preferences", {
          action: "restore",
          token: memoryStore().shopMemory,
        })
      ).profile;
    } catch (err) {
      if (err.message === "profile expired")
        memoryStore().removeItem("shopMemory");
    }
  }
  header();
  renderChat();
  setInterval(() => {
    if (!document.hidden && !busy) sync().catch(() => {});
  }, 4500);
}
init().catch((e) => {
  $("thread").textContent = issue(e.message);
});

document.addEventListener("change", async (e) => {
  if (e.target.id !== "zone") return;
  e.target.disabled = true;
  try {
    me.quote = (await api("zone", { name: e.target.value })).quote;
    me.reminder = false;
    bag();
  } catch (err) {
    e.target.disabled = false;
    fail(err);
  }
});
function encodeFile(file) {
  if (!file || file.size > 2800000) throw new Error("size");
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onerror = () => reject(new Error("file"));
    reader.onload = () => resolve(reader.result.split(",")[1]);
    reader.readAsDataURL(file);
  });
}
$("attach").onclick = () => $("upload").click();
$("upload").onchange = async (e) => {
  const file = e.target.files[0];
  e.target.value = "";
  if (file) await previewUpload(file);
};
async function previewUpload(file) {
  const offline = file.type.startsWith("audio")
    ? shop.media.local_audio
    : shop.media.local_image;
  if (
    !file ||
    !confirm(
      offline
        ? tr(
            "هنحلل الملف على خادم المتجر. راجع النتيجة قبل الإرسال. موافق؟",
            "Analyze this file on the store server? Review the result before sending.",
          )
        : tr(
            "هنبعت الملف لمزوّد تحليل الوسائط. تجنّب أي بيانات شخصية. موافق؟",
            "Send this file to the media provider? Avoid personal information.",
          ),
    )
  )
    return;
  $("attach").disabled = true;
  try {
    const kind = file.type.startsWith("audio") ? "audio" : "image";
    const preview = await api("media/preview", {
      kind,
      lang,
      data: await encodeFile(file),
      consent: true,
    });
    modal(
      tr("راجع اللي فهمته", "Review your message"),
      '<form class="stack" id="reviewMedia"><textarea dir="auto" required maxlength="400">' +
        esc(preview.text) +
        "</textarea><small>" +
        (preview.skus.length
          ? tr("اختيارات محتملة", "Possible matches")
          : tr(
              "ما لقيتش تطابق واضح. اكتب وصف المنتج.",
              "No clear match. Describe the product.",
            )) +
        '</small><div class="actions">' +
        preview.skus
          .map(get)
          .filter(Boolean)
          .map(
            (p) =>
              '<button type="button" data-product="' +
              esc(p.sku) +
              '">' +
              esc(p[lang]) +
              "</button>",
          )
          .join("") +
        '</div><button class="primary">' +
        tr("إرسال النص بعد المراجعة", "Send reviewed message") +
        "</button></form>",
    );
    $("reviewMedia").onsubmit = (e) => {
      e.preventDefault();
      const reviewed = e.target.querySelector("textarea").value;
      $("modal").close();
      say(reviewed);
    };
  } catch (err) {
    fail(err);
  } finally {
    $("attach").disabled = false;
  }
}
function exchangeForm(number, sku) {
  modal(
    tr("طلب استبدال", "Request exchange"),
    '<form class="stack" id="exchange"><b>' +
      esc(number) +
      " · " +
      esc(sku) +
      "</b><label>" +
      tr("سبب الاستبدال", "Reason") +
      '<textarea name="reason" minlength="3" maxlength="500" required></textarea></label><label>' +
      tr("صورة للموظف فقط، اختيارية", "Optional photo for staff") +
      '<input type="file" accept="image/jpeg,image/png,image/webp"></label><button class="primary">' +
      tr("إرسال للمراجعة", "Submit for review") +
      "</button></form>",
  );
  $("exchange").onsubmit = async (e) => {
    e.preventDefault();
    const btn = e.submitter;
    btn.disabled = true;
    try {
      const file = e.target.querySelector("input").files[0];
      await api("orders/" + number + "/exchange", {
        sku,
        reason: e.target.reason.value,
        photo: file ? await encodeFile(file) : "",
      });
      await myOrders();
    } catch (err) {
      fail(err);
      btn.disabled = false;
    }
  };
}

function returnLabel(state) {
  const labels = {
    open: ["قيد المراجعة", "Under review"],
    authorized: ["مسموح بالإرجاع", "Return authorized"],
    received: ["استلمنا المنتج", "Item received"],
    refund_pending: ["بانتظار رد المبلغ", "Refund pending"],
    refunded: ["تم رد المبلغ", "Refund recorded"],
    declined: ["مرفوض", "Declined"],
  };
  return tr(...labels[state]);
}
function paymentCard(p) {
  const labels = {
    pending: ["في انتظار الدفع", "Payment pending"],
    opening: ["جاري تجهيز الدفع", "Opening payment"],
    paid: ["تم التحصيل", "Paid"],
    failed: ["الدفع فشل", "Payment failed"],
    expired: ["انتهت المهلة", "Expired"],
    review: ["للمراجعة مع الفريق", "Needs review"],
  };
  return (
    '<div class="notice">' +
    tr("آخر عملية دفع", "Last payment") +
    " · " +
    tr(...labels[p.state]) +
    " · " +
    money(p.amount, p.currency) +
    (p.url
      ? '<br><a href="' +
        esc(p.url) +
        '" rel="noreferrer">' +
        tr("استكمال الدفع", "Resume payment") +
        "</a>"
      : "") +
    "</div>"
  );
}
function returnForm(number, sku, max) {
  modal(
    tr("طلب استرجاع", "Request a return"),
    '<form class="stack" id="newReturn"><b>' +
      esc(number) +
      " · " +
      esc(sku) +
      "</b><label>" +
      tr("عدد القطع", "Quantity") +
      '<input type="number" name="qty" min="1" max="' +
      Number(max) +
      '" value="1" required></label><label>' +
      tr("سبب الاسترجاع", "Reason") +
      '<textarea name="reason" minlength="3" maxlength="500" required></textarea></label><label><input type="checkbox" name="unused"> ' +
      tr(
        "المنتج بحالته الأصلية ومعاه كل الملحقات",
        "Original condition with all accessories",
      ) +
      "</label><small>" +
      tr(
        "قبول الإرجاع بيسمح بتسليم المنتج للفحص. رد المبلغ خطوة منفصلة.",
        "Approval allows you to send it for inspection. Refund follows separately.",
      ) +
      '</small><button class="primary">' +
      tr("قدّم الطلب", "Submit request") +
      "</button></form>",
  );
  $("newReturn").onsubmit = async (e) => {
    e.preventDefault();
    const form = e.target;
    e.submitter.disabled = true;
    try {
      await api("orders/" + number + "/returns", {
        sku,
        qty: +form.qty.value,
        reason: form.reason.value,
        unused: form.unused.checked,
      });
      await myOrders();
    } catch (err) {
      fail(err);
      e.submitter.disabled = false;
    }
  };
}
$("prefs").onclick = () => {
  const p = me.preferences;
  modal(
    tr("تفضيلاتي", "My preferences"),
    '<form id="preferences" class="stack"><p>' +
      tr(
        "اختياري. نحفظ المقاس والاهتمامات في المتجر لمدة ٩٠ يوم ونفتكرهم على المتصفح ده. ما تستخدمهاش على جهاز مشترك.",
        "Optional. Save size and interests for 90 days on this browser. Avoid shared devices.",
      ) +
      "</p><label>" +
      tr("المقاس", "Size") +
      '<input name="size" maxlength="40" value="' +
      esc(p?.size || "") +
      '"></label><label>' +
      tr("الاهتمامات", "Interests") +
      '<input name="interests" maxlength="180" value="' +
      esc(p?.interests || "") +
      '"></label><button class="primary">' +
      tr("موافق على حفظ تفضيلاتي", "Save my preferences") +
      "</button></form>" +
      (p
        ? '<button class="line" id="usePreferences">' +
          tr("رشّح على ذوقي", "Personalize recommendations") +
          '</button><button class="warn" id="forget">' +
          tr("امسح تفضيلاتي", "Delete preferences") +
          "</button>"
        : ""),
  );
  $("preferences").onsubmit = async (e) => {
    e.preventDefault();
    try {
      const r = await api("preferences", {
        action: "save",
        consent: true,
        ...Object.fromEntries(new FormData(e.target)),
      });
      memoryStore().shopMemory = r.token;
      me.preferences = r.profile;
      $("modal").close();
      note(tr("حفظنا تفضيلاتك", "Preferences saved"));
    } catch (err) {
      fail(err);
    }
  };
  if ($("usePreferences"))
    $("usePreferences").onclick = () => {
      $("modal").close();
      say(tr("رشحلي على ذوقي", "My recommendations"));
    };
  if ($("forget"))
    $("forget").onclick = async () => {
      try {
        await api("preferences", { action: "forget" });
        memoryStore().removeItem("shopMemory");
        me.preferences = null;
        $("modal").close();
        note(tr("اتمسحت تفضيلاتك", "Preferences removed"));
      } catch (err) {
        fail(err);
      }
    };
};
let recorder;
$("record").onclick = async () => {
  const button = $("record");
  if (recorder?.state === "recording") {
    recorder.stop();
    return;
  }
  let stream;
  try {
    button.disabled = true;
    stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    const chunks = [];
    const rec = new MediaRecorder(stream);
    recorder = rec;
    rec.ondataavailable = (e) => chunks.push(e.data);
    const timeout = setTimeout(() => {
      if (rec.state === "recording") rec.stop();
    }, 28000);
    rec.onstop = async () => {
      clearTimeout(timeout);
      stream.getTracks().forEach((track) => track.stop());
      button.innerHTML = icon("mic");
      button.classList.remove("recording");
      label(button, tr("تسجيل رسالة صوتية", "Record a voice message"));
      await previewUpload(new Blob(chunks, { type: rec.mimeType }));
    };
    rec.start();
    button.textContent = "■";
    button.classList.add("recording");
    label(button, tr("إيقاف التسجيل", "Stop recording"));
  } catch (err) {
    stream?.getTracks().forEach((track) => track.stop());
    note(
      tr(
        "تعذّر تسجيل الصوت. ممكن ترفع ملف.",
        "Cannot record. Try uploading a file.",
      ),
    );
  } finally {
    button.disabled = false;
  }
};
