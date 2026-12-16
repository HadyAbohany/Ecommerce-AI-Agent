"use strict";
const $ = (id) => document.getElementById(id);
const esc = (s) =>
  String(s ?? "").replace(
    /[&<>"']/g,
    (x) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        x
      ],
  );
let key = sessionStorage.ops || "",
  tab = location.hash === "#customers" ? "customers" : "summary",
  data,
  active,
  inventory,
  timer;
const price = (n, c = data.currency) =>
  "<bdi>" + (n / 100).toLocaleString("en-US") + " " + esc(c) + "</bdi>";
const fmt = (t) =>
  new Date(t * 1000).toLocaleString("ar-EG", {
    day: "numeric",
    month: "short",
    hour: "numeric",
    minute: "numeric",
  });
const names = {
  confirmed: "تم التأكيد",
  packing: "قيد التجهيز",
  shipped: "خرج للشحن",
  delivered: "تم التسليم",
  cancelled: "ملغي",
};
const channel = { web: "الموقع", whatsapp: "واتساب", instagram: "إنستجرام" };
const roles = {
  staff: "الموظف",
  store: "المتجر",
  assistant: "المساعد",
  customer: "العميل",
};
const tag = (s, hot) =>
  '<span class="tag ' + (hot ? "hot" : "") + '">' + esc(s) + "</span>";
const card = (title, body) =>
  '<section class="card"><h3>' + esc(title) + "</h3>" + body + "</section>";
