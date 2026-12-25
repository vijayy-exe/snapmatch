// Only on the edge (docs/20-edge.md): the selfie page is one static file for every event, so
// the event's own details come from /api/e/<id> before guest-entry.js runs. The page itself
// (consent text, steps) is readable before any of this; if the API cannot be reached the
// page says so and keeps trying by itself.
(function () {
  "use strict";
  const m = /^\/e\/([A-Za-z0-9_-]{6,32})\/?$/.exec(location.pathname);
  const pid = m ? m[1] : "";
  const ev = (window.SNAPMATCH_EVENT = window.SNAPMATCH_EVENT || {});
  ev.publicId = pid;
  ev.relay = "";
  ev.edge = true;
  const $ = (id) => document.getElementById(id);
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const t = (key) => (window.guestLang ? window.guestLang.t(key) : key);

  function say(text) {
    let el = $("edgeBootNote");
    if (!el) {
      el = document.createElement("p");
      el.id = "edgeBootNote";
      el.className = "banner banner-warning";
      el.setAttribute("role", "status");
      const form = $("joinForm");
      if (form) form.parentNode.insertBefore(el, form);
    }
    el.textContent = text;
    el.hidden = !text;
  }

  function closed() {
    const open = $("openState");
    if (open) open.remove(); // guest-entry.js then sees no start button, as on a closed event
    const c = $("closedState");
    if (c) c.hidden = false;
  }

  function fill(info) {
    document.title = info.name || document.title;
    const title = document.querySelector(".g1-title");
    if (title) title.textContent = info.name || "";
    // The crest: the same rule as app/web.py initials(), "Priya and Arjun" is P and A.
    const crest = document.querySelector(".crest");
    const words = (info.name || "").replace(/&/g, " and ").split(/\s+/).filter(Boolean);
    if (crest && words.length) {
      const first = (w) => (Array.from(w)[0] || "").toUpperCase();
      const at = words.findIndex((w, i) => i > 0 && i < words.length - 1 && /^(and|weds)$/i.test(w));
      const text = crest.querySelectorAll("text");
      if (at > 0) { text[0].textContent = first(words[at - 1]); text[1].textContent = first(words[at + 1]); }
      else { crest.classList.add("single"); text[2].textContent = first(words[0]); }
    }
    if (info.subtitle && title && !document.querySelector(".g1-subtitle")) {
      const p = document.createElement("p");
      p.className = "g1-subtitle";
      p.textContent = info.subtitle;
      title.after(p);
    }
    const welcome = document.querySelector(".g1-welcome");
    if (welcome && info.welcome_line && !welcome.hasAttribute("data-i18n")) welcome.textContent = info.welcome_line;
    if (info.accent) {
      document.documentElement.style.setProperty("--accent", info.accent);
      if (info.on_accent) document.documentElement.style.setProperty("--on-accent", info.on_accent);
    }
    ev.photoCount = info.photo_count || 0;
    ev.tamil = !!info.tamil;
    if (!info.pin_enabled) {
      const pin = document.querySelector(".g1-pin");
      if (pin) pin.remove();
      const hint = $("startHint");
      if (hint) { hint.setAttribute("data-i18n", "g1_hint"); hint.textContent = t("g1_hint"); }
    }
    if (!info.guests_open || info.status !== "live") closed();
  }

  window.SNAP_EDGE_READY = (async function () {
    if (!pid) { closed(); return; }
    for (let attempt = 0; ; attempt++) {
      try {
        const res = await fetch("/api/e/" + pid, { cache: "no-store" });
        if (res.status === 404) { if (res.body) res.body.cancel(); closed(); say(""); return; }
        if (res.ok) {
          const info = await res.json();
          say("");
          fill(info);
          return;
        }
        if (res.body) res.body.cancel();
      } catch (e) { /* offline or blocked: try again */ }
      if (attempt >= 1) say(t("edge_connecting"));
      await sleep(Math.min(20000, 2000 * (attempt + 1)));
    }
  })();
})();
