// Upload photos in batches of 5, show progress, support drag and drop, then poll status.json.
(function () {
  const form = document.getElementById("upload");
  if (!form) return;
  const input = form.querySelector('input[type="file"]');
  const drop = document.getElementById("drop");
  const preview = document.getElementById("uploadPreview");
  const progress = form.querySelector(".progress");
  const bar = form.querySelector(".bar");
  const ptext = form.querySelector(".ptext");
  const submitBtn = form.querySelector("button");
  const BATCH_SIZE = 5;
  let selectedFiles = [];

  function renderPreview() {
    if (!preview) return;
    preview.innerHTML = "";
    preview.hidden = selectedFiles.length === 0;
    selectedFiles.forEach((file, i) => {
      const fig = document.createElement("figure");
      const img = document.createElement("img");
      img.src = URL.createObjectURL(file);
      img.alt = file.name;
      img.onload = () => URL.revokeObjectURL(img.src);
      const remove = document.createElement("button");
      remove.type = "button";
      remove.className = "preview-remove";
      remove.setAttribute("aria-label", "Remove " + file.name);
      remove.textContent = "×";
      remove.addEventListener("click", () => {
        selectedFiles.splice(i, 1);
        renderPreview();
      });
      fig.appendChild(img);
      fig.appendChild(remove);
      preview.appendChild(fig);
    });
    if (preview.previousElementSibling && preview.previousElementSibling.classList.contains("preview-count")) {
      preview.previousElementSibling.remove();
    }
    if (selectedFiles.length) {
      const count = document.createElement("p");
      count.className = "small muted preview-count";
      count.textContent = `${selectedFiles.length} photo${selectedFiles.length === 1 ? "" : "s"} chosen`;
      preview.before(count);
    }
  }

  function setSelectedFiles(files) {
    selectedFiles = files.filter((f) => f.type.startsWith("image/") || !f.type);
    renderPreview();
  }

  function chunk(arr, size) {
    const out = [];
    for (let i = 0; i < arr.length; i += size) out.push(arr.slice(i, i + size));
    return out;
  }

  function setProgress(done, total, errors) {
    progress.hidden = false;
    const pct = total ? Math.round((done / total) * 100) : 0;
    bar.style.width = pct + "%";
    ptext.textContent = errors
      ? `${done} / ${total} uploaded (${errors} error${errors === 1 ? "" : "s"})`
      : `${done} / ${total} uploaded`;
  }

  async function uploadBatch(files) {
    const fd = new FormData();
    for (const f of files) fd.append("files", f);
    const res = await fetch(form.action, {
      method: "POST",
      body: fd,
      headers: { Accept: "application/json" },
    });
    if (!res.ok) throw new Error("Upload failed");
    return res.json();
  }

  async function pollStatus() {
    const statsEl = document.getElementById("stats");
    if (!statsEl) return;
    const url = statsEl.dataset.url;
    while (true) {
      let data;
      try {
        const res = await fetch(url, { headers: { Accept: "application/json" } });
        data = await res.json();
      } catch (e) {
        break;
      }
      for (const [key, value] of Object.entries(data)) {
        const el = statsEl.querySelector(`[data-k="${key}"]`);
        if (el) el.textContent = value;
      }
      if (!data.pending) {
        location.reload();
        break;
      }
      await new Promise((r) => setTimeout(r, 3000));
    }
  }

  async function handleFiles(files) {
    if (!files.length) return;
    submitBtn.disabled = true;
    let done = 0;
    let errors = 0;
    setProgress(0, files.length, 0);
    for (const batch of chunk(files, BATCH_SIZE)) {
      try {
        const result = await uploadBatch(batch);
        done += result.saved || 0;
        errors += (result.rejected || []).length;
      } catch (e) {
        errors += batch.length;
      }
      setProgress(done + errors, files.length, errors);
    }
    submitBtn.disabled = false;
    selectedFiles = [];
    renderPreview();
    pollStatus();
  }

  input.addEventListener("change", () => setSelectedFiles(Array.from(input.files)));

  form.addEventListener("submit", (e) => {
    e.preventDefault();
    handleFiles(selectedFiles);
  });

  if (drop) {
    ["dragover", "dragenter"].forEach((evt) =>
      drop.addEventListener(evt, (e) => {
        e.preventDefault();
        drop.classList.add("dragover");
      })
    );
    ["dragleave", "dragend", "drop"].forEach((evt) =>
      drop.addEventListener(evt, () => drop.classList.remove("dragover"))
    );
    drop.addEventListener("drop", (e) => {
      e.preventDefault();
      setSelectedFiles(Array.from(e.dataTransfer.files));
    });
  }
})();