const none = '<p class="note">مفيش سجلات لسه.</p>';
function toast(t) {
  clearTimeout(timer);
  $("toast").textContent = t;
  $("toast").hidden = false;
  timer = setTimeout(() => ($("toast").hidden = true), 4500);
}
function logout() {
  sessionStorage.removeItem("ops");
  key = "";
  $("login").hidden = false;
  $("desk").hidden = true;
  $("logout").hidden = true;
  $("view").replaceChildren();
}
async function api(path = "", payload) {
  const r = await fetch("/api/ops" + path, {
    headers: {
      Authorization: "Bearer " + key,
      "Content-Type": "application/json",
    },
    method: payload ? "POST" : "GET",
    body: payload ? JSON.stringify(payload) : undefined,
  });
  if (!r.ok) {
    if ([401, 403].includes(r.status)) {
      logout();
      throw new Error("مفتاح التشغيل غير صحيح");
    }
    const detail = (await r.json()).detail;
    throw new Error(
      r.status === 409
        ? "راجع حالة الطلب أو توقيت المحادثة أو حدّث بيانات الاستيراد."
        : typeof detail === "string"
          ? detail
          : "راجع البيانات المطلوبة",
    );
  }
  return r.json();
}
const fail = (e) => toast(e.message);
function summary() {
  const m = data.metrics;
  const kpis = [
    ["محادثات العملاء", m.chats, m.messages + " رسالة بكل الأدوار"],
    ["طلبات جديدة", m.received, m.cancelled + " طلب ملغي"],
    [
      "قيمة الطلبات المسلّمة",
      price(m.delivered),
      m.completed + " طلب شامل الشحن",
    ],
    ["تحويلات لموظف", m.human, m.unknown + " سؤال بدون إجابة"],
  ];
  const pending = data.sessions.filter((s) => s.human);
  const popular = m.popular
    .map(
      ([sku, n]) =>
        '<div class="feed"><b>' +
        esc(inventory.items.find((p) => p.sku === sku)?.ar || sku) +
        '</b><div class="fill"></div>' +
        n +
        " مرة</div>",
    )
    .join("");
  return (
    '<div class="flow"><h2>آخر ٣٠ يوم</h2><div class="fill"></div>' +
    tag(data.ai ? data.ai + " مهيّأ" : "فهم محلي") +
    data.channels.map((ch) => tag(channel[ch])).join("") +
    '</div><div class="kpis">' +
    kpis
      .map(
        ([a, b, c]) =>
          '<article class="card kpi"><small>' +
          a +
          "</small><b>" +
          b +
          "</b><small>" +
          c +
          "</small></article>",
      )
      .join("") +
    '</div><div class="split">' +
    card(
      "محادثات مع الفريق الآن",
      pending
        .slice(0, 6)
        .map(
          (s) =>
            '<div class="feed"><b>' +
            channel[s.channel] +
            "</b>" +
            esc(s.last?.slice(0, 50)) +
            '<div class="fill"></div><button class="line" data-chat="' +
            s.id +
            '">فتح</button></div>',
        )
        .join("") || '<p class="notice">كل المحادثات تحت متابعة المساعد.</p>',
    ) +
    card(
      "الأكثر ظهورًا في ردود المساعد",
      popular ||
        '<p class="note">هتظهر هنا المنتجات بعد أول ترشيحات في الشات.</p>',
    ) +
    "</div>" +
    card(
      "أحدث الطلبات",
      data.orders
        .slice(0, 4)
        .map(
          (o) =>
            '<div class="feed"><b>' +
            esc(o.number) +
            "</b>" +
            tag(names[o.state]) +
            '<div class="fill"></div>' +
            price(o.quote.total, o.quote.currency) +
            '<button data-order="' +
            o.number +
            '" class="line">تفاصيل</button></div>',
        )
        .join("") || none,
    )
  );
}
async function inbox() {
  const list = data.sessions;
  if (!list.length) return card("صندوق المحادثات", none);
  const s = list.find((s) => s.id === active) || list[0];
  active = s.id;
  const history = await api("/chat/" + s.id);
  const menu = list
    .map(
      (x) =>
        '<button data-chat="' +
        x.id +
        '" class="' +
        (x.id === s.id ? "active" : "") +
        '">' +
        channel[x.channel] +
        " · " +
        (x.human ? "مع الفريق" : "المساعد") +
        "<span>" +
        esc(x.last) +
        "</span><small>" +
        fmt(x.last_in) +
        "</small></button>",
    )
    .join("");
  return (
    '<div class="split queue"><div class="list">' +
    menu +
    '</div><section class="card stack"><div class="flow">' +
    tag(channel[s.channel]) +
    tag(s.human ? "المساعد متوقف" : "المساعد متصل", s.human) +
    '<div class="fill"></div><button class="line" data-task="' +
    (s.human ? "resume" : "claim") +
    '">' +
    (s.human ? "إرجاع للمساعد" : "استلم المحادثة") +
    '</button></div><div class="stream" id="stream">' +
    history
      .map(
        (m) =>
          '<p class="' +
          m.role +
          '"><small>' +
          roles[m.role] +
          " · " +
          fmt(m.created) +
          '</small><span dir="auto">' +
          esc(m.body) +
          "</span>" +
          (m.role === "assistant"
            ? brief(m.data.brief) +
              '<small dir="ltr">' +
              esc(
                [
                  m.data.stage,
                  m.data.reason,

                  ...new Set([
                    ...(m.data.tools || []),
                    ...(m.data.actions || []),
                  ]),
                ]
                  .filter(Boolean)
                  .join(" · "),
              ) +
              "</small><small>" +
              esc(
                m.review
                  ? (m.review.correct ? "صحيح" : "يحتاج تصحيح") +
                      " " +
                      m.review.reason
                  : "",
              ) +
              '</small><button data-rate="' +
              m.seq +
              '">تقييم الرد</button>'
            : "") +
          "</p>",
      )
      .join("") +
    '</div><form id="reply" class="flow"><input name="text" maxlength="900" placeholder="الرد يوقف المساعد لحد ما ترجّعه" required autocomplete="off"><button class="primary">إرسال الرد</button></form></section></div>'
  );
}
function orders() {
  const list = data.orders;
  if (!list.length) return card("الطلبات", none);
  const o = list.find((o) => o.number === active) || list[0];
  active = o.number;
  const next = {
    confirmed: "packing",
    packing: "shipped",
    shipped: "delivered",
  }[o.state];
  let form = "";
  if (next)
    form =
      '<form class="stack" id="stage">' +
      (next === "shipped"
        ? '<div class="flow"><input name="carrier" placeholder="شركة الشحن" maxlength="70" required><input name="tracking" placeholder="رقم التتبع" maxlength="100" required></div>'
        : "") +
      '<button class="primary" value="' +
      next +
      '">' +
      {
        packing: "بدء التجهيز",
        shipped: "تأكيد الشحن",
        delivered: "تأكيد التسليم",
      }[next] +
      "</button></form>";
  const menu = list
    .map(
      (x) =>
        '<button data-order="' +
        x.number +
        '" class="' +
        (x.number === active ? "active" : "") +
        '">' +
        x.number +
        " · " +
        names[x.state] +
        "<span>" +
        esc(x.delivery.name) +
        " · " +
        price(x.quote.total, x.quote.currency) +
        "</span><small>" +
        fmt(x.created) +
        "</small></button>",
    )
    .join("");
  return (
    '<div class="split queue"><div class="list">' +
    menu +
    '</div><section class="card stack"><div class="flow"><h2>' +
    o.number +
    "</h2>" +
    tag(names[o.state]) +
    "</div><p>" +
    esc(o.delivery.name) +
    " · <bdi>" +
    esc(o.delivery.phone) +
    "</bdi><br>" +
    esc(o.delivery.address) +
    "</p><div>" +
    o.quote.lines
      .map(
        (l) =>
          '<div class="feed">' +
          esc(l.ar) +
          " × " +
          l.qty +
          '<div class="fill"></div>' +
          price(l.price * l.qty, o.quote.currency) +
          "</div>",
      )
      .join("") +
    '<div class="feed">الشحن<div class="fill"></div>' +
    price(o.quote.fee, o.quote.currency) +
    '</div><div class="feed"><b>الدفع عند الاستلام</b><div class="fill"></div>' +
    price(o.quote.total, o.quote.currency) +
    "</div></div>" +
    esc((o.carrier || "") + " " + (o.tracking || "")) +
    form +
    (["confirmed", "packing"].includes(o.state)
      ? '<button class="warn" id="cancel">إلغاء وإعادة المخزون</button>'
      : "") +
    "</section></div>"
  );
}
function catalog() {
  return (
    '<div class="split">' +
    card(
      "تحديث الكتالوج",
      '<form id="import" class="stack"><p class="note">الملف يستبدل الكتالوج النشط بالكامل. راجع الكميات بعد أي طلبات محلية قبل الاستيراد.</p><select id="source"><option value="csv">CSV</option><option value="woo">WooCommerce</option><option value="shopify">Shopify</option><option value="feed">JSON API</option></select><input type="file" id="file" accept=".csv" required><button class="primary">معاينة الاستيراد</button></form>',
    ) +
    card(
      "سياسات المتجر",
      '<form id="docs" class="stack"><p class="note">عدّل الإجابات والكلمات الدالة لكل موضوع باللغتين.</p><label>حمّل ملف JSON أو أضف نصًا من TXT أو Markdown<input type="file" id="policyFile" accept=".json,.txt,.md"></label><textarea class="editor" dir="ltr" id="knowledge" rows="7" required>' +
        esc(JSON.stringify(data.articles, null, 2)) +
        '</textarea><button class="line">مراجعة وحفظ السياسات</button></form>',
    ) +
    "</div>" +
    card(
      "المنتجات الحالية · " + inventory.items.length,
      "<small>" +
        esc(data.source) +
        " · " +
        fmt(data.updated) +
        '</small><div class="scroll"><table><tr><th>الكود</th><th>المنتج</th><th>السعر</th><th>المخزون</th></tr>' +
        inventory.items
          .map(
            (p) =>
              "<tr><td>" +
              esc(p.sku) +
              "</td><td>" +
              esc(p.ar) +
              "</td><td>" +
              price(p.price) +
              "</td><td>" +
              tag(p.stock, !p.stock) +
              "</td></tr>",
          )
          .join("") +
        "</table></div>",
    )
  );
}
function events() {
  return (
    card(
      "إرسال قيد الانتظار أو متعذّر",
      data.queue
        .map(
          (j) =>
            '<div class="feed">' +
            esc(j.target) +
            " · " +
            esc(j.status) +
            " · محاولات " +
            j.attempts +
            "</div>",
        )
        .join("") || none,
    ) +
    card(
      "آخر ٥٠ عملية",
      data.audit
        .map(
          (e) =>
            '<div class="feed"><bdi>' +
            esc(e.action) +
            "</bdi><small>" +
            esc(e.subject) +
            '</small><div class="fill"></div>' +
            fmt(e.created) +
            "</div>",
        )
        .join("") || none,
    )
  );
}
async function customers() {
  const stats = await api("/customer-archive");
  if (!stats.customers)
    return card("سجل العملاء", "مفيش سجل سابق مستورد للمتجر ده.");
  const counts = [
    ["حساب", stats.customers],
    ["عميل اشترى قبل كده", stats.buyers],
    ["طلب سابق", stats.orders],
    ["بند شراء", stats.lines],
  ];
  return (
    '<div class="kpis">' +
    counts
      .map(
        ([title, n]) =>
          '<article class="card kpi"><small>' +
          title +
          "</small><b>" +
          n.toLocaleString("en-US") +
          "</b></article>",
      )
      .join("") +
    "</div>" +
    card(
      "جرّب الترشيحات",
      '<form class="stack" id="customerSample">' +
        "<p>اختار حساب من بيانات التجربة. اسأل «اشتريت إيه قبل كده؟» وبعدها «رشحلي حاجة على ذوقي».</p>" +
        '<div class="flow"><button class="primary" value="returning">عميل له مشتريات</button>' +
        '<button class="line" value="new">عميل بدون مشتريات</button></div></form>',
    ) +
    card(
      "فتح حساب محدد",
      '<form class="stack" id="customerAccess">' +
        "<p>اتأكد من هوية العميل في نظام المتجر الأول. استخدم معرّف الحساب من ملف المستخدمين.</p>" +
        '<label>معرّف العميل<input required name="user_id" maxlength="128" dir="ltr" autocomplete="off" placeholder="user_id"></label>' +
        '<button class="line">إنشاء رابط خاص</button></form>',
    ) +
    '<div id="customerResult" role="status"></div>'
  );
}
async function customerLink(fields) {
  const box = $("customerResult");
  box.replaceChildren();
  const grant = await api("/customer-ticket", fields);
  if (!box.isConnected || !key) return;
  const url = new URL("/", location.origin);
  url.hash = new URLSearchParams({ ticket: grant.ticket });
  box.innerHTML = card(
    "الجلسة جاهزة",
    '<div class="stack"><p>رابط خاص للاستخدام مرة واحدة خلال ١٠ دقائق. يفتح سجل المشتريات في تبويب مستقل.</p>' +
      '<a target="_blank" rel="noopener noreferrer">فتح محادثة العميل ↗</a></div>',
  );
  const link = box.querySelector("a");
  link.href = url;
  link.onclick = () => setTimeout(() => box.replaceChildren(), 0);
  box.scrollIntoView({ block: "nearest" });
}
async function paint() {
  document
    .querySelectorAll("nav button")
    .forEach((el) => el.classList.toggle("active", el.dataset.tab === tab));
  $("view").innerHTML = await {
    summary,
    inbox,
    customers,
    orders,
    catalog,
    events,
    service,
    brand,
  }[tab]();
  if ($("policyFile"))
    $("policyFile").onchange = async (e) => {
      const f = e.target.files[0];
      if (!f) return;
      if (f.size > 2500000) return toast("اختار ملف أصغر من ٢٫٥ ميجابايت");
      try {
        const raw = await f.text();
        let docs;
        if (f.name.toLowerCase().endsWith(".json")) docs = JSON.parse(raw);
        else {
          docs = JSON.parse($("knowledge").value);
          for (const block of raw
            .split(/\r?\n\s*\r?\n/)
            .map((v) => v.trim())
            .filter(Boolean)) {
            if (block.length > 2500)
              return toast("قسّم النص لفقرات أقصر من ٢٥٠٠ حرف");
            const title = block
              .split("\n")[0]
              .replace(/^#+\s*/, "")
              .slice(0, 80);
            docs.push({ title, tags: title, ar: block, en: block });
          }
          toast("تمت الإضافة للمسودة. راجع الكلمات الدالة والترجمة قبل الحفظ.");
        }
        $("knowledge").value = JSON.stringify(docs, null, 2);
      } catch {
        toast("راجع صيغة الملف والمسودة الحالية.");
      }
    };
  if ($("stream")) $("stream").scrollTop = $("stream").scrollHeight;
  if ($("source"))
    $("source").onchange = () => {
      $("file").hidden = $("source").value !== "csv";
      $("file").required = !$("file").hidden;
    };
}
async function refresh() {
  data = await api();
  inventory = await (await fetch("/api/catalog")).json();
  sessionStorage.ops = key;
  $("name").textContent = inventory.brand.ar;
  $("live").textContent = "آخر تحديث " + new Date().toLocaleTimeString("ar-EG");
  $("login").hidden = true;
  $("desk").hidden = false;
  $("logout").hidden = false;
  $("key").value = "";
  await paint();
}
async function apply(source, content) {
  const payload = { source, content, revision: data.revision };
  const info = await api("/import", payload);
  const detail =
    source === "docs"
      ? "عدد السياسات " + info.count
      : "عدد المنتجات " +
        info.count +
        "، جديد " +
        info.new +
        "، هيتشال " +
        info.removed +
        "، زاد مخزونه " +
        info.restocked;
  if (!confirm(detail + "\nهيتم استبدال البيانات الحالية. موافق؟")) return;
  await api("/import", {
    ...payload,
    apply: true,
    fingerprint: info.fingerprint,
  });
  toast("اتحفظت النسخة الجديدة");
}
document.addEventListener("submit", async (e) => {
  e.preventDefault();
  const form = e.target;
  const btn = e.submitter;
  btn.disabled = true;
  try {
    const fields = Object.fromEntries(new FormData(form));
    if (form.id === "customerSample")
      return await customerLink({ sample: btn.value });
    if (form.id === "customerAccess")
      return await customerLink({ user_id: fields.user_id });
    if (form.id === "brandForm") await publishBrand(form);
    if (form.id === "referenceForm") {
      const file = fields.image;
      if (!file?.size || file.size > 2800000)
        throw new Error("اختار صورة أصغر من ٢٫٨ ميجابايت");
      const data = await new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(reader.result.split(",")[1]);
        reader.onerror = reject;
        reader.readAsDataURL(file);
      });
      await api("/references/" + encodeURIComponent(fields.sku), {
        kind: "image",
        data,
        consent: true,
      });
      toast("اتحفظت بصمة الصورة");
    }
    if (form.dataset.refund)
      await api("/returns/" + form.dataset.refund, fields);
    if (form.dataset.case)
      await api("/exchanges/" + form.dataset.case, {
        ...fields,
        state: btn.value,
      });
    if (form.id === "login") key = $("key").value.trim();
    if (form.id === "reply")
      await api("/chat/" + active, { action: "reply", ...fields });
    if (form.id === "stage")
      await api("/orders/" + active, { ...fields, state: btn.value });
    if (form.id === "import")
      await apply(
        $("source").value,
        $("source").value === "csv" ? await $("file").files[0].text() : "",
      );
    if (form.id === "docs") await apply("docs", $("knowledge").value);
    await refresh();
  } catch (e) {
    fail(e);
  } finally {
    btn.disabled = false;
  }
});
document.addEventListener("click", async (e) => {
  const b = e.target.closest("button");
  if (!b || (b.form && b.type !== "button")) return;
  const d = b.dataset;
  try {
    if (b.id === "logout") return logout();
    if (d.rate) {
      const reason = prompt(
        "لو الرد صحيح اضغط موافق. لو فيه خطأ اكتب السبب والتصحيح المقترح. تعديل السياسات ومراجعتها من الكتالوج.",
      );
      if (reason === null) return;
      await api("/reviews/" + d.rate, {
        correct: !reason.trim(),
        reason: reason.trim(),
      });
      if (reason.trim()) {
        const question = prompt(
          "اكتب السؤال بصيغة عامة من غير بيانات شخصية عشان تقترح إجابة معتمدة. إلغاء للاكتفاء بالملاحظة.",
        );
        if (question?.trim()) {
          const answer = prompt(
            "الإجابة اللي هتظهر بعد الاعتماد. ما تكتبش أسعار أو مواعيد متغيرة.",
          );
          if (answer?.trim()) {
            await api("/lessons", { seq: Number(d.rate), question, answer });
            toast("اتحفظت مسودة للمراجعة من أسلوب البيع والعروض");
          }
        }
      }
    }
    if (d.lesson) {
      await api("/lessons/" + d.lesson, { state: d.state });
      toast("اتحدّثت حالة التصحيح");
    }
    if (d.removeRule) {
      b.closest("fieldset").remove();
      return;
    }
    if (d.newRule) {
      $(d.newRule).insertAdjacentHTML("beforeend", ruleRow(d.newRule, {}));
      return;
    }
    if (d.photo) {
      const img = document.createElement("img");
      img.src =
        "data:image/jpeg;base64," +
        (await api("/exchanges/" + d.photo + "/photo")).image;
      img.alt = "صورة الاستبدال";
      img.style.maxWidth = "100%";
      b.replaceWith(img);
      return;
    }
    if (d.tab || d.order || d.chat) {
      tab = d.tab || (d.chat ? "inbox" : "orders");
      active = d.order || d.chat;
    }
    if (d.task) await api("/chat/" + active, { action: d.task });
    if (b.id === "cancel" && confirm("إلغاء الطلب وإرجاع الكمية للمخزون؟"))
      await api("/orders/" + active, { state: "cancelled" });
    await refresh();
  } catch (e) {
    fail(e);
  }
});
if (key) refresh().catch(fail);
setInterval(() => {
  if (
    !key ||
    document.hidden ||
    !["inbox", "summary"].includes(tab) ||
    document.querySelector("#reply input")?.value ||
    document.activeElement?.tagName === "INPUT"
  )
    return;
  refresh().catch(fail);
}, 10000);

