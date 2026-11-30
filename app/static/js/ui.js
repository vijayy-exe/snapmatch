// Small vanilla JS for the design system's interactive components (docs/11 rule 6:
// no framework). Pages opt in by using the data attributes below; nothing here is
// tied to a specific screen.

// Bottom sheets: <button data-sheet-open="sheetId"> opens #sheetId + #sheetIdBackdrop;
// anything with data-sheet-close="sheetId" (including the backdrop) closes it.
document.addEventListener("click", (e) => {
  const opener = e.target.closest("[data-sheet-open]");
  if (opener) {
    const id = opener.getAttribute("data-sheet-open");
    document.getElementById(id)?.removeAttribute("hidden");
    document.getElementById(id + "Backdrop")?.removeAttribute("hidden");
  }
  const closer = e.target.closest("[data-sheet-close]");
  if (closer) {
    const id = closer.getAttribute("data-sheet-close");
    document.getElementById(id)?.setAttribute("hidden", "");
    document.getElementById(id + "Backdrop")?.setAttribute("hidden", "");
  }
});
document.addEventListener("keydown", (e) => {
  if (e.key !== "Escape") return;
  document.querySelectorAll(".sheet:not([hidden])").forEach((sheet) => {
    sheet.setAttribute("hidden", "");
    document.getElementById(sheet.id + "Backdrop")?.setAttribute("hidden", "");
  });
});

// Tabs: a .tabs block toggles .active and aria-selected on its own buttons, then
// shows/hides any [data-tab-panel="name"] elements that share its closest ancestor
// with class .tabs-scope (so a page can have more than one tab group).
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

// Toasts: window.showToast("text", "info"|"success"|"error")
window.showToast = function (text, variant) {
  const stack = document.getElementById("toastStack");
  if (!stack) return;
  const el = document.createElement("div");
  el.className = "toast" + (variant === "success" ? " toast-success" : variant === "error" ? " toast-error" : "");
  el.textContent = text;
  stack.appendChild(el);
  const hideAfter = variant === "error" ? null : 4000;
  if (hideAfter) setTimeout(() => el.remove(), hideAfter);
};
