// Dark mode toggle: a manual choice (stored in localStorage) overrides the device's own
// setting, via data-theme="light"|"dark" on <html>. base.html applies a stored choice before
// first paint; this keeps the button in step and handles taps.
(function () {
  "use strict";
  const root = document.documentElement;
  const KEY = "snapmatch-theme";
  const deviceDark = matchMedia("(prefers-color-scheme: dark)");
  const current = () => root.getAttribute("data-theme") || (deviceDark.matches ? "dark" : "light");

  function sync() {
    document.querySelectorAll("[data-theme-toggle]").forEach((btn) => {
      btn.setAttribute("aria-pressed", current() === "dark" ? "true" : "false");
    });
  }
  document.addEventListener("click", (e) => {
    if (!e.target.closest("[data-theme-toggle]")) return;
    const next = current() === "dark" ? "light" : "dark";
    root.setAttribute("data-theme", next);
    try { localStorage.setItem(KEY, next); } catch (err) { /* private mode: works for this page */ }
    sync();
  });
  deviceDark.addEventListener("change", sync);
  sync();
})();
