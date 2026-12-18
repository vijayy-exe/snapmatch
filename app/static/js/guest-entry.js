// Guest entry flow: G1 (welcome/consent) -> G2 (selfie) -> G3 (finding you), all
// on one page (docs/13, docs/14). No framework, vanilla JS.
//
// Phase 1 part 3 removed the old G4 "save your link" step that used to sit at the
// end: G3 now redirects straight into the gallery, and saving the link is offered
// there instead, once the guest can see what it is they would be saving.
(function () {
  "use strict";

  const EVENT = window.SNAPMATCH_EVENT || {};
  const I18N = window.SNAPMATCH_I18N || { en: {} };
  const STORAGE_KEY = "snapmatch-guest-" + EVENT.publicId;
  let lang = window.SNAPMATCH_DEFAULT_LANG || "en";

  // docs/14 step 4 / docs/15 relay spec: the relay's /e/<public_id> stores a
  // #g= token (if present) against its own origin, then redirects here, to this
  // same /e/<public_id> page, still carrying #g=. That means a guest arriving
  // through the relay lands on G1 instead of their gallery unless this page
  // itself also recognises the fragment and hands off immediately -- the whole
  // point of going through the relay first was so the *relay's* localStorage
  // (not this origin's, which changes with every tunnel restart) remembers the
  // guest next time.
  (function handleRelayFragment() {
    const m = /[#&]g=([^&]+)/.exec(location.hash);
    if (m) location.replace("/g#g=" + m[1]);
  })();

  function t(key, vars) {
    let text = (I18N[lang] && I18N[lang][key]) || (I18N.en && I18N.en[key]) || key;
    if (vars) {
      for (const [k, v] of Object.entries(vars)) text = text.replace("{" + k + "}", v);
    }
    return text;
  }

  function applyI18n() {
    document.querySelectorAll("[data-i18n]").forEach((el) => {
      el.textContent = t(el.getAttribute("data-i18n"));
    });
    document.querySelectorAll("[data-i18n-aria]").forEach((el) => {
      el.setAttribute("aria-label", t(el.getAttribute("data-i18n-aria")));
    });
    document.querySelectorAll("[data-lang]").forEach((btn) => {
      btn.classList.toggle("active", btn.getAttribute("data-lang") === lang);
    });
    document.documentElement.lang = lang;
  }

  document.querySelectorAll("[data-lang]").forEach((btn) => {
    btn.addEventListener("click", () => {
      lang = btn.getAttribute("data-lang");
      applyI18n();
    });
  });
  applyI18n();

  // ---------- Returning guest shortcut (G1) ----------
  const returningBox = document.getElementById("returningGuest");
  const welcomeStep = document.getElementById("stepWelcome");
  function readSaved() {
    try {
      const raw = localStorage.getItem(STORAGE_KEY);
      return raw ? JSON.parse(raw) : null;
    } catch (e) {
      return null;
    }
  }
  function saveGuest(token, galleryUrl) {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify({ token, galleryUrl, savedAt: Date.now() }));
    } catch (e) {
      // localStorage unavailable (private mode) -- G4's other save options still work
    }
  }
  const saved = readSaved();
  if (saved && returningBox && welcomeStep) {
    returningBox.hidden = false;
    welcomeStep.hidden = true;
    const link = document.getElementById("returningGuestLink");
    if (link) link.href = saved.galleryUrl;
    document.getElementById("restartBtn")?.addEventListener("click", () => {
      returningBox.hidden = true;
      welcomeStep.hidden = false;
    });
  }

  // ---------- G1: consent gating ----------
  const consentBox = document.getElementById("consentBox");
  const adultBox = document.getElementById("adultBox");
  const pinInput = document.getElementById("pinInput");  // only present when event.pin_enabled (docs/17)
  const startBtn = document.getElementById("startSelfieBtn");
  function updateStartEnabled() {
    if (!startBtn) return;
    const pinOk = !pinInput || pinInput.value.length === 4;
    startBtn.disabled = !(consentBox?.checked && adultBox?.checked && pinOk);
  }
  consentBox?.addEventListener("change", updateStartEnabled);
  adultBox?.addEventListener("change", updateStartEnabled);
  pinInput?.addEventListener("input", updateStartEnabled);

  const stepSelfie = document.getElementById("stepSelfie");
  const stepFinding = document.getElementById("stepFinding");
  startBtn?.addEventListener("click", () => {
    welcomeStep.hidden = true;
    stepSelfie.hidden = false;
    startCamera();
  });

  // ---------- G2: selfie capture, preview, retake, resize ----------
  const selfieInput = document.getElementById("selfieInput");
  const previewImg = document.getElementById("selfiePreviewImg");
  const placeholder = document.getElementById("selfiePlaceholder");
  const selfieActions = document.getElementById("selfieActions");
  const errorBanner = document.getElementById("selfieErrorBanner");
  const usePhotoBtn = document.getElementById("usePhotoBtn");
  const retakeBtn = document.getElementById("retakeBtn");
  const g2Stage = document.getElementById("stepSelfie");
  let currentFile = null;

  // Visual upgrade Part 2.2: a circular "is this good?" confirmation before
  // sending, for *both* the file-input fallback and the live camera -- the
  // live camera used to submit immediately on capture with no review step.
  // Submission itself is still only ever triggered by usePhotoBtn's existing
  // click listener (bottom of this file) calling the unchanged submitSelfie().
  function showConfirm(previewSrc) {
    previewImg.src = previewSrc;
    previewImg.hidden = false;
    if (video) video.hidden = true;
    if (ovalMask) ovalMask.hidden = true;
    placeholder.hidden = true;
    if (cameraActions) cameraActions.hidden = true;
    selfieActions.hidden = false;
    g2Stage?.classList.add("confirming");
  }

  function resetToCapture() {
    previewImg.hidden = true;
    selfieActions.hidden = true;
    g2Stage?.classList.remove("confirming");
    hideError();
  }

  function showError(message) {
    if (!errorBanner) return;
    errorBanner.hidden = false;
    errorBanner.innerHTML =
      '<svg class="icon" aria-hidden="true"><use href="#icon-alert-circle"></use></svg>' +
      '<div class="g2-error-body"><div id="selfieErrorText"></div>' +
      '<button type="button" id="selfieRetryBtn" data-i18n="g7_retry"></button></div>';
    document.getElementById("selfieErrorText").textContent = message;
    document.getElementById("selfieRetryBtn").textContent = t("g7_retry");
    document.getElementById("selfieRetryBtn").addEventListener("click", () => {
      hideError();
      if (currentFile || capturedFrames) submitSelfie();
    });
  }
  function hideError() {
    if (errorBanner) errorBanner.hidden = true;
  }

  selfieInput?.addEventListener("change", () => {
    const file = selfieInput.files[0];
    if (!file) return;
    currentFile = file;
    showConfirm(URL.createObjectURL(file));
  });

  retakeBtn?.addEventListener("click", () => {
    currentFile = null;
    capturedFrames = null;
    resetToCapture();
    placeholder.hidden = false; // shown again unless startCamera() below hides it
    selfieInput.value = "";
    startCamera(); // no-op (safe) if the live camera isn't available here
  });

  // ---------- G2: live camera, 3 frames (phase 1 part 2) ----------
  // Several frames a third of a second apart, averaged server side, make the
  // stored vector far less dependent on one unlucky moment -- a blink, a turn, a
  // motion blur. getUserMedia needs a secure context, which LAN mode (plain HTTP)
  // is not, so the file input stays the fallback there and wherever the guest
  // declines the camera.
  const FRAME_COUNT = 3;
  const FRAME_GAP_MS = 333;
  const video = document.getElementById("selfieVideo");
  const cameraActions = document.getElementById("cameraActions");
  const captureBtn = document.getElementById("captureBtn");
  const selfiePick = document.getElementById("selfiePick");
  const ovalMask = document.getElementById("selfieOvalMask");
  const flashEl = document.getElementById("selfieFlash");
  const shutterRing = document.querySelector(".g2-shutter-ring circle");
  const RING_CIRCUMFERENCE = 226; // 2 * pi * r(36), matches the SVG in guest_form.html
  let stream = null;
  let capturedFrames = null;

  function flash() {
    if (!flashEl) return;
    flashEl.hidden = false;
    flashEl.classList.add("firing");
    requestAnimationFrame(() => {
      flashEl.classList.remove("firing");
      setTimeout(() => { flashEl.hidden = true; }, 150);
    });
  }
  function setRingProgress(fraction) {
    if (!shutterRing) return;
    shutterRing.style.strokeDashoffset = String(RING_CIRCUMFERENCE * (1 - fraction));
  }

  function cameraAvailable() {
    return window.isSecureContext && navigator.mediaDevices && navigator.mediaDevices.getUserMedia;
  }

  async function startCamera() {
    if (!cameraAvailable() || !video) return;
    try {
      stream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: "user", width: { ideal: 1280 }, height: { ideal: 1280 } },
        audio: false,
      });
    } catch (e) {
      return; // refused or no camera -- the file input fallback is already in place
    }
    video.srcObject = stream;
    try {
      await video.play();
    } catch (e) {
      /* some browsers need the muted+playsinline attrs, which the markup sets */
    }
    video.hidden = false;
    if (ovalMask) ovalMask.hidden = false;
    if (placeholder) placeholder.hidden = true;
    if (cameraActions) cameraActions.hidden = false;
    // With a live camera the frame is no longer a file picker; stop the label from
    // opening one when the guest taps the preview.
    selfiePick?.addEventListener("click", preventPickerWhileLive, true);
  }

  function preventPickerWhileLive(e) {
    if (stream) e.preventDefault();
  }

  function stopCamera() {
    if (stream) {
      stream.getTracks().forEach((track) => track.stop());
      stream = null;
    }
    if (video) {
      video.srcObject = null;
      video.hidden = true;
    }
    if (ovalMask) ovalMask.hidden = true;
  }

  function grabFrame(quality) {
    const w = video.videoWidth, h = video.videoHeight;
    if (!w || !h) return Promise.resolve(null);
    const scale = Math.min(1, 1280 / Math.max(w, h));
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(w * scale);
    canvas.height = Math.round(h * scale);
    // Drawn unmirrored on purpose: only the on-screen preview is flipped.
    canvas.getContext("2d").drawImage(video, 0, 0, canvas.width, canvas.height);
    return new Promise((resolve) => canvas.toBlob(resolve, "image/jpeg", quality));
  }

  const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

  captureBtn?.addEventListener("click", async () => {
    if (!stream) return;
    hideError();
    captureBtn.disabled = true;
    selfiePick?.classList.add("capturing");
    const frames = [];
    for (let i = 0; i < FRAME_COUNT; i++) {
      const blob = await grabFrame(0.85);
      if (blob) frames.push(blob);
      flash();
      setRingProgress((i + 1) / FRAME_COUNT);
      if (i < FRAME_COUNT - 1) await wait(FRAME_GAP_MS);
    }
    selfiePick?.classList.remove("capturing");
    captureBtn.disabled = false;
    setRingProgress(0);
    if (!frames.length) {
      showError(t("g2_error_generic"));
      return;
    }
    capturedFrames = frames;
    stopCamera();
    // Review before sending (Part 2.2) -- submission itself still only ever
    // happens from usePhotoBtn's click listener, unchanged, at the bottom of
    // this file.
    showConfirm(URL.createObjectURL(frames[frames.length - 1]));
  });

  function resizeToJpeg(file, maxSide, quality) {
    return new Promise((resolve) => {
      createImageBitmap(file)
        .then((bitmap) => {
          let w = bitmap.width, h = bitmap.height;
          const scale = Math.min(1, maxSide / Math.max(w, h));
          if (scale < 1) { w = Math.round(w * scale); h = Math.round(h * scale); }
          const canvas = document.createElement("canvas");
          canvas.width = w; canvas.height = h;
          canvas.getContext("2d").drawImage(bitmap, 0, 0, w, h);
          canvas.toBlob((blob) => resolve(blob || file), "image/jpeg", quality);
        })
        .catch(() => resolve(file)); // unsupported (old browser) -- upload the original
    });
  }

  async function submitSelfie() {
    if (!currentFile && !capturedFrames) return;
    hideError();
    stepSelfie.hidden = true;
    stepFinding.hidden = false;
    // G3 (visual upgrade Part 2.3): show the guest's own just-taken selfie in the
    // pulsing ring, not a generic spinner -- display only, never sent anywhere
    // beyond the existing API call below (same frames, same request).
    const findingSelfie = document.getElementById("findingSelfie");
    if (findingSelfie) {
      const preview = capturedFrames ? capturedFrames[0] : currentFile;
      if (preview) findingSelfie.src = URL.createObjectURL(preview);
    }
    const findingText = document.getElementById("findingText");
    findingText.textContent = EVENT.photoCount
      ? t("g3_finding_you", { count: EVENT.photoCount })
      : t("g3_finding_you_unknown");
    const stillLookingTimer = setTimeout(() => {
      findingText.textContent = t("g3_still_looking");
    }, 10000);

    try {
      const fd = new FormData();
      // Every frame goes under the same field name; the API takes one or several.
      if (capturedFrames) {
        capturedFrames.forEach((blob, i) => fd.append("selfie", blob, `selfie-${i}.jpg`));
      } else {
        fd.append("selfie", await resizeToJpeg(currentFile, 1280, 0.85), "selfie.jpg");
      }
      fd.append("consent", "on");
      fd.append("adult", "on");
      if (pinInput) fd.append("pin", pinInput.value);
      const res = await fetch(`/api/e/${EVENT.publicId}/selfie`, { method: "POST", body: fd });
      const body = await res.json().catch(() => ({}));
      clearTimeout(stillLookingTimer);

      if (!res.ok) {
        // Part 2.2: "the preview stays" -- capturedFrames/currentFile and the
        // circular confirm UI are left exactly as they were; the retry button
        // in showError() resubmits the same photo rather than forcing a
        // fresh capture. Only an explicit "Retake" tap (its own handler,
        // above) discards it and restarts the camera.
        stepFinding.hidden = true;
        stepSelfie.hidden = false;
        const key = {
          no_face: "g2_error_no_face",
          many_faces: "g2_error_many_faces",
          too_small: "g2_error_too_small",
          blurry: "g2_error_blurry",
          rate_limit: "g2_error_rate_limit",
          wrong_pin: "g1_error_wrong_pin",
        }[body.error] || "g2_error_generic";
        showError(t(key));
        return;
      }

      saveGuest(body.token, body.gallery_url);
      // Phase 1 part 3: straight to the photos, no "here is your link" step and no
      // tap in between -- the gallery itself offers saving the link afterwards.
      // next_url (not gallery_url) is the one to follow: it goes through the relay
      // when there is one, and is otherwise relative, so it cannot send the guest
      // to a stale absolute host. replace(), not assign(), so Back cannot resubmit.
      location.replace(body.next_url || body.gallery_url);
    } catch (e) {
      clearTimeout(stillLookingTimer);
      // Same reasoning as the !res.ok branch above: a network failure isn't a
      // bad photo, so keep it and let the retry button resend it.
      stepFinding.hidden = true;
      stepSelfie.hidden = false;
      showError(t("g2_error_network"));
    }
  }
  usePhotoBtn?.addEventListener("click", submitSelfie);

  // G4's old "here is your link" sheet lived here. Phase 1 part 3 removed it:
  // the guest now lands straight in their photos, and the gallery's own header
  // offers saving the link once they can see what they are saving.
})();
