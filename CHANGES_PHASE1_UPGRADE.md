# Phase 1 upgrade: better matching, photos on the same page, "Is this you?"

For Claude Code. Apply to the code that exists now. File names follow CLAUDE.md; if a file differs, find the matching code first. Keep CLAUDE.md hard rules (dlib only, selfie never written to disk, token only in URL fragment or `X-Guest-Token`). Commit after each part with `pytest -q` passing.

Values marked [tune] are starting points. Part 5 sets them from real data.

## Part 1: Matching accuracy

**app/faces.py**
- Detect with `detector.run(arr, upsample, 0)` to get a score per face. Return `height_px` (box height in original pixels), `det_score`, and `sharpness` (variance of Laplacian on the face crop, NumPy, same function as the selfie check) on `DetectedFace`.
- Add `num_jitters` argument to the descriptor call. Selfies use `SNAP_SELFIE_JITTERS` (10 [tune]); event photos keep 1. (dlib only averages jitters when the value is above 1, so today the selfie gets none.)

**app/config.py**: add `SNAP_SELFIE_JITTERS`, `SNAP_MIN_FACE_PX` (60 [tune]), `SNAP_MIN_DET_SCORE` (0, off), `SNAP_MIN_FACE_SHARPNESS` (0, off), `SNAP_MATCH_MARGIN` (0.05 [tune]), `SNAP_MAYBE_GAP` (0.05 [tune]).

**app/db.py + Alembic migration**
- `faces`: add `height_px`, `det_score`, `sharpness`.
- New `guest_vectors(id, guest_id, kind, vector, source_face_id null, created_at)`, kind = `selfie | confirmed | negative`. Move each guest's current selfie vector into it.
- `matches`: add `band` (`strong | maybe`) and `confirmed` (bool).
- `events`: add `maybe_threshold` (= `match_threshold` + `SNAP_MAYBE_GAP`).
- Delete my data, Reset my link and purge also delete `guest_vectors`.

**app/matching.py**
1. Skip faces below `SNAP_MIN_FACE_PX`, `SNAP_MIN_DET_SCORE` or `SNAP_MIN_FACE_SHARPNESS` (keep them stored, never match them).
2. Guest to face distance = min distance to that guest's `selfie` and `confirmed` vectors. Reject the face if it is nearer to one of the guest's `negative` vectors.
3. One face, one guest: for each face find the nearest and second nearest guest. Strong match only for the nearest, only if distance ≤ `match_threshold` and the gap to the second is ≥ `SNAP_MATCH_MARGIN`.
4. Otherwise, if distance ≤ `maybe_threshold`, store as `band = maybe`.
5. Each guest matches at most one face per photo.
6. Gallery, feed, zip and image signing only use `band = strong` or `confirmed = true` and not hidden.
7. Add `rematch_guest(guest_id)` used by Parts 2 and 3, and a command `python -m app.tools.rescan_faces` that fills the new face fields for existing photos without duplicating faces.

**"Not me"** (viewer): also add the face's vector as a `negative` for that guest, then `rematch_guest`.

## Part 2: Selfie from several frames

**Selfie page JS**: on HTTPS use `getUserMedia` with a live preview; after the tap take 3 frames about a third of a second apart, resize each to 1280 px JPEG 0.85, send all in one POST. On plain HTTP (LAN mode) or if the camera is refused, keep the current file input with one photo.

**Selfie API**: run the existing checks on each frame, drop failed ones, need at least one good frame (else return the usual error code). Store the mean of the good vectors as the `selfie` vector. Frames stay in memory only.

## Part 3: Photos on the same page, share link separate

**Selfie page JS**, after a successful POST (`{token, matches_count, candidates_count}`):
- Show "Finding you" while waiting, then `location.replace("https://<relay>/e/<public_id>#g=<token>")` (LAN mode: `location.replace("/g#g=<token>")`). No link page, no tap needed. `replace` so Back does not resubmit.
- Delete the old "here is your link" page and template.

**Gallery page**
- Add a **Share link** button in the header that opens the existing save link sheet (WhatsApp to self, Copy, Add to home screen).
- The sheet no longer opens by itself. Show a small dismissible banner once: "Save your link so you can come back."

## Part 4: "Is this you?" step

Reading of "3 face decision": after the selfie, show up to 3 small face crops from the event photos that look closest to the guest; the guest taps **Me** or **Not me** on each. (Not 3 selfies to choose from.)

**Guest API** (guest app only, `X-Guest-Token`):
- `GET /api/me/candidates`: up to 3 faces from different photos: the nearest strong match, then the two nearest `maybe` faces (fill with strong matches nearest the threshold if fewer). Each has a signed crop URL.
- `GET /img/face/<face_id>?sig=...`: crop of the face box plus padding, about 160 px, made on the fly from the web size image, never stored. Signature over face id, guest id and day. 404 unless the face is within `maybe_threshold` of this guest.
- `POST /api/me/candidates/<face_id>` with `me | not_me`. Me: add `confirmed` vector, set the match `confirmed`, `band = strong`. Not me: add `negative`, drop the match. Both call `rematch_guest`.

**Screen** shown before the grid when `candidates_count > 0`: title "Is this you?", line "Tap Me or Not me. This helps us show only your photos.", 3 crop cards with two buttons each, and Skip. If the guest says Not me to the nearest strong match, offer "Your selfie may not have worked well. Take another?" with Retake. Later, when new maybe faces exist, show a gallery card "Help us find you (N)", at most once a day.

Note for Vijay: this lets a guest see a small face crop that may turn out to be someone else. Only crops, never full photos, and only close lookalikes.

## Part 5: Measure and set the values

**bench/accuracy_eval.py** (create or extend): input `bench/data/small/` (gitignored) with `selfies/<person>/1.jpg..3.jpg`, `photos/*.jpg`, `labels.csv` (`photo,people`, names separated by `;`). Import `app.matching` (no copied logic). Sweep `match_threshold`, `SNAP_MATCH_MARGIN`, `SNAP_MIN_FACE_PX` and jitters from flags. Print precision, recall, wrong photos per guest and maybe count per setting. `--pick --min-precision 0.98` prints the best recall setting that meets it. Write a CSV and an HTML page of false matches and misses.

Run it once before Part 1 (baseline) and again after Part 4. Set the [tune] defaults from the result and write the numbers, machine and date into CLAUDE.md "Matching facts".

**You**: 8 to 10 people who agree, 3 selfies each, photos they are in plus lookalikes (siblings, cousins).

## Tests to add
Two siblings and one face; late guest takes a clearly nearer face; negative vector blocks a face; small face never matches; frames with one bad; token never in any request path or query; crop URL tampering and a crop outside the guest's candidates return 404; Me and Not me change the gallery; Delete my data removes `guest_vectors`.
