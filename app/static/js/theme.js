// Dark mode toggle: a manual choice (stored in localStorage) overrides the OS
// preference either way, via data-theme="light"|"dark" on <html> (docs/12).
(function () {
  const root = document.documentElement;
  const STORAGE_KEY = "snapmatch-theme";

  function apply(theme) {
    if (theme === "light" || theme === "dark") {
      root.setAttribute("data-theme", theme);
    } else {
      root.removeAttribute("data-theme"); // follow the OS
    }
    document.querySelectorAll("[data-theme-toggle]").forEach((btn) => {
      const current = theme || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
      btn.setAttribute("aria-pressed", current === "dark" ? "true" : "false");
    });
  }

  let stored = null;
  try {
    stored = localStorage.getItem(STORAGE_KEY);
  } catch (e) {
    // localStorage unavailable (private mode, blocked) -- fall back to OS preference only
  }
  apply(stored);

  document.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-theme-toggle]");
    if (!btn) return;
    const current = root.getAttribute("data-theme") ||
      (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
    const next = current === "dark" ? "light" : "dark";
    apply(next);
    try {
      localStorage.setItem(STORAGE_KEY, next);
    } catch (e) {
      // ignore -- the toggle still works for this page view
    }
  });
})();