async function service() {
  const m = data.metrics,
    list = await api("/exchanges"),
    pending = await api("/payment-review");
  const labels = {
    price: "السعر",
    discount: "طلب خصم",
    competitor: "عرض منافس",
    deadline: "موعد التسليم",
    trust: "الثقة والجودة",
    hesitation: "التردد",
  };
  const cases = list
    .map(
      (c) =>
        '<article class="card stack"><b>' +
        esc(c.number) +
        " · " +
        esc(c.sku) +
        "</b><small>التسليم " +
        fmt(c.delivered) +
        " · فتح الطلب " +
        fmt(c.created) +
        " · مرات إعادة الفتح " +
        c.reopened +
        (c.closed ? " · آخر إغلاق " + fmt(c.closed) : "") +
        "</small><p>" +
        esc(c.reason) +
        "</p>" +
        (c.attached
          ? '<button class="line" data-photo="' +
            esc(c.id) +
            '">عرض الصورة</button>'
          : "") +
        (c.state === "open"
          ? '<form class="stack" data-case="' +
            esc(c.id) +
            '"><input name="reply" required minlength="3" maxlength="600" placeholder="رسالة للعميل بالقرار وخطوات المتابعة"><div class="flow"><button class="primary" value="approved">قبول</button><button class="line" value="declined">رفض</button></div></form>'
          : tag(c.state === "approved" ? "مقبول" : "مرفوض") + esc(c.reply)) +
        "</article>",
    )
    .join("");
  return (
    '<div class="stack">' +
    card(
      "مراجعة المحادثات خلال ٣٠ يوم",
      "<p>الفريق راجع " +
        m.reviewed +
        " رد، منهم " +
        m.correct +
        " صحيح. اضغط تقييم الرد من المحادثات لتسجيل ملاحظة.</p><p>الوكيل عرض " +
        m.alternatives +
        " بديل، واتضاف " +
        m.accepted +
        " للسلة من الشات.</p><div class='flow'>" +
        Object.entries(m.objections)
          .map(([k, v]) => tag(labels[k] + " · " + v))
          .join("") +
        "</div>",
    ) +
    card(
      "حجوزات الدفع والمراجعة",
      pending
        .map(
          (p) =>
            "<p>" +
            tag(
              p.state === "review" ? "طابق مع البوابة" : "بانتظار الدفع",
              p.state === "review",
            ) +
            esc(p.id) +
            " · " +
            price(p.quote.total) +
            " · " +
            fmt(p.created) +
            "</p>",
        )
        .join("") || none,
    ) +
    card(
      "العروض اللي اتطبقت في السلة خلال ٣٠ يوم",
      Object.entries({
        upgrade: "الترقيات",
        extra: "المنتجات المكملة",
        discount: "الخصومات",
      })
        .map(
          ([k, label]) =>
            '<div class="feed">' +
            label +
            '<div class="fill"></div>' +
            (m.accepted_offers[k] || 0) +
            " من " +
            (m.offers[k] || 0) +
            " عرض</div>",
        )
        .join("") +
        "<p>تذكيرات السلة المرسلة " +
        m.reminders +
        "</p>",
    ) +
    card("طلبات الاستبدال", cases || none) +
    (await refundList()) +
    "</div>"
  );
}

