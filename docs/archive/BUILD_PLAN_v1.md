# Build plan for Claude Code

Wedding: **27 January 2027**. Code freeze 20 Jan.

Do the tasks in order. Each one has a prompt to paste into Claude Code and a "done when" check. Claude Code reads `CLAUDE.md` automatically, so prompts stay short. Target dates come from [docs/10-wedding-plan.md](docs/10-wedding-plan.md).

## Task 0: Set up the repo (10 minutes, you)
1. Copy this whole `snapmatch` folder to your laptop.
2. In it: `git init`, then a first commit.
3. Optional: create a **private** GitHub repo and push (free).
4. Open Claude Code in the folder.

---

## Task 1: Finish and run the draft (target 6 Dec)
**Prompt**
> Read CLAUDE.md and every file in app/. The code is an untested draft. Do the following, then run the app and fix whatever breaks:
> 1. Write scripts/fetch_models.py: download the face_recognition_models 0.3.0 source tarball from PyPI (https://pypi.org/project/face-recognition-models/), extract only shape_predictor_5_face_landmarks.dat and dlib_face_recognition_resnet_model_v1.dat into models/, skip if already there. Add models/ and data/ to .gitignore.
> 2. Write app/static/style.css: clean, mobile first, system fonts, works in light and dark mode. Cover every class used in app/templates.
> 3. Write app/static/upload.js for event.html: upload the chosen files in batches of 5 with fetch (Accept: application/json), show a progress bar and errors, support drag and drop, then poll status.json every 3 s until pending is 0 and refresh the stats.
> 4. Add SNAP_ALLOW_SIGNUP to app/config.py; when 0, /signup returns 403.
> 5. Load .env automatically if present (small parser, no new dependency needed, or python-dotenv).
> Start the app with uvicorn, create an account, an event, upload a few photos, open the guest page, submit a selfie, open the .eml from data/outbox and the gallery link. Fix every error you hit.

**Done when**: you can do the full flow in your browser, and the email in `data/outbox` opens a gallery with the right photos.

---

## Task 2: Tests (target 10 Dec)
**Prompt**
> Add pytest tests in tests/. Use a temp SNAP_DATA_DIR and SNAP_START_WORKER=0, and call app.matching.run_once() to process photos. Download test images once into tests/fixtures/ (gitignored) from https://raw.githubusercontent.com/ageitgey/face_recognition/master/examples/ : obama.jpg, obama2.jpg, biden.jpg, two_people.jpg, knn_examples/test/obama_and_biden.jpg, knn_examples/train/rose_leslie/img1.jpg. Test:
> - Obama selfie matches obama2.jpg, two_people.jpg and obama_and_biden.jpg, not biden.jpg or rose_leslie.
> - A photo uploaded after the guest signs up is matched and a "new photos" email is sent (set SNAP_NOTIFY_DEBOUNCE=0).
> - A guest token cannot load a photo that did not match them (404). Another photographer cannot open the event (404).
> - "Delete my data" removes the guest and matches. purge_expired removes an event past retention including files.
> - Selfie with no face shows an error. No file is written for the selfie anywhere under data/.
> - Consent and 18+ boxes are required.

**Done when**: `pytest -q` passes.

---

## Task 3: Import a whole folder (target 13 Dec)
The photographer will hand over thousands of photos on a drive or Google Drive. Browser upload is too slow for that.

**Prompt**
> Add a CLI: `python -m app.cli import-folder --event <event id> <folder>` that walks the folder (recursive), imports JPEG/PNG/WebP files with storage.save_photo, skips files already imported (store a SHA1 of the file bytes on Photo and check it), prints progress, and works while the server is running. Also `python -m app.cli process` to run the worker once in the foreground with a progress count, and `python -m app.cli stats --event <id>`. Add tests.

**Done when**: importing a folder of 500 photos works and running it twice imports nothing new.

---

## Task 4: Real email with Gmail (target 17 Dec)
**Prompt**
> Make email work with Gmail SMTP using the SNAP_SMTP_* settings in .env.example. Add retries with backoff, and a daily send counter stored in the database that stops sending at SNAP_MAIL_DAILY_CAP (default 400) and resumes the next day, keeping unsent notifications queued. Add `python -m app.cli test-email <address>`. Make sure the email has a plain text and HTML part, and that the gallery link uses SNAP_BASE_URL.

**You**: create the Gmail account, turn on 2 step verification, make an app password, put it in `.env`.

**Done when**: a test email lands in your inbox, not spam.

---

## Task 5: Phone polish (target 20 Dec)
**Prompt**
> Improve the guest pages for phones on slow mobile data:
> - Resize the selfie in the browser to 1280px max side, JPEG 0.85, before upload (canvas). Keep the file input fallback.
> - Accept HEIC from iPhones on the server using pillow-heif (free).
> - Gallery: lazy loading, tap to open a full screen viewer with swipe, "Download" and "Share" (Web Share API) buttons, "Download all" zip of web size photos plus a separate originals zip.
> - Add a Tamil version of the guest form notice and buttons with a language toggle. Mark the Tamil text "to be checked by a native speaker".
> - Check every page at 360px width. No horizontal scroll.
> Take screenshots with Playwright at 360px and show me.

**Done when**: the flow feels fast on your phone over mobile data.

---

## Task 6: Guest uploads (target 3 Jan)
**Prompt**
> Implement guest uploads exactly as specified in docs/09-guest-uploads.md: event settings (guest_uploads, guest_uploads_need_approval, shared_album, guest_upload_limit), Photo fields (source, uploader_guest_id, approved, phash, reported), reports table, "Add your photos" on the gallery page for verified guests, upload rights checkbox, EXIF and GPS removal, duplicate skip by perceptual hash (dHash with Pillow, Hamming distance <= 6), "My uploads" tab with delete, "Report" button that hides the photo for everyone, a dashboard section for guest photos with approve, hide, delete and block uploader, and "Delete my data" asking whether to delete uploads too. Matching must ignore unapproved or reported photos. Add tests for each rule.

**Done when**: a guest upload of a photo with you in it shows up in your gallery and the uploader's "My uploads", and a reported photo disappears for both.

---

## Task 7: Tune matching on family photos (target 10 Jan)
**Prompt**
> Write scripts/tune_threshold.py. Input: a folder of labelled selfies (file name = person name, e.g. amma.jpg) and a folder of event photos. For each threshold from 0.40 to 0.65 in steps of 0.01, report per person and overall: photos matched, and let me label a sample. Simplest approach: write an HTML report per threshold showing each person's matched thumbnails so I can eyeball false matches, plus a CSV of distances. Recommend the highest threshold with no false matches in my labels.

**You**: collect 10 to 15 selfies of relatives and 200 or more old family photos (with consent from those relatives).

**Done when**: you pick a threshold and set it on the event.

---

## Task 8: Deploy for free (target 10 Jan, before the family test in task 7)
Pick **one**.

**Choice A: Oracle Always Free VM (recommended, runs 24/7)**
> Write deploy/oracle.md and the files it needs to run this app on an Oracle Cloud Always Free Ubuntu ARM VM: install steps, a systemd service for uvicorn (1 worker, since the worker thread is in process), Caddy as a reverse proxy with automatic HTTPS for a DuckDNS subdomain, a DuckDNS update cron, upload size limit of 50 MB in Caddy, firewall rules for ports 80 and 443 (both the OCI security list and iptables on the VM), a nightly backup of data/ with tar, and how to update the app with git pull. No paid services.

**Choice B: laptop + Cloudflare quick tunnel**
> Write deploy/laptop.md and a script that starts uvicorn and `cloudflared tunnel --url http://localhost:8000`, reads the trycloudflare URL from cloudflared's output, and updates a GitHub Pages redirect repo. Create that redirect page: index.html that forwards ?e=<code> to TARGET/e/<code> and ?g=<token> to TARGET/g/<token>, where TARGET is one line the script rewrites and pushes. The app must use the GitHub Pages address for SNAP_BASE_URL, and build guest and gallery links in the ?e= and ?g= form when a new setting SNAP_LINK_STYLE=redirect is set. Also stop the laptop from sleeping while the script runs (Windows and Mac instructions).

**Done when**: from your phone on mobile data, the printed style link opens the guest page over HTTPS.

---

## Task 9: Load test and backup (target 15 Jan)
**Prompt**
> Write scripts/load_test.py that simulates 50 guests submitting selfies within 2 minutes against a running server (use httpx with asyncio and the test fixtures), and reports failures and response times. Then make sure the server copes: if selfie processing blocks the event loop, move face detection for selfies into a thread pool (run_in_threadpool) and cap concurrent detections to the CPU count. Add `python -m app.cli backup <dest>` that copies the SQLite DB safely (sqlite backup API) and photos.

**Done when**: 50 signups in 2 minutes, all succeed, each under 10 s.

---

## Task 10: Wedding materials (target 18 Jan)
**Prompt**
> Improve /dashboard/events/<id>/poster: an A4 poster and a page of 8 table cards (A4, cut lines), with the couple's names, a short line in English and Tamil, and the QR. Add a ready to paste WhatsApp message with the guest link for the family groups. Printable with the browser's print dialog.

**You**: print, place, tell the MC.

---

## After the wedding
- Import photographer photos with `python -m app.cli import-folder` as each batch arrives. Guests get emails automatically.
- Watch the Gmail daily cap in `stats`.
- After 60 days the purge deletes everything. Keep your own copy of the photos separately.

## If time is short
Must have for the wedding: tasks 1, 2, 3, 4, 8, 10. Nice to have: 5, 6, 7, 9. Skip 6 first if needed; it is the biggest.
