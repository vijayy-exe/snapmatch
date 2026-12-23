// O5 Photos and O7 approvals: upload with progress, folder import, selecting many at once.
(function () {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
  const count = (n, one, many) => `${n.toLocaleString("en")} ${n === 1 ? one : many}`;

  function meter(box) {
    const bar = box.querySelector(".progress-bar");
    const fill = box.querySelector(".fill");
    const text = box.querySelector(".progress-text");
    return (fraction, label) => {
      box.hidden = false;
      bar.classList.toggle("indeterminate", fraction === null);
      fill.style.width = Math.round((fraction || 0) * 100) + "%";
      text.textContent = label;
    };
  }

  // ---------- Upload ----------
  // A few photos per request: one long request for a whole card would lose everything to one
  // hiccup, and shows no real progress.
  const form = $("uploadForm");
  if (form) {
    const zone = form.querySelector(".dropzone");
    const input = form.querySelector('input[type="file"]');
    const show = meter($("uploadProgress"));
    let busy = false;
    ["dragenter", "dragover"].forEach((name) => zone.addEventListener(name, (e) => { e.preventDefault(); zone.classList.add("drag-over"); }));
    ["dragleave", "drop"].forEach((name) => zone.addEventListener(name, (e) => { e.preventDefault(); zone.classList.remove("drag-over"); }));
    zone.addEventListener("drop", (e) => { if (e.dataTransfer?.files?.length) upload(Array.from(e.dataTransfer.files)); });
    input.addEventListener("change", () => { if (input.files.length) upload(Array.from(input.files)); });
    window.addEventListener("beforeunload", (e) => { if (busy) e.preventDefault(); });

    async function upload(files) {
      if (busy) return;
      busy = true;
      input.disabled = true;
      const total = { saved: 0, duplicate: 0, rejected: [] };
      let done = 0;
      let failed = null;
      const SIZE = 6;
      for (let i = 0; i < files.length && !failed; i += SIZE) {
        const part = files.slice(i, i + SIZE);
        show(done / files.length, `Adding ${Math.min(done + 1, files.length)} of ${files.length}`);
        const body = new FormData();
        part.forEach((f) => body.append("files", f));
        try {
          const res = await fetch(form.action, { method: "POST", body, headers: { Accept: "application/json" } });
          const answer = await res.json();
          if (!res.ok) failed = (answer.rejected && answer.rejected[0]) || "The upload stopped.";
          total.saved += answer.saved || 0;
          total.duplicate += answer.duplicate || 0;
          if (res.ok) total.rejected.push(...(answer.rejected || []));
        } catch (e) {
          failed = "The upload stopped. Is SnapMatch still running?";
        }
        done += part.length;
      }
      busy = false;
      if (failed) {
        input.disabled = false;
        input.value = "";
        show(done / files.length, `${count(total.saved, "photo", "photos")} added before it stopped.`);
        window.showToast(failed, "error");
        return;
      }
      finish(total.saved, total.duplicate, total.rejected.length);
    }
  }
  function finish(saved, duplicate, invalid) {
    const query = new URLSearchParams({ saved, duplicate, invalid });
    location.href = location.pathname + "?" + query;
  }

  // ---------- Folder import: runs on the laptop, this only watches ----------
  const importForm = $("importForm");
  if (importForm) {
    const show = meter($("importProgress"));
    const button = importForm.querySelector("button");

    async function follow() {
      button.disabled = true;
      let misses = 0;
      for (;;) {
        let job;
        try {
          job = await (await fetch(importForm.dataset.status)).json();
          misses = 0;
        } catch (e) {
          if (++misses > 5) { button.disabled = false; window.showToast("Lost touch with SnapMatch. Is it still running?", "error"); return; }
          await wait(1500);
          continue;
        }
        if (job.error) { location.href = location.pathname + "?error=" + encodeURIComponent(job.error); return; }
        if (!job.running) { finish(job.saved || 0, job.duplicate || 0, job.invalid || 0); return; }
        show(job.total ? job.done / job.total : null, job.total ? `${job.done.toLocaleString("en")} of ${count(job.total, "photo", "photos")}. You can leave this page, it carries on.` : "Looking for photos");
        await wait(1000);
      }
    }
    importForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      button.disabled = true;
      show(null, "Looking for photos");
      try {
        await fetch(importForm.action, { method: "POST", body: new FormData(importForm), headers: { Accept: "application/json" } });
      } catch (err) { /* follow() reports it */ }
      follow();
    });
    if (importForm.dataset.running) follow();
  }

  // ---------- Selecting ----------
  const bulk = $("bulkForm");
  if (!bulk) return;
  const bar = $("bulkBar");
  const boxes = Array.from(document.querySelectorAll(".photo-select"));
  let last = null;
  const chosen = () => boxes.filter((b) => b.checked);
  function update() {
    const n = chosen().length;
    bar.hidden = n === 0;
    if (n) $("bulkCount").textContent = `${n} selected`;
  }
  boxes.forEach((box, i) => box.addEventListener("click", (e) => {
    if (e.shiftKey && last !== null) { // a whole range, as in Photos and Finder
      for (let k = Math.min(i, last); k <= Math.max(i, last); k++) boxes[k].checked = box.checked;
    }
    last = i;
    update();
  }));
  $("selectAll")?.addEventListener("click", () => {
    const all = chosen().length === boxes.length;
    boxes.forEach((b) => { b.checked = !all; });
    update();
  });
  update(); // the browser may have kept ticks after Back

  const ASK = {
    delete: (n) => ({ title: `Delete ${count(n, "photo", "photos")}?`, body: "They are removed from this laptop and from every guest's gallery. This cannot be undone.", action: "Delete" }),
    reject: (n) => ({ title: `Reject ${count(n, "photo", "photos")}?`, body: "They are deleted from this laptop. This cannot be undone.", action: "Reject" }),
  };
  bar.addEventListener("click", async (e) => {
    const btn = e.target.closest("[data-action]");
    if (!btn) return;
    const picked = chosen();
    const ask = ASK[btn.dataset.action];
    if (!picked.length || (ask && !(await window.confirmDialog(ask(picked.length))))) return;
    $("bulkAction").value = btn.dataset.action;
    $("bulkIds").value = picked.map((b) => b.value).join(",");
    bulk.submit();
  });
})();
