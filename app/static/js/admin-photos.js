// O5 Photos: drag/drop + progress upload, bulk select/actions (docs/13).
(function () {
  "use strict";

  const form = document.getElementById("uploadForm");
  if (!form) return;
  const dropzone = form.querySelector(".dropzone");
  const input = form.querySelector('input[type="file"]');
  const progressWrap = document.getElementById("uploadProgress");
  const progressBar = progressWrap?.querySelector(".fill");
  const progressText = progressWrap?.querySelector(".progress-text");

  ["dragenter", "dragover"].forEach((evt) => {
    dropzone?.addEventListener(evt, (e) => { e.preventDefault(); dropzone.classList.add("drag-over"); });
  });
  ["dragleave", "drop"].forEach((evt) => {
    dropzone?.addEventListener(evt, (e) => { e.preventDefault(); dropzone.classList.remove("drag-over"); });
  });
  dropzone?.addEventListener("drop", (e) => {
    if (e.dataTransfer?.files?.length) {
      input.files = e.dataTransfer.files;
      upload();
    }
  });
  input?.addEventListener("change", () => { if (input.files.length) upload(); });

  function upload() {
    const fd = new FormData();
    for (const f of input.files) fd.append("files", f);
    progressWrap.hidden = false;
    const xhr = new XMLHttpRequest();
    xhr.open("POST", form.action);
    xhr.setRequestHeader("Accept", "application/json");
    xhr.upload.addEventListener("progress", (e) => {
      if (!e.lengthComputable) return;
      const pct = Math.round((e.loaded / e.total) * 100);
      if (progressBar) progressBar.style.width = pct + "%";
      if (progressText) progressText.textContent = `Uploading... ${pct}%`;
    });
    xhr.addEventListener("load", () => {
      let body = {};
      try { body = JSON.parse(xhr.responseText); } catch (e) { /* non-JSON error page */ }
      if (xhr.status >= 200 && xhr.status < 300) {
        const parts = [`${body.saved || 0} added`];
        if (body.duplicate) parts.push(`${body.duplicate} already had this photo`);
        if (body.rejected && body.rejected.length) parts.push(`${body.rejected.length} could not be read`);
        window.showToast && window.showToast(parts.join(", "), "success");
        setTimeout(() => location.reload(), 600);
      } else {
        window.showToast && window.showToast((body.rejected && body.rejected[0]) || "Upload failed.", "error");
        progressWrap.hidden = true;
      }
    });
    xhr.addEventListener("error", () => {
      window.showToast && window.showToast("Upload failed. Check your connection.", "error");
      progressWrap.hidden = true;
    });
    xhr.send(fd);
  }

  // ---------- bulk select/actions ----------
  const bulkBar = document.getElementById("bulkBar");
  const bulkCount = document.getElementById("bulkCount");
  const bulkForm = document.getElementById("bulkForm");

  function selectedIds() {
    return Array.from(document.querySelectorAll(".photo-select:checked")).map((el) => el.value);
  }
  function updateBulkBar() {
    const ids = selectedIds();
    bulkBar.hidden = ids.length === 0;
    if (ids.length) bulkCount.textContent = `${ids.length} selected`;
  }
  document.querySelectorAll(".photo-select").forEach((cb) => cb.addEventListener("change", updateBulkBar));

  bulkBar?.querySelectorAll("[data-action]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const ids = selectedIds();
      if (!ids.length) return;
      const action = btn.getAttribute("data-action");
      if (action === "delete" && !confirm(`Delete ${ids.length} photo(s)? This cannot be undone.`)) return;
      document.getElementById("bulkAction").value = action;
      document.getElementById("bulkIds").value = ids.join(",");
      bulkForm.submit();
    });
  });
})();
