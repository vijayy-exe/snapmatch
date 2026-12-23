// Small vanilla JS for the design system's interactive components (docs/11 rule 6: no
// framework). Pages opt in with the data attributes below; nothing here belongs to one screen.
(function () {
  "use strict";

  const FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]):not([type="hidden"]), select, textarea, iframe';
  const icon = (name) => `<svg class="icon" aria-hidden="true"><use href="#icon-${name}"></use></svg>`;

  // ---------- Dialogs ----------
  // One stack for sheets, confirmations and the photo viewer: the top one keeps the keyboard,
  // the page behind does not scroll, and closing gives focus back to whatever opened it.
  const open = [];

  function lockScroll() {
    document.documentElement.style.overflow = open.length ? "hidden" : "";
  }
  function pushLayer(el, close) {
    open.push({ el, close, opener: document.activeElement });
    lockScroll();
    (el.querySelector("[data-autofocus]") || el.querySelector("h2[tabindex]") || el).focus({ preventScroll: true });
  }
  function popLayer(el) {
    const at = open.findIndex((l) => l.el === el);
    if (at < 0) return;
    const [layer] = open.splice(at, 1);
    lockScroll();
    if (layer.opener && layer.opener.isConnected) layer.opener.focus({ preventScroll: true });
  }
  document.addEventListener("keydown", (e) => {
    const top = open[open.length - 1];
    if (!top) return;
    if (e.key === "Escape") {
      e.preventDefault();
      top.close();
    } else if (e.key === "Tab") {
      const items = Array.from(top.el.querySelectorAll(FOCUSABLE)).filter((n) => n.offsetParent !== null);
      if (!items.length) { e.preventDefault(); return; }
      const first = items[0], last = items[items.length - 1];
      const inside = top.el.contains(document.activeElement) && document.activeElement !== top.el;
      if (e.shiftKey && (!inside || document.activeElement === first)) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && (!top.el.contains(document.activeElement) || document.activeElement === last)) { e.preventDefault(); first.focus(); }
    }
  });
  window.dialogLayer = { push: pushLayer, pop: popLayer };

  // <button data-sheet-open="id"> shows #id; anything with data-sheet-close="id" hides it.
  window.openSheet = function (id) {
    const sheet = document.getElementById(id);
    if (!sheet || !sheet.hidden) return;
    sheet.hidden = false;
    const backdrop = document.getElementById(id + "Backdrop");
    if (backdrop) backdrop.hidden = false;
    pushLayer(sheet, () => window.closeSheet(id));
    sheet.dispatchEvent(new CustomEvent("sheet:open"));
  };
  window.closeSheet = function (id) {
    const sheet = document.getElementById(id);
    if (!sheet || sheet.hidden) return;
    sheet.hidden = true;
    const backdrop = document.getElementById(id + "Backdrop");
    if (backdrop) backdrop.hidden = true;
    popLayer(sheet);
    sheet.dispatchEvent(new CustomEvent("sheet:close"));
  };
  document.addEventListener("click", (e) => {
    const closer = e.target.closest("[data-sheet-close]");
    if (closer) window.closeSheet(closer.getAttribute("data-sheet-close"));
    const opener = e.target.closest("[data-sheet-open]");
    if (opener) window.openSheet(opener.getAttribute("data-sheet-open"));
  });

  // confirmDialog({title, body, action, cancel, danger}) resolves to true or false.
  window.confirmDialog = function (opts) {
    return new Promise((resolve) => {
      const wrap = document.createElement("div");
      wrap.innerHTML = `
        <div class="sheet-backdrop"></div>
        <div class="sheet" role="alertdialog" aria-modal="true" aria-labelledby="confirmTitle" aria-describedby="confirmBody">
          <h2 id="confirmTitle" tabindex="-1"></h2>
          <p id="confirmBody"></p>
          <div class="sheet-actions inline">
            <button type="button" class="btn ${opts.danger === false ? "" : "btn-danger"}" data-yes></button>
            <button type="button" class="btn btn-secondary" data-no data-autofocus></button>
          </div>
        </div>`;
      const sheet = wrap.querySelector(".sheet");
      sheet.querySelector("h2").textContent = opts.title;
      sheet.querySelector("p").textContent = opts.body || "";
      sheet.querySelector("[data-yes]").textContent = opts.action || "Continue";
      sheet.querySelector("[data-no]").textContent = opts.cancel || "Cancel";
      const done = (answer) => { popLayer(sheet); wrap.remove(); resolve(answer); };
      sheet.querySelector("[data-yes]").addEventListener("click", () => done(true));
      sheet.querySelector("[data-no]").addEventListener("click", () => done(false));
      wrap.querySelector(".sheet-backdrop").addEventListener("click", () => done(false));
      document.body.appendChild(wrap);
      pushLayer(sheet, () => done(false));
    });
  };
  // <form data-confirm="What will happen" data-confirm-title="Sure?" data-confirm-action="Delete">
  document.addEventListener("submit", async (e) => {
    const form = e.target;
    if (!form.dataset || !form.dataset.confirm || form.dataset.confirmed) return;
    e.preventDefault();
    const yes = await window.confirmDialog({
      title: form.dataset.confirmTitle || "Are you sure?",
      body: form.dataset.confirm,
      action: form.dataset.confirmAction,
    });
    if (!yes) return;
    form.dataset.confirmed = "1";
    form.requestSubmit(e.submitter && e.submitter.isConnected ? e.submitter : undefined);
  });

  // ---------- Tabs that show and hide panels on the same page ----------
  document.addEventListener("click", (e) => {
    const tab = e.target.closest(".tabs button[data-tab]");
    if (!tab) return;
    const group = tab.closest(".tabs");
    group.querySelectorAll("button").forEach((b) => {
      b.classList.toggle("active", b === tab);
      b.setAttribute("aria-selected", b === tab ? "true" : "false");
    });
    const scope = group.closest(".tabs-scope") || document;
    scope.querySelectorAll("[data-tab-panel]").forEach((panel) => {
      panel.hidden = panel.getAttribute("data-tab-panel") !== tab.getAttribute("data-tab");
    });
  });

  // ---------- Toasts ----------
  // showToast("text", "info"|"success"|"error", { action: "Undo", onAction: fn, dismiss: "Close" })
  window.showToast = function (text, variant, opts) {
    const stack = document.getElementById("toastStack");
    if (!stack) return null;
    opts = opts || {};
    while (stack.children.length > 1) stack.firstElementChild.remove();
    const el = document.createElement("div");
    el.className = "toast" + (variant === "success" ? " toast-success" : variant === "error" ? " toast-error" : "");
    if (variant === "success" || variant === "error") el.innerHTML = icon(variant === "success" ? "check" : "alert-circle");
    const label = document.createElement("span");
    label.textContent = text;
    el.appendChild(label);
    if (opts.action || variant === "error") {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.textContent = opts.action || opts.dismiss || "Close";
      btn.addEventListener("click", () => { el.remove(); if (opts.onAction) opts.onAction(); });
      el.appendChild(btn);
    }
    stack.appendChild(el);
    if (variant !== "error") setTimeout(() => el.remove(), opts.action ? 7000 : 4000);
    return el;
  };

  // ---------- Copy ----------
  // navigator.clipboard needs HTTPS. In Local Wi-Fi mode the page is plain HTTP, so fall back
  // to the older way instead of doing nothing.
  window.copyText = async function (text) {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch (e) { /* not a secure page, or refused */ }
    const area = document.createElement("textarea");
    area.value = text;
    area.setAttribute("readonly", "");
    area.style.cssText = "position:fixed;top:0;left:0;opacity:0";
    (open.length ? open[open.length - 1].el : document.body).appendChild(area);
    area.select();
    let ok = false;
    try { ok = document.execCommand("copy"); } catch (e) { /* unsupported */ }
    area.remove();
    return ok;
  };
  document.addEventListener("click", async (e) => {
    const btn = e.target.closest("[data-copy]");
    if (!btn) return;
    const source = document.getElementById(btn.getAttribute("data-copy"));
    const ok = await window.copyText((source.value !== undefined ? source.value : source.textContent).trim());
    window.showToast(ok ? "Copied" : "Could not copy. Select the text and copy it yourself.", ok ? "success" : "error");
  });

  // ---------- Accent swatches ----------
  document.querySelectorAll("[data-swatches]").forEach((group) => {
    const input = group.querySelector('input[type="color"]');
    const mark = () => group.querySelectorAll("[data-accent]").forEach((b) => {
      b.setAttribute("aria-pressed", b.dataset.accent.toLowerCase() === input.value.toLowerCase() ? "true" : "false");
    });
    group.addEventListener("click", (e) => {
      const btn = e.target.closest("[data-accent]");
      if (!btn) return;
      input.value = btn.dataset.accent.toLowerCase();
      input.dispatchEvent(new Event("input", { bubbles: true }));
    });
    input.addEventListener("input", mark);
    mark();
  });
})();

// On a phone the tab row scrolls sideways: bring the current tab into view.
document.querySelectorAll(".tabs .active, .tabs [aria-current=page]").forEach((tab) => {
  const row = tab.closest(".tabs");
  if (row.scrollWidth > row.clientWidth) row.scrollLeft = tab.getBoundingClientRect().left - row.getBoundingClientRect().left - (row.clientWidth - tab.offsetWidth) / 2;
});
