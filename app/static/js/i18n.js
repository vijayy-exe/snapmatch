// Guest language: one choice for the welcome page and the gallery, remembered on this phone.
(function () {
  "use strict";
  const ALL = window.SNAPMATCH_I18N || { en: {} };
  const KEY = "snapmatch-lang";
  let lang = "en";
  let offered = false; // the event decides whether Tamil is on offer
  const listeners = [];

  function t(key, vars) {
    let text = (ALL[lang] && ALL[lang][key]) || (ALL.en && ALL.en[key]) || key;
    if (vars) for (const [k, v] of Object.entries(vars)) text = text.split("{" + k + "}").join(String(v));
    return text;
  }
  function apply(root) {
    root = root || document;
    root.querySelectorAll("[data-i18n]").forEach((el) => { el.textContent = t(el.getAttribute("data-i18n")); });
    root.querySelectorAll("[data-i18n-aria]").forEach((el) => { el.setAttribute("aria-label", t(el.getAttribute("data-i18n-aria"))); });
    root.querySelectorAll("[data-lang]").forEach((btn) => {
      const on = btn.getAttribute("data-lang") === lang;
      btn.classList.toggle("active", on);
      btn.setAttribute("aria-pressed", on ? "true" : "false");
    });
    document.documentElement.lang = lang;
  }
  function set(next, remember) {
    lang = ALL[next] ? next : "en";
    if (remember) try { localStorage.setItem(KEY, lang); } catch (e) { /* private mode */ }
    apply();
    listeners.forEach((fn) => fn());
  }
  function offer(yes) {
    if (yes === offered) return;
    offered = yes;
    let stored = null;
    try { stored = localStorage.getItem(KEY); } catch (e) { /* private mode */ }
    set(yes && stored ? stored : "en", false);
  }
  document.addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-lang]");
    if (btn) set(btn.getAttribute("data-lang"), true);
  });
  window.guestLang = { t, apply, offer, onChange: (fn) => listeners.push(fn), get offered() { return offered; } };
})();
