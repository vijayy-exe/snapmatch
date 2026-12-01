// Guest entry flow: G1 (welcome/consent) -> G2 (selfie) -> G3 (finding you) -> G4
// (save your link), all on one page (docs/13, docs/14). No framework, vanilla JS.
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
  const startBtn = document.getElementById("startSelfieBtn");
  function updateStartEnabled() {
    if (!startBtn) return;
    startBtn.disabled = !(consentBox?.checked && adultBox?.checked);
  }
  consentBox?.addEventListener("change", updateStartEnabled);
  adultBox?.addEventListener("change", updateStartEnabled);

  const stepSelfie = document.getElementById("stepSelfie");
  const stepFinding = document.getElementById("stepFinding");
  startBtn?.addEventListener("click", () => {
    welcomeStep.hidden = true;
    stepSelfie.hidden = false;
  });

  // ---------- G2: selfie capture, preview, retake, resize ----------
  const selfieInput = document.getElementById("selfieInput");
  const previewImg = document.getElementById("selfiePreviewImg");
  const placeholder = document.getElementById("selfiePlaceholder");
  const selfieActions = document.getElementById("selfieActions");
  const errorBanner = document.getElementById("selfieErrorBanner");
  const usePhotoBtn = document.getElementById("usePhotoBtn");
  const retakeBtn = document.getElementById("retakeBtn");
  let currentFile = null;

  function showError(message) {
    if (!errorBanner) return;
    errorBanner.hidden = false;
    errorBanner.innerHTML = "";
    errorBanner.className = "banner banner-danger";
    errorBanner.textContent = message;
  }
  function hideError() {
    if (errorBanner) errorBanner.hidden = true;
  }

  selfieInput?.addEventListener("change", () => {
    const file = selfieInput.files[0];
    if (!file) return;
    currentFile = file;
    previewImg.src = URL.createObjectURL(file);
    previewImg.hidden = false;
    placeholder.hidden = true;
    selfieActions.hidden = false;
    hideError();
  });

  retakeBtn?.addEventListener("click", () => {
    currentFile = null;
    previewImg.hidden = true;
    placeholder.hidden = false;
    selfieActions.hidden = true;
    selfieInput.value = "";
    hideError();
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
    if (!currentFile) return;
    hideError();
    stepSelfie.hidden = true;
    stepFinding.hidden = false;
    const findingText = document.getElementById("findingText");
    findingText.textContent = EVENT.photoCount
      ? t("g3_finding_you", { count: EVENT.photoCount })
      : t("g3_finding_you_unknown");
    const stillLookingTimer = setTimeout(() => {
      findingText.textContent = t("g3_still_looking");
    }, 10000);

    try {
      const resized = await resizeToJpeg(currentFile, 1280, 0.85);
      const fd = new FormData();
      fd.append("selfie", resized, "selfie.jpg");
      fd.append("consent", "on");
      fd.append("adult", "on");
      const res = await fetch(`/api/e/${EVENT.publicId}/selfie`, { method: "POST", body: fd });
      const body = await res.json().catch(() => ({}));
      clearTimeout(stillLookingTimer);

      if (!res.ok) {
        stepFinding.hidden = true;
        stepSelfie.hidden = false;
        const key = {
          no_face: "g2_error_no_face",
          many_faces: "g2_error_many_faces",
          too_small: "g2_error_too_small",
          blurry: "g2_error_blurry",
          rate_limit: "g2_error_rate_limit",
        }[body.error] || "g2_error_generic";
        showError(t(key));
        return;
      }

      saveGuest(body.token, body.gallery_url);
      openSaveLinkSheet(body);
    } catch (e) {
      clearTimeout(stillLookingTimer);
      stepFinding.hidden = true;
      stepSelfie.hidden = false;
      showError(t("g2_error_network"));
    }
  }
  usePhotoBtn?.addEventListener("click", submitSelfie);

  // ---------- G4: save your link ----------
  function openSaveLinkSheet(result) {
    const sheet = document.getElementById("saveLinkSheet");
    if (!sheet) {
      location.href = result.gallery_url;
      return;
    }
    const count = result.matches_count || 0;
    const foundLine = count === 0 ? t("g4_found_none")
      : count === 1 ? t("g4_found_photos", { count }) : t("g4_found_photos_plural", { count });

    const isIOS = /iphone|ipad|ipod/i.test(navigator.userAgent);
    sheet.innerHTML = `
      <h2 class="h2">${t("g4_title")}</h2>
      <p class="text-small">${t("g4_body")}</p>
      <p class="text-small">${foundLine}</p>
      <div style="display:flex;flex-direction:column;gap:var(--s2);margin:var(--s4) 0">
        <a class="btn" href="https://wa.me/?text=${encodeURIComponent(result.gallery_url)}" target="_blank" rel="noopener">${t("g4_whatsapp")}</a>
        <button type="button" class="btn btn-secondary" id="g4CopyBtn">${t("g4_copy")}</button>
        <button type="button" class="btn btn-ghost" id="g4HomeScreenBtn">${t("g4_home_screen")}</button>
        ${EVENT.deliveryEmail ? `
        <form id="g4EmailForm" style="display:flex;gap:var(--s2)">
          <input type="email" name="email" placeholder="you@example.com" style="flex:1;min-height:44px;border:1px solid var(--border);border-radius:var(--r-sm);padding:0 var(--s3)" required>
          <button type="submit" class="btn btn-secondary">${t("g4_email_button") || "Email me"}</button>
        </form>` : ""}
      </div>
      <div id="g4HomeScreenSteps" class="home-screen-steps">
        <p class="text-small"><b>${isIOS ? t("g4_home_screen_ios_title") : t("g4_home_screen_android_title")}</b><br>
        ${isIOS ? t("g4_home_screen_ios_steps") : t("g4_home_screen_android_steps")}</p>
      </div>
      <button type="button" class="btn btn-ghost btn-full" data-sheet-close="saveLinkSheet">${t("g4_done")}</button>
    `;
    sheet.removeAttribute("hidden");
    document.getElementById("saveLinkSheetBackdrop")?.removeAttribute("hidden");

    document.getElementById("g4CopyBtn")?.addEventListener("click", async (e) => {
      try {
        await navigator.clipboard.writeText(result.gallery_url);
        e.target.textContent = t("g4_copied");
      } catch (err) {
        /* clipboard blocked -- the link is still shown via WhatsApp/share options */
      }
    });
    document.getElementById("g4HomeScreenBtn")?.addEventListener("click", () => {
      document.getElementById("g4HomeScreenSteps").classList.add("active");
    });
    document.getElementById("g4EmailForm")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const email = new FormData(e.target).get("email");
      try {
        await fetch("/api/g/email", {
          method: "POST",
          headers: { "X-Guest-Token": result.token },
          body: new URLSearchParams({ email }),
        });
        window.showToast && window.showToast(t("g4_email_sent") || "Saved.", "success");
      } catch (err) {
        window.showToast && window.showToast(t("g2_error_network"), "error");
      }
    });

    // Closing the sheet (Done) is the natural end of the entry flow -- go to the gallery.
    const closeBtn = sheet.querySelector('[data-sheet-close="saveLinkSheet"]');
    closeBtn?.addEventListener("click", () => {
      location.href = result.gallery_url;
    });
  }
})();
