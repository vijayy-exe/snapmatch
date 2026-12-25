// Guest gallery (G5 to G9, docs/13, docs/14). The token lives only in the URL fragment and in
// localStorage, never in an address sent to a server. Every API call carries it in the
// X-Guest-Token header instead.
(function () {
  "use strict";

  const { t, apply, offer, onChange } = window.guestLang;
  const $ = (id) => document.getElementById(id);
  const icon = (name, cls) => `<svg class="icon ${cls || ""}" aria-hidden="true"><use href="#icon-${name}"></use></svg>`;
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");
  const isIos = /iPad|iPhone|iPod/.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);

  const store = {
    get(key) { try { return localStorage.getItem(key); } catch (e) { return null; } },
    set(key, value) { try { localStorage.setItem(key, value); } catch (e) { /* private mode */ } },
    drop(key) { try { localStorage.removeItem(key); } catch (e) { /* private mode */ } },
  };
  const TOKEN_KEY = "snapmatch-current-token";
  const EVENT_KEY = "snapmatch-last-event";

  apply();

  let token = (/[#&]g=([^&]+)/.exec(location.hash) || [])[1];
  if (token) store.set(TOKEN_KEY, token);
  else token = store.get(TOKEN_KEY);

  const root = $("galleryRoot");
  const skeleton = $("gallerySkeleton");
  const grid = $("photoGrid");
  const mineGrid = $("mineGrid");
  const ask = $("candidatesStep");

  function api(path, opts) {
    opts = opts || {};
    opts.headers = Object.assign({ "X-Guest-Token": token || "" }, opts.headers || {});
    return fetch(path, opts);
  }
  // An error reply we do not read must still be released: with Cache-Control: no-store
  // the browser keeps it open otherwise (found 24 Dec 2026: the gallery's 404 never ended).
  function drop(res) {
    try { if (res && res.body && !res.bodyUsed) res.body.cancel(); } catch (e) { /* old browser */ }
    return res;
  }
  function post(path, fields) {
    return api(path, { method: "POST", body: new URLSearchParams(fields || {}) });
  }
  const oops = () => window.showToast(t("error_try_again"), "error", { dismiss: t("close") });

  // ---------- The gallery is over, one way or another ----------
  let finished = false;
  function finish(kind) {
    finished = true;
    clearTimeout(pollTimer);
    ["menuSheet", "notMeSheet", "downloadSheet", "deleteSheet", "saveLinkSheet", "addSheet"].forEach(window.closeSheet);
    closeViewer();
    skeleton.hidden = true;
    root.hidden = true;
    ask.hidden = true;
    $("galleryGone").hidden = false;
    const eventId = store.get(EVENT_KEY);
    if (kind !== "closed") {
      // Otherwise the welcome page would keep offering this same dead link.
      if (store.get(TOKEN_KEY) === token) store.drop(TOKEN_KEY);
      if (eventId) store.drop("snapmatch-guest-" + eventId);
    }
    const draw = () => {
      $("goneTitle").textContent = t({ gone: "g5_gone_title", closed: "g5_closed_title", deleted: "g8_delete_done" }[kind]);
      $("goneBody").textContent = t({
        gone: eventId ? "g5_gone_body" : "g5_gone_scan", closed: "g5_closed_body", deleted: "g8_delete_done_body",
      }[kind]);
    };
    const action = $("goneAction");
    action.hidden = kind !== "gone" || !eventId;
    if (eventId) action.href = "/e/" + eventId;
    draw();
    onChange(draw);
  }

  // ---------- Feed ----------
  const photos = new Map(); // id -> item, everything on show
  let waiting = [];         // new photos held back behind the "3 new photos" button
  let cursor = 0;
  let etag = null;
  let info = {};
  let link = "";
  let failures = 0;
  let pollTimer = null;
  let edgeMode = false; // talking to the edge (docs/20-edge.md), not the laptop
  let edgeQuiet = 0;    // edge polls in a row with nothing new: 15 s grows to 60 s
  let polling = false;
  let pollAgain = false;
  let loaded = false;
  let lastPoll = 0;
  const SEEN_KEY = "snapmatch-seen-" + (token || "").slice(0, 12);
  const seenBefore = store.get(SEEN_KEY) === null ? null : Number(store.get(SEEN_KEY));

  // full: ask for every photo again. Used after anything that changes which photos are ours,
  // and when a picture stops loading (its signed address is only good for a day or two).
  async function refresh(full) {
    if (finished) return;
    if (polling) { pollAgain = pollAgain || (full ? "full" : "some"); return; }
    polling = true;
    lastPoll = Date.now();
    try {
      if (full) { cursor = 0; etag = null; }
      const asked = cursor;
      const res = await api(`/api/g/feed?since=${cursor}`, etag ? { headers: { "If-None-Match": etag } } : {});
      if (res.status === 401 || res.status === 404) { drop(res); return finish("gone"); }
      if (res.status === 410) { drop(res); return finish("closed"); }
      edgeQuiet = res.status === 304 ? edgeQuiet + 1 : 0;
      if (res.status !== 304) {
        if (!res.ok) { drop(res); throw new Error("feed " + res.status); }
        etag = res.headers.get("ETag");
        const body = await res.json();
        const missing = take(body, asked, full);
        if (missing && asked > 0) pollAgain = "full";
      }
      failures = 0;
      $("offlineBanner").hidden = true;
    } catch (e) {
      failures++;
      if (failures >= (loaded ? 3 : 1)) showOffline();
      if (failures >= 2 && window.snapRelocate && token) {
        // The laptop may have moved to a new internet address: ask the relay.
        let relay = "";
        try { relay = link ? new URL(link).origin : ""; } catch (err) { /* no link yet */ }
        window.snapRelocate(relay, (info && info.public_id) || store.get(EVENT_KEY), "/g#g=" + token);
      }
    } finally {
      polling = false;
    }
    if (pollAgain) {
      const again = pollAgain;
      pollAgain = false;
      await refresh(again === "full");
    }
  }

  function take(body, asked, full) {
    info = body.event || {};
    link = body.link || "";
    cursor = body.cursor;
    if (info.public_id) {
      store.set(EVENT_KEY, info.public_id);
      store.set("snapmatch-guest-" + info.public_id, JSON.stringify({ token }));
    }
    if (info.accent) {
      document.documentElement.style.setProperty("--accent", info.accent);
      document.documentElement.style.setProperty("--on-accent", info.on_accent);
    }
    document.title = info.name || document.title;
    $("madeWith").hidden = !info.footer;
    offer(!!info.tamil);

    // `ids` is every photo that is ours right now. One can leave: somebody else turned out to
    // be nearer to that face, or the organiser hid it.
    const live = new Set(body.ids || []);
    for (const id of Array.from(photos.keys())) if (!live.has(id)) photos.delete(id);
    waiting = waiting.filter((it) => live.has(it.id));
    const fresh = [];
    for (const it of body.items) {
      if (photos.has(it.id)) {
        // Same photo, newer signed addresses.
        photos.set(it.id, Object.assign(photos.get(it.id), it));
      } else {
        const held = waiting.find((w) => w.id === it.id);
        if (held) Object.assign(held, it);
        else fresh.push(it);
      }
    }
    if (loaded && asked > 0) fresh.forEach((it) => { it.isNew = true; });
    else if (seenBefore !== null && !full) fresh.forEach((it) => { it.isNew = it.seq > seenBefore; });

    if (photos.size === 0 || full) {
      fresh.concat(full ? waiting : []).forEach((it) => photos.set(it.id, it));
      if (full) waiting = [];
    } else {
      waiting = waiting.concat(fresh);
    }
    store.set(SEEN_KEY, String(cursor));

    drawNotices(body);
    if (info.guest_uploads) loadMine();
    $("addPhotosBtn").hidden = !info.guest_uploads;
    draw();
    if (!loaded) {
      loaded = true;
      skeleton.hidden = true;
      if (ask.hidden) root.hidden = false; // otherwise finishAsking() shows it
      maybeOfferSave();
    }
    let known = 0;
    live.forEach((id) => { if (photos.has(id) || waiting.some((w) => w.id === id)) known++; });
    return known < live.size;
  }

  function showOffline() {
    const el = $("offlineBanner");
    el.className = "banner banner-warning";
    el.hidden = false;
    if (!loaded && ask.hidden) { // nothing to show yet, but do not leave a grey page
      skeleton.hidden = true;
      root.hidden = false;
      $("bottomBar").hidden = true;
    }
  }

  function schedule() {
    clearTimeout(pollTimer);
    if (finished) return;
    if (document.hidden && hiddenAt && Date.now() - hiddenAt > 30 * 60 * 1000) return; // resumes on return
    let delay = document.hidden ? 60000 : 10000;
    if (edgeMode) {
      // Every poll costs from a shared daily allowance on the edge: 15 s growing to 60 s,
      // and none at all while the page is hidden (wakeUp polls again on return).
      if (document.hidden) return;
      delay = Math.min(60000, 15000 * Math.pow(1.5, edgeQuiet));
    }
    if (failures) delay = Math.min(60000, 5000 * Math.pow(2, failures));
    pollTimer = setTimeout(async () => { await refresh(); schedule(); }, delay);
  }
  let hiddenAt = null;
  async function wakeUp() {
    if (Date.now() - lastPoll > 3000) await refresh();
    schedule();
  }
  document.addEventListener("visibilitychange", () => {
    hiddenAt = document.hidden ? Date.now() : null;
    if (document.hidden) schedule(); else wakeUp();
  });
  window.addEventListener("focus", wakeUp);
  window.addEventListener("online", wakeUp);

  // ---------- Drawing ----------
  const BATCH = 30;
  const tiles = new Map(); // id -> element, reused so nothing flickers when the list changes
  let tab = "all";
  let shown = [];
  let drawn = 0;

  function draw() {
    const all = Array.from(photos.values()).sort((a, b) => b.seq - a.seq); // newest first
    const guests = all.filter((it) => it.source === "guest");
    const both = guests.length > 0 && guests.length < all.length;
    const tabs = $("sourceTabs");
    tabs.querySelector('[data-tab="photographer"]').hidden = !both;
    tabs.querySelector('[data-tab="guests"]').hidden = !both;
    tabs.querySelector('[data-tab="mine"]').hidden = !mine.length;
    tabs.hidden = !both && !mine.length;
    if (tabs.querySelector(`[data-tab="${tab}"]`).hidden) {
      tab = "all";
      tabs.querySelectorAll("button").forEach((b) => {
        b.classList.toggle("active", b.dataset.tab === "all");
        b.setAttribute("aria-selected", b.dataset.tab === "all" ? "true" : "false");
      });
    }
    shown = tab === "guests" ? guests : tab === "photographer" ? all.filter((it) => it.source !== "guest") : all;
    for (const id of Array.from(tiles.keys())) if (!photos.has(id)) tiles.delete(id);

    const onMine = tab === "mine";
    grid.hidden = onMine;
    mineGrid.hidden = !onMine;
    drawn = Math.max(BATCH, Math.min(drawn, shown.length));
    grid.replaceChildren(...shown.slice(0, drawn).map(tileFor));
    leadPhoto();
    watchEnd();

    const total = photos.size + waiting.length;
    $("galleryTitle").textContent = $("barName").textContent = info.name || "";
    $("galleryCount").textContent = total === 1 ? t("g5_count_one") : total ? t("g5_count", { count: total }) : "";
    $("downloadAllBtn").hidden = total === 0;
    $("bottomBar").hidden = total === 0 && !info.guest_uploads;
    const empty = $("galleryEmpty");
    empty.hidden = total > 0 || onMine || !loadedOnce();
    empty.querySelector(".empty-title").textContent = t("g5_empty_title");
    empty.querySelector("p").textContent = t("g5_empty_body");
    $("newPill").hidden = !waiting.length;
    $("newPillBtn").textContent = waiting.length === 1 ? t("g5_new_photo") : t("g5_new_photos", { count: waiting.length });
    if (!viewer.hidden) syncViewer();
  }
  const loadedOnce = () => loaded || cursor > 0 || !!info.public_id;

  // On a phone the newest photo opens the album at full width, where a 400 px thumbnail looks
  // soft. The thumbnail shows first; the larger picture replaces it only once it has arrived.
  function leadPhoto() {
    const item = shown[0];
    const el = item && tiles.get(item.id);
    if (!el || el.dataset.lead || !matchMedia("(max-width: 699px)").matches) return;
    el.dataset.lead = "1";
    const big = new Image();
    big.onload = () => { const img = el.querySelector("img"); if (img && photos.has(item.id)) img.src = big.src; };
    big.src = item.web;
  }

  function tileFor(item, index) {
    let el = tiles.get(item.id);
    if (!el) {
      el = document.createElement("button");
      el.type = "button";
      el.className = "tile";
      el.dataset.photo = item.id;
      el.style.setProperty("--ratio", item.w && item.h ? Math.min(2.4, Math.max(0.55, item.w / item.h)).toFixed(3) : "1");
      const img = document.createElement("img");
      img.alt = "";
      img.decoding = "async";
      img.loading = index < 12 ? "eager" : "lazy";
      loadThumb(img, el, item);
      el.appendChild(img);
      tiles.set(item.id, el);
    }
    const dot = el.querySelector(".new-dot");
    if (item.isNew && !dot) el.insertAdjacentHTML("beforeend", '<span class="new-dot"></span>');
    else if (!item.isNew && dot) dot.remove();
    el.setAttribute("aria-label", t("g5_photo_n", { n: index + 1, total: shown.length }) + (item.isNew ? ", " + t("g5_new") : ""));
    return el;
  }

  // Weak signal at a venue drops single pictures all the time. Try again a few times, then
  // ask the server for fresh addresses, before giving up on one.
  const RETRY_MS = [1500, 4000, 10000, 25000];
  function loadThumb(img, el, item) {
    let attempt = 0;
    img.addEventListener("load", () => { img.classList.add("loaded"); el.classList.remove("failed"); });
    img.addEventListener("error", () => {
      if (!photos.has(item.id)) return;
      if (attempt >= RETRY_MS.length) { el.classList.add("failed"); return; }
      const wait = RETRY_MS[attempt++];
      setTimeout(async () => {
        if (!photos.has(item.id)) return;
        if (attempt === 2) await refresh(true);
        img.src = item.thumb + (item.thumb.includes("?") ? "&" : "?") + "r=" + attempt;
      }, wait);
    });
    img.src = item.thumb;
  }

  let endWatcher = null;
  function watchEnd() {
    if (endWatcher) endWatcher.disconnect();
    if (drawn >= shown.length || !grid.lastElementChild) return;
    endWatcher = new IntersectionObserver((entries) => {
      if (!entries.some((e) => e.isIntersecting)) return;
      const from = drawn;
      drawn = Math.min(shown.length, drawn + BATCH);
      grid.append(...shown.slice(from, drawn).map((it, i) => tileFor(it, from + i)));
      watchEnd();
    }, { rootMargin: "800px" });
    endWatcher.observe(grid.lastElementChild);
  }

  $("sourceTabs").addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-tab]");
    if (!btn) return;
    tab = btn.dataset.tab;
    drawn = 0;
    draw();
  });
  $("newPillBtn").addEventListener("click", () => {
    waiting.forEach((it) => photos.set(it.id, it));
    waiting = [];
    draw();
    window.scrollTo({ top: 0, behavior: reduced.matches ? "auto" : "smooth" });
  });
  new IntersectionObserver((entries) => {
    $("galleryBar").classList.toggle("stuck", !entries[0].isIntersecting);
  }, { rootMargin: "-60px 0px 0px 0px" }).observe($("galleryTitle"));

  function drawNotices(body) {
    const pending = body.processing ? body.processing.pending : 0;
    const busy = $("processingBanner");
    busy.hidden = pending <= 50;
    busy.className = "banner";
    busy.querySelector("span").textContent = t("g5_processing_backlog", { count: pending });
    const n = body.candidates || 0;
    const until = Number(store.get("snapmatch-help-find-" + info.public_id) || 0);
    $("helpFindBanner").hidden = !n || Date.now() < until || !ask.hidden;
    $("helpFindText").textContent = n === 1 ? t("g9_help_body_one") : t("g9_help_body", { count: n });
    drawEdge(body.edge);
  }

  // The edge (docs/20-edge.md): the selfie may still be waiting for the organiser's laptop.
  function drawEdge(edge) {
    const el = $("edgeBanner");
    edgeMode = !!edge;
    if (!edge) { el.hidden = true; return; }
    const waiting = edge.state === "received" || edge.state === "checking";
    let key = null;
    if (waiting) key = edge.laptop_online ? "edge_received" : "edge_offline";
    else if (edge.state === "no_face") key = "edge_no_face";
    else if (edge.state === "failed" || edge.state === "expired") key = "edge_failed";
    else if (edge.state === "no_match" && photos.size === 0) key = "edge_no_match";
    el.hidden = !key;
    if (!key) return;
    el.className = "banner" + (waiting && !edge.laptop_online ? " banner-warning" : "");
    $("edgeText").textContent = t(key);
    const retake = $("edgeRetake");
    retake.hidden = !(edge.state === "no_face" || edge.state === "failed" || edge.state === "expired");
    retake.textContent = t("edge_retake");
    if (info && info.public_id) retake.href = "/e/" + info.public_id + "#again";
  }

  // ---------- G6: one photo, full screen ----------
  const viewer = $("viewer");
  const stage = $("viewerStage");
  const viewerImg = $("viewerImg");
  let current = null; // photo id, so a photo arriving or leaving never swaps what is on screen

  grid.addEventListener("click", (e) => {
    const tile = e.target.closest(".tile");
    if (tile) openViewer(Number(tile.dataset.photo));
  });

  function openViewer(id) {
    current = id;
    viewer.hidden = false;
    viewer.classList.remove("chrome-hidden");
    window.dialogLayer.push(viewer, closeViewer);
    // So the phone's Back button closes the photo instead of leaving the gallery.
    history.pushState({ viewer: true }, "", location.href);
    showCurrent();
  }
  function closeViewer(fromBack) {
    if (viewer.hidden) return;
    viewer.hidden = true;
    window.dialogLayer.pop(viewer);
    if (fromBack !== true && history.state && history.state.viewer) history.back();
    tiles.get(current)?.focus({ preventScroll: true });
    tiles.get(current)?.scrollIntoView({ block: "nearest" });
  }
  window.addEventListener("popstate", () => closeViewer(true));
  $("viewerClose").addEventListener("click", () => closeViewer());

  const place = () => shown.findIndex((it) => it.id === current);
  function showCurrent() {
    const at = place();
    const item = shown[at];
    if (!item) return closeViewer();
    viewerImg.style.transform = "";
    viewerImg.src = item.web;
    viewerImg.alt = t("g5_photo_n", { n: at + 1, total: shown.length });
    $("viewerCounter").textContent = `${at + 1} / ${shown.length}`;
    $("viewerPrev").disabled = at === 0;
    $("viewerNext").disabled = at === shown.length - 1;
    if (item.isNew) { item.isNew = false; tiles.get(item.id)?.querySelector(".new-dot")?.remove(); }
    [shown[at + 1], shown[at - 1]].forEach((near) => { if (near) new Image().src = near.web; });
    if (at >= drawn - 3 && drawn < shown.length) { drawn = Math.min(shown.length, drawn + BATCH); draw(); }
  }
  function syncViewer() {
    const at = place();
    if (at < 0) return closeViewer();
    $("viewerCounter").textContent = `${at + 1} / ${shown.length}`;
    $("viewerPrev").disabled = at === 0;
    $("viewerNext").disabled = at === shown.length - 1;
  }
  function step(by) {
    const next = shown[place() + by];
    if (!next) return false;
    current = next.id;
    showCurrent();
    return true;
  }
  $("viewerPrev").addEventListener("click", () => step(-1));
  $("viewerNext").addEventListener("click", () => step(1));
  document.addEventListener("keydown", (e) => {
    if (viewer.hidden) return;
    if (e.key === "ArrowLeft") step(-1);
    if (e.key === "ArrowRight") step(1);
  });
  let brokenOnce = null;
  viewerImg.addEventListener("error", async () => {
    if (viewer.hidden || brokenOnce === current) return;
    brokenOnce = current;
    await refresh(true);
    if (!viewer.hidden) showCurrent();
  });

  // Swipe: the photo follows the finger. Two fingers, or a zoomed-in page, belong to the browser.
  let drag = null;
  let swiped = false;
  const zoomed = () => window.visualViewport && window.visualViewport.scale > 1.05;
  stage.addEventListener("touchstart", (e) => {
    drag = e.touches.length === 1 && !zoomed() ? { x: e.touches[0].clientX, y: e.touches[0].clientY, dx: 0 } : null;
    viewerImg.classList.remove("settle");
  }, { passive: true });
  stage.addEventListener("touchmove", (e) => {
    if (!drag || e.touches.length > 1) { drag = null; viewerImg.style.transform = ""; return; }
    drag.dx = e.touches[0].clientX - drag.x;
    const edge = (drag.dx > 0 && place() === 0) || (drag.dx < 0 && place() === shown.length - 1);
    viewerImg.style.transform = `translateX(${edge ? drag.dx / 4 : drag.dx}px)`;
  }, { passive: true });
  stage.addEventListener("touchend", (e) => {
    if (!drag) return;
    const dx = drag.dx;
    const dy = e.changedTouches[0].clientY - drag.y;
    drag = null;
    swiped = Math.abs(dx) > 10;
    if (Math.abs(dx) > 50 && step(dx < 0 ? 1 : -1)) return;
    viewerImg.classList.add("settle");
    viewerImg.style.transform = "";
    if (dy > 110 && Math.abs(dx) < 50) closeViewer();
  });
  stage.addEventListener("click", () => {
    if (swiped) { swiped = false; return; }
    viewer.classList.toggle("chrome-hidden");
  });

  // ---------- Save, share, not me ----------
  function saveBlob(blob, name) {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = name;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 60000);
  }
  async function fetchPhoto(item, best) {
    const res = await fetch(best && item.original ? item.original : item.web);
    if (!res.ok) { drop(res); throw new Error("photo " + res.status); }
    return new File([await res.blob()], `photo-${item.id}.jpg`, { type: "image/jpeg" });
  }
  async function shareFile(file) { // true when the phone took it, or the guest changed their mind
    if (!navigator.canShare || !navigator.canShare({ files: [file] })) return false;
    try {
      await navigator.share({ files: [file] });
      return true;
    } catch (e) {
      return e.name === "AbortError";
    }
  }
  async function busyWhile(btn, work) {
    if (btn.disabled) return;
    btn.disabled = true;
    try { await work(); } catch (e) {
      window.showToast(t("g6_save_failed"), "error", { dismiss: t("close") });
    } finally { btn.disabled = false; }
  }
  const [saveBtn, shareBtn, notMeBtn] = viewer.querySelectorAll(".actions .viewer-action");
  saveBtn.addEventListener("click", () => busyWhile(saveBtn, async () => {
    const file = await fetchPhoto(shown[place()], true);
    // On an iPhone a download lands in Files. The share sheet has "Save Image", which is Photos.
    if (isIos && await shareFile(file)) return;
    saveBlob(file, file.name);
    window.showToast(t("g6_saved"), "success");
  }));
  shareBtn.addEventListener("click", () => busyWhile(shareBtn, async () => {
    const file = await fetchPhoto(shown[place()]);
    if (await shareFile(file)) return;
    // No sharing here. Never copy this page's address instead: it opens the whole gallery.
    saveBlob(file, file.name);
    window.showToast(t("g6_share_saved"), "info");
  }));
  notMeBtn.addEventListener("click", async () => {
    const at = place();
    const item = shown[at];
    if (!item) return;
    const next = shown[at + 1] || shown[at - 1];
    photos.delete(item.id);
    if (next) current = next.id;
    draw();
    if (next) showCurrent();
    let res = null;
    try { res = await post(`/api/g/hide/${item.id}`); } catch (e) { /* offline */ }
    if (!res || !res.ok) {
      photos.set(item.id, item);
      draw();
      return oops();
    }
    window.showToast(t("g6_not_me_undo"), "info", {
      action: t("g6_undo"),
      onAction: async () => {
        try { await post(`/api/g/unhide/${item.id}`); } catch (e) { return oops(); }
        refresh(true);
      },
    });
    refresh(true); // a "Not me" also takes that lookalike out of the other photos
  });

  // ---------- G7: download all ----------
  const size = (bytes) => bytes >= 1e9 ? (bytes / 1e9).toFixed(1) + " GB" : Math.max(1, Math.round(bytes / 1e6)) + " MB";
  let zipBusy = false;
  function drawDownload() {
    const body = $("downloadSheetBody");
    if (zipBusy) return;
    const total = photos.size + waiting.length;
    body.innerHTML = `
      <p class="text-muted" id="zipSummary">${total === 1 ? t("g5_count_one") : t("g5_count", { count: total })}</p>
      <div class="size-list">
        <button type="button" class="btn" data-size="web"><span>${t("g7_phone_size")}</span><span data-bytes="web"></span></button>
        ${info.allow_original ? `<button type="button" class="btn btn-secondary" data-size="original"><span>${t("g7_original")}</span><span data-bytes="original"></span></button>` : ""}
      </div>
      <div id="zipProgress" role="status" hidden><div class="progress-bar"><div class="fill"></div></div><p class="progress-text"></p></div>
      <p class="text-small text-muted" id="zipNote">${isIos ? t("g7_iphone_note") : t("g7_zip_note")}</p>`;
    api("/api/g/zip-info").then((res) => (res.ok ? res.json() : null)).then((zip) => {
      if (!zip) return;
      for (const [key, bytes] of Object.entries(zip.bytes)) {
        const el = body.querySelector(`[data-bytes="${key}"]`);
        if (el) el.textContent = size(bytes);
      }
      if ((zip.bytes.original || 0) > 300e6) $("zipNote").textContent += " " + t("g7_big_note");
    }).catch(() => { /* the sizes are a courtesy */ });
  }
  $("downloadSheet").addEventListener("sheet:open", drawDownload);
  $("downloadSheetBody").addEventListener("click", (e) => {
    const btn = e.target.closest("[data-size]");
    if (btn && !zipBusy) downloadZip(btn.dataset.size);
  });

  // On the edge (docs/20-edge.md) the zip is made here on the phone, 50 photos per file:
  // the free Worker has about 10 ms of CPU per request, far too little to zip.
  const CRC_TABLE = (() => {
    const tbl = new Uint32Array(256);
    for (let n = 0; n < 256; n++) {
      let c = n;
      for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
      tbl[n] = c >>> 0;
    }
    return tbl;
  })();
  function crc32(bytes) {
    let c = 0xffffffff;
    for (let i = 0; i < bytes.length; i++) c = CRC_TABLE[(c ^ bytes[i]) & 0xff] ^ (c >>> 8);
    return (c ^ 0xffffffff) >>> 0;
  }
  function storedZip(files) { // JPEGs do not shrink, so "stored" (no compression) is right
    const enc = new TextEncoder();
    const parts = [];
    const central = [];
    let offset = 0;
    for (const f of files) {
      const name = enc.encode(f.name);
      const crc = crc32(f.data);
      const local = new DataView(new ArrayBuffer(30));
      [[0, 0x04034b50, 4], [4, 20, 2], [12, 0x21, 2], [14, crc, 4], [18, f.data.length, 4], [22, f.data.length, 4], [26, name.length, 2]]
        .forEach(([at, v, n]) => (n === 4 ? local.setUint32(at, v, true) : local.setUint16(at, v, true)));
      parts.push(local.buffer, name, f.data);
      const dir = new DataView(new ArrayBuffer(46));
      [[0, 0x02014b50, 4], [4, 20, 2], [6, 20, 2], [14, 0x21, 2], [16, crc, 4], [20, f.data.length, 4], [24, f.data.length, 4], [28, name.length, 2], [42, offset, 4]]
        .forEach(([at, v, n]) => (n === 4 ? dir.setUint32(at, v, true) : dir.setUint16(at, v, true)));
      central.push(dir.buffer, name);
      offset += 30 + name.length + f.data.length;
    }
    const size = central.reduce((a, b) => a + b.byteLength, 0);
    const end = new DataView(new ArrayBuffer(22));
    end.setUint32(0, 0x06054b50, true);
    end.setUint16(8, files.length, true);
    end.setUint16(10, files.length, true);
    end.setUint32(12, size, true);
    end.setUint32(16, offset, true);
    return new Blob(parts.concat(central, [end.buffer]), { type: "application/zip" });
  }
  async function zipOnPhone(text) {
    const all = Array.from(photos.values()).concat(waiting);
    const base = (info.name || "photos").replace(/[^A-Za-z0-9]+/g, "-").replace(/^-|-$/g, "") || "photos";
    const BATCH = 50;
    let got = 0;
    for (let start = 0, part = 1; start < all.length; start += BATCH, part++) {
      const files = [];
      for (const it of all.slice(start, start + BATCH)) {
        let res = await fetch(it.web);
        if (res.status === 403) { drop(res); await refresh(true); res = await fetch((photos.get(it.id) || it).web); }
        if (!res.ok) { drop(res); continue; }
        const data = new Uint8Array(await res.arrayBuffer());
        got += data.length;
        files.push({ name: `${base}-${String(start + files.length + 1).padStart(3, "0")}.jpg`, data });
        text.textContent = t("g7_received", { size: size(got) });
      }
      if (files.length) saveBlob(storedZip(files), all.length > BATCH ? `${base}-part${part}.zip` : `${base}.zip`);
    }
  }

  async function downloadZip(which) {
    const buttons = $("downloadSheetBody").querySelectorAll("[data-size]");
    const box = $("zipProgress");
    const bar = box.querySelector(".progress-bar");
    const text = box.querySelector(".progress-text");
    zipBusy = true;
    buttons.forEach((b) => { b.disabled = true; });
    box.hidden = false;
    bar.classList.add("indeterminate");
    text.textContent = t("g7_starting");
    if (edgeMode) {
      try {
        await zipOnPhone(text);
        window.closeSheet("downloadSheet");
        window.showToast(t("g7_done"), "success");
      } catch (e) {
        bar.classList.remove("indeterminate");
        text.textContent = t("g7_error");
      }
      zipBusy = false;
      buttons.forEach((b) => { b.disabled = false; });
      return;
    }
    try {
      let res;
      for (let attempt = 0; ; attempt++) {
        res = await api(`/api/g/zip?size=${which}`);
        if (res.status !== 202) break;
        if (attempt >= 120) throw new Error("busy");
        text.textContent = t("g7_preparing", { position: (await res.json()).position });
        await new Promise((r) => setTimeout(r, 2500));
      }
      if (!res.ok) { drop(res); throw new Error("zip " + res.status); }
      const reader = res.body.getReader();
      const parts = [];
      let got = 0;
      let lastDrawn = 0;
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        parts.push(value);
        got += value.length;
        if (Date.now() - lastDrawn > 200) { lastDrawn = Date.now(); text.textContent = t("g7_received", { size: size(got) }); }
      }
      saveBlob(new Blob(parts, { type: "application/zip" }), `${(info.name || "photos").replace(/[^A-Za-z0-9]+/g, "-").replace(/^-|-$/g, "") || "photos"}.zip`);
      window.closeSheet("downloadSheet");
      window.showToast(t("g7_done"), "success");
    } catch (e) {
      bar.classList.remove("indeterminate");
      text.textContent = t("g7_error");
    }
    zipBusy = false;
    buttons.forEach((b) => { b.disabled = false; });
  }

  // ---------- Save my link ----------
  // `link` goes through the relay when there is one, so it still works after the laptop
  // restarts. The address in this browser may not.
  const galleryLink = () => link || location.origin + "/g#g=" + token;
  const SAVE_KEY = "snapmatch-save-banner-" + (token || "").slice(0, 12);
  function maybeOfferSave() {
    $("saveLinkBanner").hidden = !!store.get(SAVE_KEY) || photos.size === 0;
  }
  function savedLink() {
    store.set(SAVE_KEY, "1");
    $("saveLinkBanner").hidden = true;
  }
  $("saveLinkDismiss").addEventListener("click", savedLink);
  $("saveLinkSheet").addEventListener("sheet:open", () => {
    $("saveLinkSheetBody").innerHTML = `
      <p class="text-muted">${t("g4_body")}</p>
      <div class="sheet-actions">
        <a class="btn btn-lg" id="waLink" target="_blank" rel="noopener">${icon("message")}${t("g4_whatsapp")}</a>
        <button type="button" class="btn btn-secondary btn-lg" id="copyLinkBtn">${icon("copy")}${t("g4_copy")}</button>
      </div>
      <p class="steps-note"><b>${t("g4_home_screen")}</b>${t(isIos ? "g4_home_screen_ios_steps" : "g4_home_screen_android_steps")}</p>`;
    $("waLink").href = "https://wa.me/?text=" + encodeURIComponent((info.name ? info.name + ": " : "") + galleryLink());
    $("waLink").addEventListener("click", savedLink);
    $("copyLinkBtn").addEventListener("click", async () => {
      const ok = await window.copyText(galleryLink());
      window.showToast(ok ? t("g4_copied") : t("error_try_again"), ok ? "success" : "error", { dismiss: t("close") });
      if (ok) savedLink();
    });
  });

  // ---------- Menu ----------
  function drawMenu() {
    $("menuSheetBody").innerHTML = `
      <ul class="menu-list">
        ${info.tamil ? `<li class="menu-item" style="cursor:default">${icon("globe")}<span style="flex:1">${t("g8_language")}</span>
          <span class="lang-toggle"><button type="button" data-lang="en" lang="en">English</button><button type="button" data-lang="ta" lang="ta">தமிழ்</button></span></li>` : ""}
        <li><button type="button" class="menu-item" data-sheet-close="menuSheet" data-sheet-open="saveLinkSheet">${icon("bookmark")}${t("g5_save_link")}</button></li>
        <li><button type="button" class="menu-item" data-sheet-close="menuSheet" data-sheet-open="notMeSheet">${icon("eye-off")}${t("g8_not_me_list")}</button></li>
        ${info.delivery_email ? `<li>
          <label class="toggle"><span class="toggle-text">${t("g8_email_opt_in")}</span>
            <input type="checkbox" role="switch" id="emailOptIn" ${info.email_opt_in ? "checked" : ""}><span class="track" aria-hidden="true"></span></label>
          <form id="emailForm" class="field" hidden novalidate><label for="emailInput">${t("g8_email_label")}</label>
            <input type="email" id="emailInput" autocomplete="email" inputmode="email"><span class="error-msg" hidden></span>
            <button type="submit" class="btn">${t("g8_email_save")}</button></form></li>` : ""}
        <li><button type="button" class="menu-item" id="resetLinkBtn">${icon("refresh")}${t("g8_reset_link")}</button></li>
        <li><button type="button" class="menu-item danger" data-sheet-close="menuSheet" data-sheet-open="deleteSheet">${icon("trash-2")}${t("g8_delete_title")}</button></li>
      </ul>`;
    apply($("menuSheetBody"));
    $("resetLinkBtn").addEventListener("click", resetLink);
    const optIn = $("emailOptIn");
    const form = $("emailForm");
    optIn?.addEventListener("change", async () => {
      if (optIn.checked) { form.hidden = false; $("emailInput").focus(); return; }
      form.hidden = true;
      try {
        const res = await post("/api/g/email-opt-out");
        if (!res.ok) throw new Error();
        info.email_opt_in = false;
      } catch (e) { optIn.checked = true; oops(); }
    });
    form?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const note = form.querySelector(".error-msg");
      note.hidden = true;
      let res = null;
      try { res = await post("/api/g/email", { email: $("emailInput").value }); } catch (err) { /* offline */ }
      if (res && res.ok) {
        info.email_opt_in = true;
        form.hidden = true;
        window.showToast(t("g8_email_saved"), "success");
      } else {
        note.textContent = t(res && res.status === 400 ? "g8_email_invalid" : "error_try_again");
        note.hidden = false;
      }
    });
  }
  $("menuSheet").addEventListener("sheet:open", drawMenu);

  async function resetLink() {
    window.closeSheet("menuSheet");
    const yes = await window.confirmDialog({
      title: t("g8_reset_link"), body: t("g8_reset_link_confirm"), action: t("g8_reset_link_action"),
      cancel: t("g8_cancel"), danger: false,
    });
    if (!yes) return;
    try {
      const res = await post("/api/g/reset-link");
      if (!res.ok) throw new Error();
      const body = await res.json();
      token = body.token;
      link = body.gallery_url;
      etag = null;
      store.set(TOKEN_KEY, token);
      if (info.public_id) store.set("snapmatch-guest-" + info.public_id, JSON.stringify({ token }));
      history.replaceState(history.state, "", "#g=" + token);
      window.showToast(t("g8_reset_link_done"), "success");
      window.openSheet("saveLinkSheet");
    } catch (e) { oops(); }
  }

  // ---------- Not me list ----------
  $("notMeSheet").addEventListener("sheet:open", async () => {
    const list = $("notMeList");
    const empty = $("notMeEmpty");
    list.replaceChildren();
    empty.hidden = true;
    try {
      const res = await api("/api/g/hidden");
      if (!res.ok) throw new Error();
      const { items } = await res.json();
      empty.hidden = items.length > 0;
      items.forEach((it) => {
        const li = document.createElement("li");
        li.innerHTML = `<img alt=""><button type="button" class="link-btn">${t("g8_restore")}</button>`;
        li.querySelector("img").src = it.thumb;
        li.querySelector("button").addEventListener("click", async (e) => {
          e.target.disabled = true;
          try {
            if (!(await post(`/api/g/unhide/${it.id}`)).ok) throw new Error();
            li.remove();
            empty.hidden = list.children.length > 0;
            refresh(true);
          } catch (err) { e.target.disabled = false; oops(); }
        });
        list.appendChild(li);
      });
    } catch (e) { oops(); }
  });

  // ---------- Delete my data ----------
  $("deleteSheet").addEventListener("sheet:open", () => {
    $("deleteSheetBody").innerHTML = `
      <p class="text-muted">${t("g8_delete_body")}</p>
      ${mine.length ? `<label class="checkbox-row"><input type="checkbox" id="deleteUploads" checked><span>${mine.length === 1 ? t("g8_delete_uploads_one") : t("g8_delete_uploads", { count: mine.length })}</span></label>` : ""}
      <div class="sheet-actions">
        <button type="button" class="btn btn-danger btn-lg" id="deleteConfirmBtn">${t("g8_delete_confirm")}</button>
        <button type="button" class="btn btn-secondary btn-lg" data-sheet-close="deleteSheet">${t("g8_cancel")}</button>
      </div>`;
    $("deleteConfirmBtn").addEventListener("click", async (e) => {
      e.target.disabled = true;
      const both = $("deleteUploads") ? $("deleteUploads").checked : true;
      try {
        const res = await post("/api/g/delete", { uploads: both ? "on" : "off" });
        if (!res.ok) throw new Error();
        store.drop(SEEN_KEY);
        store.drop(SAVE_KEY);
        history.replaceState(null, "", location.pathname);
        finish("deleted");
      } catch (err) { e.target.disabled = false; oops(); }
    });
  });

  // ---------- G9: add your photos ----------
  let mine = [];
  let mineLeft = 0;
  let mineLoading = false;
  async function loadMine() {
    if (mineLoading) return;
    mineLoading = true;
    try {
      const res = await api("/api/g/uploads");
      if (res.ok) {
        const body = await res.json();
        mine = body.items;
        mineLeft = body.left;
        $("addPhotosBtn").hidden = !body.enabled;
        drawMine();
        draw();
      }
    } catch (e) { /* the next check tries again */ }
    mineLoading = false;
  }
  function drawMine() {
    mineGrid.replaceChildren(...mine.map((it) => {
      const el = document.createElement("div");
      el.className = "tile";
      el.innerHTML = `<img class="loaded" alt="" loading="lazy"><span class="state">${t(it.approval === "approved" ? "g10_approved" : "g10_waiting")}</span>
        <button type="button" class="bin" aria-label="${t("g10_delete_title")}">${icon("trash-2")}</button>`;
      el.querySelector("img").src = it.thumb;
      el.querySelector(".bin").addEventListener("click", async () => {
        const yes = await window.confirmDialog({
          title: t("g10_delete_title"), body: t("g10_delete_body"), action: t("g10_delete_action"), cancel: t("g8_cancel"),
        });
        if (!yes) return;
        try {
          if (!(await post(`/api/g/uploads/${it.id}/delete`)).ok) throw new Error();
          await loadMine();
          refresh(true);
        } catch (e) { oops(); }
      });
      return el;
    }));
  }

  let adding = false;
  $("addSheet").addEventListener("sheet:open", () => {
    if (adding) return;
    $("addSheetBody").innerHTML = `
      <p class="text-muted">${t("g10_body")}</p>
      <label class="checkbox-row"><input type="checkbox" id="rightsBox"><span>${t("g10_rights")}</span></label>
      <div class="sheet-actions">
        <label class="btn btn-lg file-btn">${icon("image")}<span>${t("g10_choose")}</span><input type="file" id="addInput" accept="image/*" multiple disabled></label>
      </div>
      <div id="addProgress" role="status" style="margin-top:var(--s4)" hidden><div class="progress-bar"><div class="fill"></div></div><p class="progress-text"></p></div>
      <p class="text-small text-muted" style="margin:var(--s4) 0 0">${t("g10_note", { count: mineLeft })}</p>`;
    const addInput = $("addInput");
    $("rightsBox").addEventListener("change", (e) => { addInput.disabled = !e.target.checked; });
    addInput.addEventListener("change", () => addPhotos(Array.from(addInput.files)));
  });

  async function addPhotos(files) {
    if (!files.length || adding) return;
    adding = true;
    $("addInput").disabled = $("rightsBox").disabled = true;
    const box = $("addProgress");
    const fill = box.querySelector(".fill");
    const text = box.querySelector(".progress-text");
    box.hidden = false;
    const tally = { saved: 0, duplicate: 0, failed: 0 };
    let stop = null;
    // One request each, so a lost signal costs one photo and not the lot.
    for (let i = 0; i < files.length && !stop; i++) {
      text.textContent = t("g10_progress", { done: i + 1, total: files.length });
      let ok = false;
      for (let attempt = 0; attempt < 3 && !ok; attempt++) {
        try {
          const form = new FormData();
          form.append("photo", files[i], "photo");
          form.append("rights", "on");
          const res = await api("/api/g/uploads", { method: "POST", body: form });
          const body = await res.json().catch(() => ({}));
          ok = true;
          if (res.ok) tally[body.result === "duplicate" ? "duplicate" : "saved"]++;
          else if (["limit", "full", "uploads_off"].includes(body.error)) { stop = body.error; tally.failed += files.length - i; }
          else tally.failed++;
        } catch (e) {
          await new Promise((r) => setTimeout(r, 1500 * (attempt + 1)));
        }
      }
      if (!ok) tally.failed++;
      fill.style.width = Math.round(((i + 1) / files.length) * 100) + "%";
    }
    adding = false;
    window.closeSheet("addSheet");
    const parts = [];
    if (tally.saved) parts.push(tally.saved === 1 ? t("g10_done_one") : t("g10_done", { count: tally.saved }));
    if (tally.duplicate) parts.push(t("g10_duplicate", { count: tally.duplicate }));
    if (tally.failed) parts.push(stop === "limit" ? t("g10_limit") : stop ? t("g10_full") : t("g10_failed", { count: tally.failed }));
    window.showToast(parts.join(" "), tally.failed ? "error" : "success", { dismiss: t("close") });
    await loadMine();
  }

  // ---------- "Is this you?" ----------
  // Up to three faces from this event, each answered Me or Not me. "Me" adds how the guest
  // looks here tonight, which is worth more than one selfie at the door. "Not me" rules out a
  // lookalike for good. Both change what the gallery holds, so it loads again afterwards.
  const askList = $("candidatesList");
  const askedKey = "snapmatch-asked-" + (token || "").slice(0, 12);

  async function loadCandidates() {
    let body;
    try {
      const res = await api("/api/me/candidates");
      if (!res.ok) { drop(res); return false; }
      body = await res.json();
    } catch (e) { return false; }
    if (!body.items.length) return false;
    if (body.event_public_id) store.set(EVENT_KEY, body.event_public_id);
    $("candidatesRetake").hidden = true;
    askList.replaceChildren(...body.items.map((it, i) => {
      const card = document.createElement("div");
      card.className = "candidate-card";
      card.dataset.face = it.face_id;
      // The first one is the match we were surest of (see _candidate_matches).
      if (i === 0 && it.band === "strong") card.dataset.surest = "1";
      card.innerHTML = `<div class="crop"><img width="144" height="144"><span class="candidate-badge"></span></div>
        <div class="candidate-actions">
          <button type="button" class="btn" data-answer="me"></button>
          <button type="button" class="btn btn-secondary" data-answer="not_me"></button>
        </div>`;
      card.querySelector("img").src = it.crop;
      return card;
    }));
    labelCandidates();
    skeleton.hidden = true;
    root.hidden = true;
    ask.hidden = false;
    window.scrollTo(0, 0);
    $("candidatesTitle").focus({ preventScroll: true });
    return true;
  }
  function labelCandidates() {
    askList.querySelectorAll(".candidate-card").forEach((card, i) => {
      card.querySelector("img").alt = t("g9_face", { n: i + 1 });
      card.querySelector('[data-answer="me"]').textContent = t("g9_me");
      card.querySelector('[data-answer="not_me"]').textContent = t("g9_not_me");
    });
  }
  function finishAsking() {
    store.set(askedKey, "1");
    if (info.public_id) store.set("snapmatch-help-find-" + info.public_id, String(Date.now() + 24 * 3600 * 1000));
    $("helpFindBanner").hidden = true;
    ask.hidden = true;
    if (loaded) root.hidden = false; else skeleton.hidden = false;
    window.scrollTo(0, 0); // the questions were a long page: open the gallery at its title
    refresh(true);
  }
  $("candidatesSkipBtn").addEventListener("click", finishAsking);
  $("helpFindBanner").addEventListener("click", async () => {
    if (!(await loadCandidates())) $("helpFindBanner").hidden = true;
  });
  askList.addEventListener("click", async (e) => {
    const btn = e.target.closest("[data-answer]");
    if (!btn) return;
    const card = btn.closest(".candidate-card");
    const answer = btn.dataset.answer;
    const buttons = card.querySelectorAll("button");
    buttons.forEach((b) => { b.disabled = true; });
    card.classList.add("answered");
    card.classList.toggle("no", answer === "not_me");
    card.querySelector(".candidate-badge").innerHTML = icon(answer === "me" ? "check" : "x");
    let res = null;
    try { res = await post(`/api/me/candidates/${card.dataset.face}`, { answer }); } catch (err) { /* offline */ }
    if (!res || !(res.ok || res.status === 404)) { // 404: someone nearer took that face meanwhile
      card.classList.remove("answered", "no");
      buttons.forEach((b) => { b.disabled = false; });
      return oops();
    }
    await new Promise((r) => setTimeout(r, reduced.matches ? 0 : 450));
    card.remove();
    // "Not me" to the one we were surest of means the selfie itself did not work well.
    const retake = answer === "not_me" && card.dataset.surest === "1";
    if (retake) {
      const box = $("candidatesRetake");
      box.className = "banner banner-warning";
      box.style.textAlign = "left";
      box.innerHTML = `${icon("camera")}<div>${t("g9_retake_prompt")}<br><a class="btn btn-secondary" href="/e/${store.get(EVENT_KEY) || ""}#again">${t("g9_retake")}</a></div>`;
      box.hidden = false;
    }
    if (!askList.children.length && $("candidatesRetake").hidden) finishAsking();
    else if (!askList.children.length) $("candidatesSkipBtn").textContent = t("g9_continue");
  });

  onChange(() => {
    labelCandidates();
    if (loaded) { drawMine(); draw(); }
    if (!$("menuSheet").hidden) drawMenu();
  });

  // ---------- Go ----------
  if (!token) { finish("gone"); return; }
  (async () => {
    // Asked first, so a guest never opens their gallery on a photo of somebody else.
    if (!store.get(askedKey)) await loadCandidates();
    await refresh();
    schedule();
  })();
})();