function brief(context) {
  if (!context) return "";
  const item = (k) => inventory.items.find((p) => p.sku === k)?.ar || k;
  const lines = [
    context.ceiling
      ? "الحد الأقصى " + context.ceiling + " " + inventory.currency
      : "",
    context.uses?.length
      ? "الاستخدام " + context.uses.filter((x) => /[ء-ي]/.test(x)).join("، ")
      : "",
    context.required?.length ? "الشروط " + context.required.join("، ") : "",
    context.last?.length
      ? "آخر ترشيح " + context.last.map(item).join("، ")
      : "",
    Object.keys(context.cart || {}).length
      ? "السلة " +
        Object.entries(context.cart)
          .map(([k, v]) => item(k) + " × " + v)
          .join("، ")
      : "",
  ];
  return "<small>" + esc(lines.filter(Boolean).join(" · ")) + "</small>";
}

const formField = (text, key, value, attrs = "") =>
  "<label>" +
  esc(text) +
  '<input name="' +
  key +
  '" value="' +
  esc(value ?? "") +
  '" ' +
  attrs +
  "></label>";
const selectField = (text, key, choices, current) =>
  "<label>" +
  esc(text) +
  '<select name="' +
  key +
  '" required>' +
  Object.entries(choices)
    .map(
      ([k, label]) =>
        '<option value="' +
        esc(k) +
        '" ' +
        (k === current ? "selected" : "") +
        ">" +
        esc(label) +
        "</option>",
    )
    .join("") +
  "</select></label>";
