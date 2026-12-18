// Guest gallery (G5-G8, docs/13/14). The token lives only in the URL fragment or
// localStorage -- never sent to any server as part of a URL -- and every API call
// authenticates with the X-Guest-Token header instead.
(function () {
  "use strict";

  const TOKEN_KEY = "snapmatch-current-token";
  const I18N = window.SNAPMATCH_I18N || { en: {} };
  let lang = window.SNAPMATCH_DEFAULT_LANG || "en";

  function t(key, vars) {
    let text = (I18N[lang] && I18N[lang][key]) || (I18N.en && I18N.en[key]) || key;
    if (vars) for (const [k, v] of Object.entries(vars)) text = text.replace("{" + k + "}", String(v));
    return text;
  }

  function applyI18n() {
    document.querySelectorAll("[data-i18n]").forEach((el) => {
      el.textContent = t(el.getAttribute("data-i18n"));
    });
  }
  applyI18n();

  function resolveToken() {
    const m = /[#&]g=([^&]+)/.exec(location.hash);
    if (m) {
      try { localStorage.setItem(TOKEN_KEY, m[1]); } catch (e) { /* private mode */ }
      return m[1];
    }
    try { return localStorage.getItem(TOKEN_KEY); } catch (e) { return null; }
  }

  const token = resolveToken();

  const root = document.getElementById("galleryRoot");
  const skeleton = document.getElementById("gallerySkeleton");
  const gone = document.getElementById("galleryGone");

  function showGone() {
    skeleton.hidden = true;
    root.hidden = true;
    gone.hidden = false;
    gone.querySelector(".empty-title")?.replaceChildren(document.createTextNode(t("g5_gone")));
  }

  if (!token) {
    showGone();
    return;
  }

  async function api(path, opts) {
    opts = opts || {};
    opts.headers = Object.assign({ "X-Guest-Token": token }, opts.headers || {});
    return fetch(path, opts);
  }

  // ---------- state ----------
  let items = [];           // every item the feed has ever returned, newest-last by seq
  let cursor = 0;
  let renderedCount = 0;    // how many of `items` have a DOM tile (grid batching, docs/14)
  let pendingNew = [];      // items fetched but held back behind the "N new photos" pill
  let lastEtag = null;
  let failureCount = 0;
  let pollTimer = null;
  let eventInfo = {};

  const BATCH = 24;
  let activeTab = "all";

  const sourceTabs = document.getElementById("sourceTabs");
  sourceTabs?.addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-tab]");
    if (!btn) return;
    activeTab = btn.getAttribute("data-tab");
    renderAll();
  });

  function visibleItems() {
    if (activeTab === "all") return items;
    if (activeTab === "photographer") return items.filter((it) => it.source === "photographer");
    return items.filter((it) => it.source !== "photographer");
  }

  function updateTabVisibility() {
    const hasPhotographer = items.some((it) => it.source === "photographer");
    const hasGuests = items.some((it) => it.source !== "photographer");
    sourceTabs.querySelector('[data-tab="photographer"]').hidden = !(hasPhotographer && hasGuests);
    sourceTabs.querySelector('[data-tab="guests"]').hidden = !(hasPhotographer && hasGuests);
  }

  // ---------- fetch + poll ----------
  async function fetchFeed() {
    try {
      const headers = {};
      if (lastEtag) headers["If-None-Match"] = lastEtag;
      const res = await api(`/api/g/feed?since=${cursor}`, { headers });
      if (res.status === 401 || res.status === 404) {
        showGone();
        return;
      }
      if (res.status === 304) {
        onPollOk();
        return;
      }
      if (!res.ok) throw new Error("feed failed");
      lastEtag = res.headers.get("ETag");
      const body = await res.json();
      eventInfo = body.event || {};
      onPollOk();
      hideOffline();

      const newOnes = body.items.filter((it) => it.seq > cursor);
      cursor = body.cursor;

      // Drop anything that is no longer this guest's. A match can now be
      // withdrawn -- a guest who signs up later and is clearly nearer takes the
      // photo ("one face, one guest"), or a "Not me" removes it -- and `items`
      // only ever grew, so those tiles stayed on the page with an image URL the
      // server now (correctly) refuses: a broken-image question mark.
      if (Array.isArray(body.ids)) {
        const live = new Set(body.ids);
        const before = items.length + pendingNew.length;
        items = items.filter((it) => live.has(it.id));
        pendingNew = pendingNew.filter((it) => live.has(it.id));
        if (items.length + pendingNew.length !== before) renderAll();
      }
      if (newOnes.length) {
        if (items.length === 0) {
          items = newOnes;
          renderAll();
        } else {
          pendingNew = pendingNew.concat(newOnes);
          showNewPill();
        }
      }
      updateHeader(body.total);
      updateProcessingBanner(body.processing);
      firstLoadDone();
    } catch (e) {
      onPollFail();
    }
  }

  function onPollOk() {
    failureCount = 0;
  }

  function onPollFail() {
    failureCount++;
    if (failureCount >= 3) showOffline();
  }

  function schedulePoll() {
    if (pollTimer) clearTimeout(pollTimer);
    let delay = document.hidden ? 60000 : 10000;
    if (failureCount > 0) delay = Math.min(60000, 10000 * Math.pow(2, failureCount - 1));
    pollTimer = setTimeout(async () => {
      await fetchFeed();
      schedulePoll();
    }, delay);
  }

  let hiddenSince = null;
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) {
      hiddenSince = Date.now();
    } else {
      if (hiddenSince && Date.now() - hiddenSince > 30 * 60 * 1000) {
        // been hidden over 30 min -- doc 14 says stop polling meanwhile, so do one
        // fresh fetch now rather than resuming a stale schedule.
        fetchFeed();
      }
      hiddenSince = null;
      schedulePoll();
    }
  });

  // ---------- first load ----------
  let firstLoadResolved = false;
  function firstLoadDone() {
    if (firstLoadResolved) return;
    firstLoadResolved = true;
    skeleton.hidden = true;
    // Not while "Is this you?" is up: the feed is fetched underneath it so the
    // grid is ready the moment the guest finishes, but revealing it here would
    // show photos behind the question -- including ones the answers may remove.
    // finishCandidates() unhides it instead.
    if (document.getElementById("candidatesStep")?.hidden !== false) {
      root.hidden = false;
    }
  }

  // ---------- rendering ----------
  const grid = document.getElementById("photoGrid");
  const emptyEl = document.getElementById("galleryEmpty");
  const titleEl = document.getElementById("galleryTitle");
  const countEl = document.getElementById("galleryCount");
  const newPill = document.getElementById("newPill");

  function updateHeader(total) {
    titleEl.textContent = eventInfo.name || "";
    countEl.textContent = total === 1 ? t("g5_count_one") : t("g5_count", { count: total });
    if (total === 0 && renderedCount === 0) {
      emptyEl.hidden = false;
      emptyEl.innerHTML = "";
      const box = document.createElement("div");
      box.className = "empty-state";
      box.innerHTML = `<div class="empty-title">${t("g5_empty_title")}</div><p class="text-small">${t("g5_empty_body")}</p>`;
      emptyEl.appendChild(box);
    } else {
      emptyEl.hidden = true;
    }
  }

  function updateProcessingBanner(processing) {
    const el = document.getElementById("processingBanner");
    if (processing && processing.pending > 50) {
      el.hidden = false;
      el.innerHTML = "";
      el.className = "banner banner-info";
      el.textContent = t("g5_processing_backlog", { count: processing.pending });
    } else {
      el.hidden = true;
    }
  }

  function showOffline() {
    const el = document.getElementById("offlineBanner");
    el.hidden = false;
    el.className = "banner banner-warning";
    el.textContent = t("g5_offline");
  }
  function hideOffline() {
    document.getElementById("offlineBanner").hidden = true;
  }

  function showNewPill() {
    newPill.hidden = false;
    document.getElementById("newPillBtn").textContent =
      pendingNew.length === 1 ? t("g5_new_photo") : t("g5_new_photos", { count: pendingNew.length });
  }
  document.getElementById("newPillBtn")?.addEventListener("click", () => {
    items = pendingNew.concat(items);
    pendingNew = [];
    newPill.hidden = true;
    renderAll();
  });

  function tileHtml(item, index) {
    // data-photo + the error handler are the safety net under the `ids` pruning
    // above: between two poll ticks a photo can stop being this guest's, and a
    // broken-image question mark is the worst possible way for them to find out.
    // Hiding the tile is right even if the image failed for some other reason --
    // a tile that cannot show its photo is of no use to anyone.
    return `<button type="button" class="tile" data-index="${index}" data-photo="${item.id}">
      <img loading="lazy" src="${item.thumb}" alt="" onerror="window.snapmatchTileFailed&&window.snapmatchTileFailed(${item.id})">
    </button>`;
  }

  window.snapmatchTileFailed = function (photoId) {
    const had = items.length + pendingNew.length;
    items = items.filter((it) => it.id !== photoId);
    pendingNew = pendingNew.filter((it) => it.id !== photoId);
    if (items.length + pendingNew.length !== had) {
      renderAll();
      updateHeader(items.length);
    }
  };

  let shown = [];

  function renderAll() {
    updateTabVisibility();
    shown = visibleItems();
    grid.innerHTML = "";
    renderedCount = 0;
    renderNextBatch();
  }

  function renderNextBatch() {
    const slice = shown.slice(renderedCount, renderedCount + BATCH);
    if (!slice.length) return;
    const frag = document.createElement("div");
    frag.innerHTML = slice.map((it, i) => tileHtml(it, renderedCount + i)).join("");
    while (frag.firstChild) grid.appendChild(frag.firstChild);
    renderedCount += slice.length;
    updateHeader(items.length);
    observeSentinel();
  }

  let sentinelObserver = null;
  function observeSentinel() {
    if (renderedCount >= shown.length) return;
    if (sentinelObserver) sentinelObserver.disconnect();
    const sentinel = grid.lastElementChild;
    sentinelObserver = new IntersectionObserver((entries) => {
      if (entries.some((e) => e.isIntersecting)) {
        sentinelObserver.disconnect();
        renderNextBatch();
      }
    });
    if (sentinel) sentinelObserver.observe(sentinel);
  }

  grid.addEventListener("click", (e) => {
    const tile = e.target.closest(".tile");
    if (!tile) return;
    openViewer(parseInt(tile.getAttribute("data-index"), 10));
  });

  // ---------- G6 viewer ----------
  const viewer = document.getElementById("viewer");
  const viewerImg = document.getElementById("viewerImg");
  const viewerCounter = document.getElementById("viewerCounter");
  let viewerIndex = 0;

  function openViewer(index) {
    viewerIndex = index;
    renderViewer();
    viewer.hidden = false;
  }
  function renderViewer() {
    const item = shown[viewerIndex];
    if (!item) return;
    viewerImg.src = item.web;
    viewerCounter.textContent = `${viewerIndex + 1} / ${shown.length}`;
  }
  document.getElementById("viewerClose")?.addEventListener("click", () => { viewer.hidden = true; });

  let touchStartX = null;
  let viewerJustSwiped = false;
  viewer.querySelector(".stage")?.addEventListener("touchstart", (e) => { touchStartX = e.touches[0].clientX; });
  viewer.querySelector(".stage")?.addEventListener("touchend", (e) => {
    if (touchStartX === null) return;
    const dx = e.changedTouches[0].clientX - touchStartX;
    if (Math.abs(dx) > 50) {
      viewerJustSwiped = true;
      viewerIndex = Math.min(shown.length - 1, Math.max(0, viewerIndex + (dx < 0 ? 1 : -1)));
      renderViewer();
    }
    touchStartX = null;
  });
  // G6 (visual upgrade Part 2.6, styling-only): counter/close/actions fade out
  // on tap so the photo itself fills the screen -- a sibling of the existing
  // swipe handling above, not a change to it (viewerJustSwiped just stops a
  // swipe's trailing click from also toggling the chrome).
  viewer.querySelector(".stage")?.addEventListener("click", () => {
    if (viewerJustSwiped) { viewerJustSwiped = false; return; }
    viewer.classList.toggle("chrome-hidden");
  });

  async function downloadBlob(url, filename) {
    const res = await api(url);
    const blob = await res.blob();
    const href = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = href;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(href);
  }

  const viewerActions = viewer.querySelectorAll(".actions .viewer-action");
  // Order matches app/templates/components/ui.html's photo_viewer macro: Download, Share, Not me.
  viewerActions[0]?.addEventListener("click", () => {
    const item = shown[viewerIndex];
    downloadBlob(item.web, `photo-${item.id}.jpg`);
  });
  viewerActions[1]?.addEventListener("click", async () => {
    const item = shown[viewerIndex];
    if (navigator.share) {
      try {
        const res = await api(item.web);
        const blob = await res.blob();
        const file = new File([blob], `photo-${item.id}.jpg`, { type: "image/jpeg" });
        if (navigator.canShare && navigator.canShare({ files: [file] })) {
          await navigator.share({ files: [file] });
          return;
        }
      } catch (e) { /* fall through to link share */ }
    }
    try {
      await navigator.clipboard.writeText(location.href);
      window.showToast && window.showToast(t("g4_copied"), "success");
    } catch (e) { /* no-op */ }
  });
  viewerActions[2]?.addEventListener("click", async () => {
    const item = shown[viewerIndex];
    await api(`/api/g/hide/${item.id}`, { method: "POST" });
    items = items.filter((it) => it.id !== item.id);
    viewer.hidden = true;
    renderAll();
    window.showToast && window.showToast(t("g6_not_me_undo"), "info");
    // undo is best-effort: re-fetching the feed won't bring a hidden photo back on
    // its own since it's filtered server side, so unhide explicitly if asked.
    const undoBtn = document.getElementById("toastStack")?.lastElementChild;
    if (undoBtn) {
      const btn = document.createElement("button");
      btn.textContent = t("g6_undo");
      btn.style.marginLeft = "var(--s3)";
      btn.style.background = "none";
      btn.style.border = "none";
      btn.style.textDecoration = "underline";
      btn.style.color = "inherit";
      btn.style.cursor = "pointer";
      btn.addEventListener("click", async () => {
        await api(`/api/g/unhide/${item.id}`, { method: "POST" });
        cursor = 0; // force the next feed fetch to re-include it
        lastEtag = null;
        fetchFeed();
      });
      undoBtn.appendChild(btn);
    }
  });

  // ---------- G7 download all ----------
  document.getElementById("downloadAllBtn")?.addEventListener("click", renderDownloadSheet);
  function renderDownloadSheet() {
    const body = document.getElementById("downloadSheetBody");
    body.innerHTML = `
      <h2 class="h2">${t("g7_title")}</h2>
      <p class="text-small">${t("g7_summary", { count: items.length, size: Math.round(items.length * 0.15) + " MB" })}</p>
      <div style="display:flex;flex-direction:column;gap:var(--s2);margin:var(--s4) 0">
        <button type="button" class="btn" data-size="web">${t("g7_phone_size")}</button>
        ${eventInfo.allow_original ? `<button type="button" class="btn btn-secondary" data-size="original">${t("g7_original_size", { size: Math.round(items.length * 2.5) + " MB" })}</button>` : ""}
      </div>
      <p class="text-small text-muted">${t("g7_iphone_note")}</p>
    `;
    body.querySelectorAll("[data-size]").forEach((btn) => {
      btn.addEventListener("click", () => runZipDownload(btn.getAttribute("data-size"), body));
    });
  }

  async function runZipDownload(size, body) {
    body.insertAdjacentHTML("beforeend", `<div id="zipProgress" style="margin-top:var(--s3)"></div>`);
    const progress = document.getElementById("zipProgress");
    for (let attempt = 0; attempt < 30; attempt++) {
      let res;
      try {
        res = await api(`/api/g/zip?size=${size}`);
      } catch (e) {
        progress.textContent = t("g7_error");
        return;
      }
      if (res.status === 202) {
        const info = await res.json();
        progress.textContent = t("g7_preparing", { position: info.position });
        await new Promise((r) => setTimeout(r, 1500));
        continue;
      }
      if (!res.ok) {
        progress.textContent = t("g7_error");
        return;
      }
      progress.textContent = "";
      const blob = await res.blob();
      const href = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = href;
      a.download = `${(eventInfo.name || "photos").replace(/[^A-Za-z0-9]+/g, "-")}.zip`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(href);
      return;
    }
    progress.textContent = t("g7_error");
  }

  // ---------- G8 settings ----------
  document.querySelector('[data-sheet-open="settingsSheet"]')?.addEventListener("click", renderSettingsSheet);
  function renderSettingsSheet() {
    const body = document.getElementById("settingsSheetBody");
    body.innerHTML = `
      <h2 class="h2">${t("g8_title")}</h2>
      <p class="field-label" style="margin-top:var(--s4)">${t("g8_language")}</p>
      <div style="display:flex;gap:var(--s2);margin-bottom:var(--s4)">
        <button type="button" class="btn btn-secondary" data-set-lang="en">English</button>
        <button type="button" class="btn btn-secondary" data-set-lang="ta">தமிழ்</button>
      </div>
      ${eventInfo.delivery_email ? `
      <label class="checkbox-row">
        <input type="checkbox" id="emailOptIn" ${eventInfo.email_opt_in ? "checked" : ""}>
        <span>${t("g8_email_opt_in")}</span>
      </label>` : ""}
      <button type="button" class="btn btn-ghost btn-full" style="margin-top:var(--s4)" id="resetLinkBtn">${t("g8_reset_link")}</button>
      <button type="button" class="btn btn-danger btn-full" style="margin-top:var(--s3)" data-sheet-open="deleteSheet" data-sheet-close="settingsSheet">${t("g8_delete_title")}</button>
    `;
    body.querySelectorAll("[data-set-lang]").forEach((btn) => {
      btn.addEventListener("click", () => {
        lang = btn.getAttribute("data-set-lang");
        applyI18n();
        renderAll();
        renderSettingsSheet();
      });
    });
    document.getElementById("emailOptIn")?.addEventListener("change", async (e) => {
      if (e.target.checked) {
        const email = prompt(t("g4_email_button") + "?");
        if (!email) { e.target.checked = false; return; }
        await api("/api/g/email", { method: "POST", body: new URLSearchParams({ email }) });
        eventInfo.email_opt_in = true;
      } else {
        await api("/api/g/email-opt-out", { method: "POST" });
        eventInfo.email_opt_in = false;
      }
    });
    document.getElementById("resetLinkBtn")?.addEventListener("click", async () => {
      if (!confirm(t("g8_reset_link_confirm"))) return;
      const res = await api("/api/g/reset-link", { method: "POST" });
      const body2 = await res.json();
      try { localStorage.setItem(TOKEN_KEY, body2.token); } catch (e) { /* private mode */ }
      history.replaceState(null, "", `#g=${body2.token}`);
      window.showToast && window.showToast(t("g8_reset_link_done"), "success");
    });
  }

  renderDeleteSheet();
  function renderDeleteSheet() {
    const body = document.getElementById("deleteSheetBody");
    body.innerHTML = `
      <h2 class="h2">${t("g8_delete_title")}</h2>
      <p class="text-small">${t("g8_delete_body")}</p>
      <button type="button" class="btn btn-danger btn-full" id="deleteConfirmBtn" style="margin-top:var(--s4)">${t("g8_delete_confirm")}</button>
      <button type="button" class="btn btn-ghost btn-full" style="margin-top:var(--s2)" data-sheet-close="deleteSheet">${t("g8_cancel")}</button>
    `;
    document.getElementById("deleteConfirmBtn")?.addEventListener("click", async () => {
      await api("/api/g/delete", { method: "POST" });
      try { localStorage.removeItem(TOKEN_KEY); } catch (e) { /* no-op */ }
      root.hidden = true;
      gone.hidden = false;
      gone.querySelector(".empty-title")?.replaceChildren(document.createTextNode(t("g8_delete_done")));
    });
  }

  document.querySelector('[data-sheet-open="notMeSheet"]')?.addEventListener("click", async () => {
    const res = await api("/api/g/hidden");
    const body = await res.json();
    const list = document.getElementById("notMeList");
    list.innerHTML = "";
    if (!body.items.length) {
      document.getElementById("notMeSheet").querySelector("p").hidden = false;
      return;
    }
    document.getElementById("notMeSheet").querySelector("p").hidden = true;
    body.items.forEach((it) => {
      const li = document.createElement("li");
      li.innerHTML = `<img src="${it.thumb}" style="width:48px;height:48px;object-fit:cover;border-radius:var(--r-sm)" alt="">
        <button type="button" class="btn btn-secondary" data-restore="${it.id}">${t("g8_restore")}</button>`;
      list.appendChild(li);
    });
    list.querySelectorAll("[data-restore]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        await api(`/api/g/unhide/${btn.getAttribute("data-restore")}`, { method: "POST" });
        cursor = 0;
        lastEtag = null;
        btn.closest("li").remove();
        fetchFeed();
      });
    });
  });

  // ---------- G4-style save link sheet (reused on the gallery too) ----------
  document.getElementById("saveLinkSheetBody").innerHTML = `
    <p class="text-small">${t("g4_body")}</p>
    <div style="display:flex;flex-direction:column;gap:var(--s2);margin:var(--s4) 0">
      <a class="btn" id="g5WhatsappLink" target="_blank" rel="noopener">${t("g4_whatsapp")}</a>
      <button type="button" class="btn btn-secondary" id="g5CopyBtn">${t("g4_copy")}</button>
    </div>
  `;
  function currentGalleryUrl() {
    return location.origin + "/g#g=" + token;
  }
  document.getElementById("g5WhatsappLink")?.setAttribute("href", `https://wa.me/?text=${encodeURIComponent(currentGalleryUrl())}`);
  document.getElementById("g5CopyBtn")?.addEventListener("click", async (e) => {
    try {
      await navigator.clipboard.writeText(currentGalleryUrl());
      e.target.textContent = t("g4_copied");
    } catch (err) { /* clipboard blocked */ }
  });

  // ---------- "Is this you?" (phase 1 part 4) ----------
  // Up to 3 face crops out of the event's photos, each answered Me or Not me.
  // "Me" adds a reference vector taken in this venue's light and clothes, which
  // is worth far more than the one selfie at the door; "Not me" permanently rules
  // out a lookalike. Both re-run matching, so the grid behind this is already
  // corrected by the time the guest reaches it.
  const candidatesStep = document.getElementById("candidatesStep");
  const candidatesList = document.getElementById("candidatesList");
  const candidatesRetake = document.getElementById("candidatesRetake");
  const HELP_SHOWN_KEY = "snapmatch-help-find-" + token;
  let eventPublicId = null;

  function cardHtml(item) {
    return `
      <div class="candidate-card" data-face="${item.face_id}">
        <div style="position:relative">
          <img src="${item.crop}" alt="" width="112" height="112">
          <span class="candidate-badge">${icon("check")}</span>
        </div>
        <div class="candidate-actions">
          <button type="button" class="btn" style="flex:1" data-answer="me">${t("g9_me")}</button>
          <button type="button" class="btn btn-secondary" style="flex:1" data-answer="not_me">${t("g9_not_me")}</button>
        </div>
      </div>`;
  }

  function icon(name) {
    return `<svg class="icon" aria-hidden="true"><use href="#icon-${name}"></use></svg>`;
  }

  async function answerCandidate(faceId, answer, wasNearestStrong) {
    // Visual upgrade Part 2.4: show the selected state (check badge, the other
    // button fading) for a beat before the card leaves, instead of removing it
    // the instant the request resolves -- the API call and its result are
    // otherwise unchanged.
    const card = candidatesList.querySelector(`[data-face="${faceId}"]`);
    if (card) {
      card.classList.add("answered");
      card.querySelector(`[data-answer="${answer}"]`)?.classList.add("chosen");
    }
    try {
      await api(`/api/me/candidates/${faceId}`, {
        method: "POST",
        body: new URLSearchParams({ answer }),
      });
    } catch (e) {
      window.showToast && window.showToast(t("g2_error_network"), "error");
      return;
    }
    await new Promise((r) => setTimeout(r, window.matchMedia("(prefers-reduced-motion: reduce)").matches ? 0 : 450));
    candidatesList.querySelector(`[data-face="${faceId}"]`)?.remove();
    // Saying "Not me" to the match we were *most* confident about is the clearest
    // signal that the selfie itself did not work -- offer a retake rather than
    // letting the guest keep correcting a bad reference one photo at a time.
    if (answer === "not_me" && wasNearestStrong && candidatesRetake) {
      candidatesRetake.hidden = false;
      candidatesRetake.className = "banner banner-warning";
      candidatesRetake.innerHTML = `<span>${t("g9_retake_prompt")}</span>`;
      const retake = document.createElement("button");
      retake.type = "button";
      retake.className = "btn btn-secondary btn-full";
      retake.style.marginTop = "var(--s2)";
      retake.textContent = t("g9_retake");
      retake.addEventListener("click", () => {
        if (eventPublicId) location.href = "/e/" + eventPublicId;
      });
      candidatesRetake.appendChild(retake);
    }
    if (!candidatesList.children.length) finishCandidates();
  }

  function finishCandidates() {
    candidatesStep.hidden = true;
    root.hidden = false;
    // The answers changed matching, so the grid behind this is stale.
    fetchFeed();
  }

  document.getElementById("candidatesSkipBtn")?.addEventListener("click", finishCandidates);

  candidatesList?.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-answer]");
    if (!btn) return;
    const card = btn.closest("[data-face]");
    if (!card) return;
    btn.closest("[data-face]").querySelectorAll("button").forEach((b) => (b.disabled = true));
    answerCandidate(card.dataset.face, btn.dataset.answer, card.dataset.nearestStrong === "1");
  });

  async function loadCandidates(opts) {
    opts = opts || {};
    let items = [];
    try {
      const res = await api("/api/me/candidates");
      if (!res.ok) return false;
      const body = await res.json();
      items = body.items || [];
      eventPublicId = body.event_public_id || null;
    } catch (e) {
      return false;
    }
    if (!items.length) return false;
    candidatesList.innerHTML = items.map(cardHtml).join("");
    // The first item is the nearest strong match (see _candidate_matches).
    const first = candidatesList.firstElementChild;
    if (first && items[0] && items[0].band === "strong") first.dataset.nearestStrong = "1";
    if (opts.inline) {
      // Later in the event: a card in the gallery rather than a full takeover.
      showHelpFindBanner(items.length);
      return true;
    }
    skeleton.hidden = true;
    root.hidden = true;
    candidatesStep.hidden = false;
    applyI18n();
    return true;
  }

  function showHelpFindBanner(count) {
    const banner = document.getElementById("helpFindBanner");
    if (!banner) return;
    let lastShown = 0;
    try { lastShown = Number(localStorage.getItem(HELP_SHOWN_KEY) || 0); } catch (e) { /* private mode */ }
    if (Date.now() - lastShown < 24 * 3600 * 1000) return;  // at most once a day
    banner.hidden = false;
    banner.className = "banner";
    banner.textContent = "";
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "btn btn-secondary btn-full";
    btn.textContent = t("g9_help_card", { count });
    btn.addEventListener("click", () => {
      banner.hidden = true;
      try { localStorage.setItem(HELP_SHOWN_KEY, String(Date.now())); } catch (e) { /* private mode */ }
      skeleton.hidden = true;
      root.hidden = true;
      candidatesStep.hidden = false;
      applyI18n();
    });
    banner.appendChild(btn);
  }

  // ---------- save-your-link nudge (phase 1 part 3) ----------
  // The entry flow used to stop and make the guest save their link. It no longer
  // does, so this says it once, here, where they can see what they would be
  // saving -- and then never again.
  const SAVE_BANNER_KEY = "snapmatch-save-banner-" + token;
  function maybeShowSaveBanner() {
    const banner = document.getElementById("saveLinkBanner");
    if (!banner) return;
    try {
      if (localStorage.getItem(SAVE_BANNER_KEY)) return;
    } catch (e) {
      return;  // private mode: no way to remember a dismissal, so do not nag
    }
    banner.hidden = false;
    banner.className = "banner";
    const text = document.createElement("span");
    text.textContent = t("g5_save_banner");
    const dismiss = document.createElement("button");
    dismiss.type = "button";
    dismiss.className = "btn btn-ghost";
    dismiss.style.marginLeft = "var(--s2)";
    dismiss.textContent = t("g5_save_banner_dismiss");
    dismiss.addEventListener("click", () => {
      banner.hidden = true;
      try { localStorage.setItem(SAVE_BANNER_KEY, "1"); } catch (e) { /* private mode */ }
    });
    banner.append(text, dismiss);
  }

  // ---------- go ----------
  // Candidates first: if there is something uncertain to ask, asking before the
  // guest sees the grid means they never see a photo that is not theirs.
  loadCandidates().then((shown) => {
    if (!shown) maybeShowSaveBanner();
    return fetchFeed();
  }).then(schedulePoll);
})();
