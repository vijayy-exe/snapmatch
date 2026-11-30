// Full screen photo viewer: tap a thumbnail to open, swipe or arrow keys to move
// between photos, Download saves the original quality file, Share uses the Web
// Share API where the browser supports it (falls back to sharing the page link).
(function () {
  const thumbs = Array.from(document.querySelectorAll(".thumb-btn"));
  if (!thumbs.length) return;

  const viewer = document.getElementById("viewer");
  const stage = document.getElementById("viewerStage");
  const img = document.getElementById("viewerImg");
  const closeBtn = document.getElementById("viewerClose");
  const dlBtn = document.getElementById("viewerDownload");
  const shareBtn = document.getElementById("viewerShare");
  let current = 0;

  function show() {
    const t = thumbs[current];
    img.src = t.dataset.full;
    img.alt = t.querySelector("img").alt;
  }
  function open(i) {
    current = i;
    show();
    viewer.hidden = false;
    document.body.style.overflow = "hidden";
  }
  function close() {
    viewer.hidden = true;
    document.body.style.overflow = "";
  }
  function next() {
    current = (current + 1) % thumbs.length;
    show();
  }
  function prev() {
    current = (current - 1 + thumbs.length) % thumbs.length;
    show();
  }

  thumbs.forEach((btn, i) => btn.addEventListener("click", () => open(i)));
  closeBtn.addEventListener("click", close);
  viewer.addEventListener("click", (e) => {
    if (e.target === viewer) close();
  });
  document.addEventListener("keydown", (e) => {
    if (viewer.hidden) return;
    if (e.key === "Escape") close();
    if (e.key === "ArrowRight") next();
    if (e.key === "ArrowLeft") prev();
  });

  let touchStartX = null;
  stage.addEventListener(
    "touchstart",
    (e) => {
      touchStartX = e.touches[0].clientX;
    },
    { passive: true }
  );
  stage.addEventListener(
    "touchend",
    (e) => {
      if (touchStartX === null) return;
      const dx = e.changedTouches[0].clientX - touchStartX;
      if (Math.abs(dx) > 40) (dx < 0 ? next : prev)();
      touchStartX = null;
    },
    { passive: true }
  );

  dlBtn.addEventListener("click", () => {
    const a = document.createElement("a");
    a.href = thumbs[current].dataset.dl;
    a.download = "";
    document.body.appendChild(a);
    a.click();
    a.remove();
  });

  if (navigator.share) {
    shareBtn.hidden = false;
    shareBtn.addEventListener("click", async () => {
      const url = thumbs[current].dataset.full;
      try {
        const resp = await fetch(url);
        const blob = await resp.blob();
        const file = new File([blob], "photo.jpg", { type: blob.type || "image/jpeg" });
        if (navigator.canShare && navigator.canShare({ files: [file] })) {
          await navigator.share({ files: [file], title: document.title });
          return;
        }
      } catch (e) {
        // fall through to sharing the page link instead
      }
      try {
        await navigator.share({ url: location.href, title: document.title });
      } catch (e) {
        // user cancelled, or sharing failed with nothing else to fall back to
      }
    });
  }
})();
