/* Put this script on a merchant-controlled page. The agent runs on its own origin. */
(() => {
  const script = document.currentScript;
  const host = new URL(script.src).origin;
  const wrapper = document.createElement("div");
  wrapper.style.cssText =
    "position:fixed;bottom:18px;right:18px;z-index:2147483000;display:flex;flex-direction:column;align-items:flex-end;gap:12px";
  const b = document.createElement("button");
  b.type = "button";
  b.style.cssText =
    "background:#10493e;color:white;box-shadow:0 8px 23px #142f2a30;border-radius:24px;border:0;cursor:pointer;padding:12px 20px;font:600 16px system-ui";
  const label = script.dataset.label || "اسأل المتجر";
  b.textContent = label;
  b.setAttribute("aria-expanded", "false");
  const frame = document.createElement("iframe");
  frame.title = label;
  frame.hidden = true;
  frame.referrerPolicy = "no-referrer";
  frame.style.cssText =
    "border:0;border-radius:20px;background:white;box-shadow:0 12px 55px #05261740;width:min(420px,calc(100vw - 36px));height:min(730px,calc(100dvh - 102px))";
  b.onclick = () => {
    if (!frame.src) frame.src = host + "/";
    frame.hidden = !frame.hidden;
    b.textContent = frame.hidden ? label : "×";
    b.setAttribute("aria-expanded", String(!frame.hidden));
    b.setAttribute("aria-label", frame.hidden ? label : "إغلاق");
  };
  wrapper.append(frame, b);
  document.body.append(wrapper);
})();
