// Guest entry: G1 (welcome, consent) -> G2 (selfie) -> G3 (finding you), all on one page
// (docs/13, docs/14). A good selfie goes straight to the photos; saving the link is offered
// there, once the guest can see what they would be saving.
(function () {
  "use strict";
  // On the edge (docs/20-edge.md) the page is a static file: edge-boot.js first fetches the
  // event's details and fills them in, then this runs.
  if (window.SNAP_EDGE_READY) window.SNAP_EDGE_READY.then(main, main);
  else main();

  function main() {
  const EVENT = window.SNAPMATCH_EVENT || {};
  const STORAGE_KEY = "snapmatch-guest-" + EVENT.publicId;
  const { t, offer } = window.guestLang;
  const $ = (id) => document.getElementById(id);

  // The relay (docs/15) remembers a guest's token on its own address, which never changes,
  // and sends them here still carrying #g=. Hand straight over to their gallery.
  const arrived = /[#&]g=([^&]+)/.exec(location.hash);
  if (arrived) {
    try { localStorage.setItem("snapmatch-last-event", EVENT.publicId); } catch (e) { /* private mode */ }
    location.replace("/g#g=" + arrived[1]);
    return;
  }

  offer(!!EVENT.tamil);

  // ---------- Welcome back ----------
  const welcome = $("stepWelcome");
  let saved = null;
  try { saved = JSON.parse(localStorage.getItem(STORAGE_KEY) || "null"); } catch (e) { /* unreadable */ }
  if (saved && saved.token && location.hash !== "#again") {
    $("returningGuest").hidden = false;
    $("joinForm").hidden = true;
    // Always this address: a saved full link may point at an address from an earlier start.
    $("returningGuestLink").href = "/g#g=" + saved.token;
    $("restartBtn")?.addEventListener("click", () => {
      $("returningGuest").hidden = true;
      $("joinForm").hidden = false;
    });
  }

  const startBtn = $("startSelfieBtn");
  if (!startBtn) return; // the event is closed to new guests

  // ---------- G1: consent ----------
  const consentBox = $("consentBox");
  const adultBox = $("adultBox");
  const pinInput = $("pinInput"); // only when the event asks for a PIN (docs/17)
  let pin = "";
  function updateStart() {
    if (pinInput) pin = pinInput.value.trim();
    const ready = consentBox.checked && adultBox.checked && (!pinInput || pin.length === 4);
    startBtn.disabled = !ready;
    $("startHint").hidden = ready;
  }
  [consentBox, adultBox].forEach((el) => el.addEventListener("change", updateStart));
  pinInput?.addEventListener("input", updateStart);
  updateStart(); // the browser may have kept the ticks after Back
  // A tap on the button before it is ready goes to what is still missing.
  document.querySelector(".g1-cta").addEventListener("click", () => {
    if (!startBtn.disabled) return;
    const consent = document.querySelector(".g1-consent");
    const todo = consentBox.checked && adultBox.checked && pinInput ? pinInput : consent;
    todo.scrollIntoView({ block: "center", behavior: "smooth" });
    if (todo === pinInput) { pinInput.focus({ preventScroll: true }); return; }
    consent.classList.remove("nudge");
    void consent.offsetWidth; // restart the highlight
    consent.classList.add("nudge");
  });

  // ---------- G2: selfie ----------
  // Several frames a third of a second apart, averaged on the laptop, make the match far less
  // dependent on one blink or blur. The live camera needs HTTPS; without it (Local Wi-Fi mode)
  // or if the guest refuses, the file input opens the phone's own camera for one photo.
  const FRAMES = 3;
  const FRAME_GAP_MS = 333;
  const RING = 226; // 2 * pi * 36, the circle in guest_form.html
  const RETAKE = ["no_face", "many_faces", "too_small", "blurry", "unreadable", "too_large"];
  const ERROR_TEXT = {
    no_face: "g2_error_no_face", many_faces: "g2_error_many_faces", too_small: "g2_error_too_small",
    blurry: "g2_error_blurry", unreadable: "g2_error_unreadable", too_large: "g2_error_too_large",
    rate_limit: "g2_error_rate_limit", busy: "g2_error_rate_limit", event_closed: "g1_event_closed", wrong_pin: "g1_error_wrong_pin",
  };

  const TIP = /FBAN|FBAV|Instagram|WhatsApp|Line\/|Snapchat|; wv\)/.test(navigator.userAgent || "") ? "g2_inapp_hint" : "g2_tip";
  const stage = $("stepSelfie");
  const finding = $("stepFinding");
  const input = $("selfieInput");
  const video = $("selfieVideo");
  const preview = $("selfiePreviewImg");
  const placeholder = $("selfiePlaceholder");
  const pick = $("selfiePick");
  const cameraActions = $("cameraActions");
  const captureBtn = $("captureBtn");
  const errorBox = $("selfieErrorBanner");
  const ring = document.querySelector(".g2-shutter-ring circle");
  let stream = null;
  let wantCamera = false;
  let photos = null; // blobs waiting to be sent: three frames, or one chosen photo
  // One id per selfie, sent again on every retry, so the edge never makes two jobs (or two
  // guests) from one selfie. The laptop's own server ignores it.
  let submissionId = null;
  function drop(res) { try { if (res.body) res.body.cancel(); } catch (e) { /* nothing to free */ } }
  function newSubmissionId() {
    const b = new Uint8Array(16);
    (window.crypto || window.msCrypto).getRandomValues(b);
    return Array.prototype.map.call(b, (x) => ("0" + x.toString(16)).slice(-2)).join("");
  }
  let previewUrl = null;

  startBtn.addEventListener("click", () => {
    welcome.hidden = true;
    stage.hidden = false;
    window.scrollTo(0, 0);
    $("g2Title").focus({ preventScroll: true });
    startCamera();
  });
  $("selfieBackBtn").addEventListener("click", () => {
    stopCamera();
    clearPhoto();
    hideError();
    stage.hidden = true;
    welcome.hidden = false;
  });

  function showError(message, withPin) {
    errorBox.hidden = false;
    errorBox.innerHTML = '<svg class="icon" aria-hidden="true"><use href="#icon-alert-circle"></use></svg><div></div>';
    const body = errorBox.lastElementChild;
    body.textContent = message;
    if (withPin) {
      // Fix the PIN right here: the selfie was fine, so nobody has to take it again.
      const again = document.createElement("input");
      again.className = "pin-input";
      again.inputMode = "numeric";
      again.maxLength = 4;
      again.autocomplete = "off";
      again.setAttribute("aria-label", t("g1_pin_label"));
      again.addEventListener("input", () => { pin = again.value.trim(); if (pinInput) pinInput.value = pin; });
      body.appendChild(again);
      again.focus();
    }
  }
  function hideError() { errorBox.hidden = true; }

  function showConfirm(blobs) {
    photos = blobs;
    submissionId = null; // new photos, new submission
    if (previewUrl) URL.revokeObjectURL(previewUrl);
    previewUrl = URL.createObjectURL(blobs[blobs.length - 1]);
    preview.src = previewUrl;
    preview.hidden = false;
    placeholder.hidden = true;
    cameraActions.hidden = true;
    $("selfieTip").textContent = t("g2_check");
    $("selfieActions").hidden = false;
    stage.classList.add("confirming");
  }
  function clearPhoto() {
    photos = null;
    input.value = "";
    preview.hidden = true;
    placeholder.hidden = false;
    $("selfieTip").textContent = t(TIP);
    $("selfieActions").hidden = true;
    stage.classList.remove("confirming");
  }

  input.addEventListener("change", () => {
    if (!input.files[0]) return;
    hideError();
    stopCamera();
    showConfirm([input.files[0]]);
  });
  $("retakeBtn").addEventListener("click", () => {
    hideError();
    clearPhoto();
    startCamera();
  });
  pick.addEventListener("click", (e) => {
    // With a live camera, or a photo waiting to be checked, the frame is not a file picker.
    if (stream || photos) e.preventDefault();
  });

  // In-app browsers (WhatsApp, Instagram, Facebook) often block the live camera: say how to
  // open the page in the phone's own browser. The "Take a photo" button still works there.
  if (TIP !== "g2_tip") { $("selfieTip").dataset.i18n = TIP; $("selfieTip").textContent = t(TIP); }

  async function startCamera() {
    if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia) return;
    wantCamera = true;
    let got;
    try {
      got = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: "user", width: { ideal: 1280 }, height: { ideal: 1280 } }, audio: false,
      });
    } catch (e) {
      return; // refused, or no camera: the file input is already on screen
    }
    if (!wantCamera || photos) { // the guest went back or chose a photo while being asked
      got.getTracks().forEach((track) => track.stop());
      return;
    }
    stream = got;
    video.srcObject = stream;
    try { await video.play(); } catch (e) { /* autoplay rules: playsinline and muted are set */ }
    // Some phones and in-app browsers give a camera that never shows a picture. After 8 s
    // with no picture, go back to the phone's own camera (the file input), which always works.
    const watched = stream;
    setTimeout(() => { if (stream === watched && !video.videoWidth) stopCamera(); }, 8000);
    video.hidden = false;
    $("selfieOvalMask").hidden = false;
    placeholder.hidden = true;
    cameraActions.hidden = false;
  }
  function stopCamera() {
    wantCamera = false;
    if (stream) stream.getTracks().forEach((track) => track.stop());
    stream = null;
    video.srcObject = null;
    video.hidden = true;
    $("selfieOvalMask").hidden = true;
    cameraActions.hidden = true;
  }

  function toJpeg(source, w, h) {
    const scale = Math.min(1, 1280 / Math.max(w, h));
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(w * scale);
    canvas.height = Math.round(h * scale);
    canvas.getContext("2d").drawImage(source, 0, 0, canvas.width, canvas.height);
    return new Promise((resolve) => canvas.toBlob(resolve, "image/jpeg", 0.85));
  }
  const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

  function flash() {
    const el = $("selfieFlash");
    el.hidden = false;
    el.classList.add("firing");
    requestAnimationFrame(() => {
      el.classList.remove("firing");
      setTimeout(() => { el.hidden = true; }, 150);
    });
  }

  captureBtn.addEventListener("click", async () => {
    if (!stream) return;
    hideError();
    captureBtn.disabled = true;
    $("selfieTip").textContent = t("g2_hold_still");
    const frames = [];
    for (let i = 0; i < FRAMES; i++) {
      if (video.videoWidth) {
        const blob = await toJpeg(video, video.videoWidth, video.videoHeight);
        if (blob) frames.push(blob);
      }
      flash();
      ring.style.strokeDashoffset = String(RING * (1 - (i + 1) / FRAMES));
      if (i < FRAMES - 1) await wait(FRAME_GAP_MS);
    }
    captureBtn.disabled = false;
    ring.style.strokeDashoffset = String(RING);
    if (!stream) return; // went back meanwhile
    if (!frames.length) {
      $("selfieTip").textContent = t(TIP);
      showError(t("g2_error_generic"));
      return;
    }
    stopCamera();
    showConfirm(frames);
  });

  async function shrink(file) {
    try {
      const bitmap = await createImageBitmap(file);
      return (await toJpeg(bitmap, bitmap.width, bitmap.height)) || file;
    } catch (e) {
      return file; // an old browser, or HEIC it cannot read: the laptop can
    }
  }

  // ---------- G3: finding you ----------
  function backToSelfie(code) {
    finding.hidden = true;
    stage.hidden = false;
    if (RETAKE.includes(code)) {
      // The photo itself was the problem, so go straight back to taking one.
      clearPhoto();
      startCamera();
    }
    showError(t(ERROR_TEXT[code] || (code === "network" ? "g2_error_network" : "g2_error_generic")), code === "wrong_pin");
  }

  let sending = false;
  $("usePhotoBtn").addEventListener("click", async () => {
    if (!photos || sending) return;
    sending = true;
    hideError();
    $("findingSelfie").src = previewUrl;
    const text = $("findingText");
    text.textContent = EVENT.photoCount ? t("g3_finding_you", { count: EVENT.photoCount }) : t("g3_finding_you_unknown");
    stage.hidden = true;
    finding.hidden = false;
    const slow = setTimeout(() => { text.textContent = t("g3_still_looking"); }, 10000);
    let body = {};
    let code = null;
    let stalled = null;
    try {
      const form = new FormData();
      const blobs = photos.length > 1 ? photos : [await shrink(photos[0])];
      blobs.forEach((blob, i) => form.append("selfie", blob, `selfie-${i}.jpg`));
      if (!submissionId) submissionId = newSubmissionId();
      form.append("submission_id", submissionId);
      form.append("consent", "on");
      form.append("adult", "on");
      if (pinInput) form.append("pin", pin);
      // A stalled connection (weak 4G) must not leave the guest on "Still looking" for ever.
      // The search itself takes a few seconds; 60 s covers a slow upload too.
      let ctl = null;
      try { ctl = new AbortController(); } catch (e) { /* very old browser: no timeout */ }
      stalled = setTimeout(() => { if (ctl) ctl.abort(); }, window.SNAP_SEND_TIMEOUT_MS || 60000);
      // A weak connection can drop one try: send the same selfie (same id) up to 3 times.
      let res = null;
      for (let attempt = 0, busy = 0; ; attempt++) {
        try {
          res = await fetch(`/api/e/${EVENT.publicId}/selfie`,
            ctl ? { method: "POST", body: form, signal: ctl.signal } : { method: "POST", body: form });
        } catch (err) {
          if (attempt >= 2 || (ctl && ctl.signal.aborted)) throw err;
          await new Promise((r) => setTimeout(r, attempt ? 5000 : 2000));
          continue;
        }
        // The edge is over its limit for the moment: keep the selfie here and send it again by
        // itself (same id), with a plain message, instead of losing it.
        if (res.status === 429 && EVENT.edge && busy < 30) {
          busy++;
          drop(res);
          clearTimeout(stalled);
          text.textContent = t("g3_busy_waiting");
          const wait = Math.min(120000, 1000 * (Number(res.headers.get("Retry-After")) || 30) * Math.min(busy, 4));
          await new Promise((r) => setTimeout(r, wait));
          try { ctl = new AbortController(); } catch (e) { ctl = null; }
          stalled = setTimeout(() => { if (ctl) ctl.abort(); }, window.SNAP_SEND_TIMEOUT_MS || 60000);
          attempt = -1;
          continue;
        }
        break;
      }
      body = await res.json().catch(() => ({}));
      if (!res.ok) code = body.error || "generic";
    } catch (e) {
      code = "network";
    }
    clearTimeout(stalled);
    clearTimeout(slow);
    sending = false;
    if (code === "network" && window.snapRelocate) {
      // This address may have stopped working because the laptop moved to a new one.
      if (await window.snapRelocate(EVENT.relay, EVENT.publicId, "/e/" + EVENT.publicId)) return;
    }
    if (code) { backToSelfie(code); return; }
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify({ token: body.token }));
      localStorage.setItem("snapmatch-last-event", EVENT.publicId);
    } catch (e) { /* private mode: the link itself still works */ }
    // next_url goes through the relay when there is one, and is otherwise relative, so it can
    // never lead to an old address. replace(): Back must not send the selfie again.
    location.replace(body.next_url || body.gallery_url);
  });
  }
})();