const productChoices = () =>
  Object.fromEntries(inventory.items.map((x) => [x.sku, x.ar + " · " + x.sku]));
function ruleRow(mode, r) {
  const options = productChoices();
  const fields =
    mode === "links"
      ? selectField("المنتج", "base", options, r.base) +
        selectField(
          "العرض",
          "mode",
          { upgrade: "ترقية", extra: "منتج مكمل" },
          r.mode,
        ) +
        selectField("الاقتراح", "target", options, r.target) +
        formField(
          "سبب الترشيح بالعربي",
          "ar",
          r.ar,
          'required maxlength="120"',
        ) +
        formField("بالإنجليزية", "en", r.en, 'required maxlength="120"')
      : selectField("المنتج", "sku", options, r.sku) +
        formField(
          "أقصى خصم %",
          "percent",
          r.percent ?? 5,
          'type="number" min="1" max="80" required',
        ) +
        formField(
          "أقل سعر للقطعة بعملة المتجر",
          "floor",
          (r.floor || 0) / 100,
          'type="number" min="0" step="0.01" required',
        ) +
        formField(
          "أقل كمية",
          "minimum",
          r.minimum || 1,
          'type="number" min="1" max="50" required',
        );
  return (
    '<fieldset class="rules">' +
    fields +
    '<button type="button" class="warn" data-remove-rule="1">إزالة</button></fieldset>'
  );
}
async function brand() {
  const book = await api("/brand"),
    r = book.rules;
  const lessons = await api("/lessons");
  const notes = lessons
    .map(
      (x) =>
        '<article class="card stack">' +
        tag({ approved: "معتمدة", draft: "مسودة", revoked: "ملغاة" }[x.state]) +
        "<b>" +
        esc(x.question) +
        "</b><p>" +
        esc(x.answer) +
        '</p><div class="flow">' +
        (x.state === "draft"
          ? '<button class="primary" data-state="approved" data-lesson="' +
            x.id +
            '">اعتماد الإجابة</button>'
          : "") +
        (x.state !== "revoked"
          ? '<button class="warn" data-state="revoked" data-lesson="' +
            x.id +
            '">إلغاء</button>'
          : "") +
        "</div></article>",
    )
    .join("");
  return (
    '<div class="stack"><form class="stack" id="brandForm" data-version="' +
    book.version +
    '">' +
    card(
      "طريقة كلام المساعد",
      '<div class="rules">' +
        selectField(
          "النبرة",
          "tone",
          { friendly: "ودودة", concise: "مختصرة", consultative: "استشارية" },
          r.tone,
        ) +
        formField(
          "ترحيب بالعربي",
          "greeting_ar",
          r.greeting_ar,
          'maxlength="160"',
        ) +
        formField(
          "ترحيب بالإنجليزية",
          "greeting_en",
          r.greeting_en,
          'maxlength="160"',
        ) +
        "</div>",
    ) +
    card(
      "الترقية والمنتجات المكمّلة",
      '<div id="links">' +
        r.links.map((x) => ruleRow("links", x)).join("") +
        '</div><button type="button" class="line" data-new-rule="links">إضافة اقتراح</button>',
    ) +
    card(
      "حدود التفاوض",
      '<small>الخصومات معطّلة لأي منتج خارج القائمة. اتأكد من سعر التكلفة والهامش قبل الاعتماد.</small><div id="discounts">' +
        r.discounts.map((x) => ruleRow("discounts", x)).join("") +
        '</div><button type="button" class="line" data-new-rule="discounts">إضافة قاعدة خصم</button>',
    ) +
    card(
      "المتابعة والإرجاع",
      '<small>الصفر يخلّي المراجعة يدوية. طابق الفترات مع السياسة المنشورة قبل التفعيل.</small><div class="rules">' +
        formField(
          "مهلة التذكير بالدقائق",
          "reminder_minutes",
          r.reminder_minutes,
          'type="number" min="15" max="720" required',
        ) +
        formField(
          "قبول الإرجاع خلال أيام",
          "auto_return_days",
          r.auto_return_days,
          'type="number" min="0" max="60" required',
        ) +
        formField(
          "قبول الاستبدال خلال أيام",
          "auto_exchange_days",
          r.auto_exchange_days,
          'type="number" min="0" max="60" required',
        ) +
        "</div>",
    ) +
    '<button class="primary">اعتماد إعدادات البيع</button></form>' +
    (inventory.media.local_image
      ? card(
          "صورة مرجعية للبحث",
          '<form id="referenceForm" class="stack">' +
            selectField("الصنف", "sku", productChoices()) +
            '<input type="file" accept="image/png,image/jpeg,image/webp" name="image" required><button class="line">حفظ بصمة الصورة</button></form>',
        )
      : "") +
    card(
      "تصحيحات الموظفين",
      notes ||
        "<p>قيّم رد من المحادثات، واكتب السؤال والإجابة المقترحة عشان تراجعهم هنا.</p>",
    ) +
    "</div>"
  );
}
async function publishBrand(form) {
  const collect = (id) =>
    Array.from($(id).querySelectorAll("fieldset"), (f) =>
      Object.fromEntries(
        Array.from(f.querySelectorAll("[name]"), (x) => [
          x.name,
          x.type === "number" ? Number(x.value) : x.value,
        ]),
      ),
    );
  const rules = {
    links: collect("links"),
    discounts: collect("discounts").map((d) => ({
      ...d,
      floor: Math.round(d.floor * 100),
    })),
  };
  for (const name of [
    "tone",
    "greeting_ar",
    "greeting_en",
    "reminder_minutes",
    "auto_return_days",
    "auto_exchange_days",
  ]) {
    const f = form.elements.namedItem(name);
    rules[name] = f.type === "number" ? Number(f.value) : f.value;
  }
  await api("/brand", { rules, version: +form.dataset.version });
  toast("اتحفظت إعدادات البيع");
}
async function refundList() {
  const requests = await api("/returns");
  const labels = {
    open: "قيد المراجعة",
    authorized: "إذن إرجاع",
    received: "تم استلام المنتج",
    refund_pending: "بانتظار رد المبلغ",
    refunded: "تم رد المبلغ",
    declined: "مرفوض",
  };
  const steps = {
    open: ["authorized", "declined"],
    authorized: ["received", "declined"],
    received: ["refund_pending", "declined"],
    refund_pending: ["refunded"],
  };
  return card(
    "الاسترجاع ورد المبالغ",
    requests
      .map((x) => {
        const next = steps[x.state];
        return (
          '<article class="card stack"><b>' +
          esc(x.number) +
          " · " +
          esc(x.sku) +
          " × " +
          x.qty +
          " · " +
          price(x.amount) +
          " · " +
          labels[x.state] +
          "</b><span>" +
          esc(x.reason) +
          "</span>" +
          (next
            ? '<form class="stack" data-refund="' +
              x.id +
              '">' +
              selectField(
                "الخطوة التالية",
                "state",
                Object.fromEntries(next.map((k) => [k, labels[k]])),
              ) +
              formField(
                "رسالة للعميل",
                "reply",
                "",
                'required minlength="3" maxlength="400"',
              ) +
              (x.state === "refund_pending"
                ? formField(
                    "مرجع رد الأموال من بوابة الدفع بعد التنفيذ",
                    "reference",
                    "",
                    'required maxlength="80"',
                  )
                : "") +
              '<button class="primary">تأكيد وإبلاغ العميل</button></form>'
            : esc(x.reply)) +
          "</article>"
        );
      })
      .join("") || none,
  );
}
