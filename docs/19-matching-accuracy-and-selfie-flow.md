# 19. Matching accuracy and the selfie flow

Written 4 Dec 2026 after Vijay tested the phase 1 build. This doc wins over docs 13, 14 and 16 where they conflict on matching or on what happens right after the selfie. Tasks are T21 to T27 in BUILD_PLAN.md.

## What Vijay saw
1. Wrong people show up in a guest's gallery, and some photos do not contain the guest at all.
2. After the selfie the app shows a link to the photo page. He wants the photos on the same page (or an automatic redirect), with sharing the link as a separate option.
3. He wants a "3 face decision" after the selfie, so the guest picks and misclassification is prevented.

## How we read the "3 face decision"
**Chosen reading**: after the selfie, the app shows up to 3 small face crops from the event photos that look closest to the guest. The guest taps "Me" or "Not me" on each. Faces marked "Me" become extra anchors for that guest; faces marked "Not me" become negatives. Matching then reruns with these. This is the version that most directly prevents wrong photos, because the guest checks real event faces (makeup, stage light, angles) that a selfie cannot show.

**Alternative reading**: the guest takes 3 selfies and picks the best one. This helps less, since all 3 selfies share the same light and angle, and picking the "best" one is hard for a guest to judge. We still use several selfie frames, but silently (see Fix 2), not as a choice for the guest.

Vijay: if you meant the alternative, say so and only T26 changes.

## Likely causes in the current code
These come from reading the draft in `app/faces.py` and `app/matching.py`. T21 checks them against the real phase 1 code on Vijay's Mac, which may differ.

| # | Cause | Where | Why it gives wrong matches |
|---|-------|-------|----------------------------|
| C1 | One selfie vector is the whole identity | `Guest.embedding` | One bad frame (blur, tilt, odd light) moves the vector, and every comparison inherits the error |
| C2 | One fixed threshold, 0.55, for everyone | `config.py`, `match_guest` | No measured value yet (T10 not run). dlib trained the model to keep identities apart at radius 0.6 ([dlib-models README](https://github.com/davisking/dlib-models)), so 0.55 is only a little stricter than the model's own boundary. Lookalike relatives at a wedding sit near that line |
| C3 | Any face in a photo can match | `match_photo` takes the min distance over all faces | Group photos have many faces, so many chances for one stranger to fall under the threshold |
| C4 | No check that the face is the guest's best fit | `match_photo`, `match_guest` | Two siblings can both match the same face. Nothing asks "is this face closer to another guest?" |
| C5 | Small and blurry event faces are kept | `faces.py` keeps every HOG detection; upsample 1 finds tiny faces | Vectors from small or blurry faces are noisy and land near many people |
| C6 | HOG detector | `dlib.get_frontal_face_detector()` | Misses side faces and returns some false detections. A false "face" (pattern on a saree, a poster) gets a vector and can match someone |
| C7 | `num_jitters` is 1 | `compute_face_descriptor(arr, shape, 1)` | dlib averages random jitters only when num_jitters is above 1, so the selfie vector gets no smoothing |
| C8 | "Not me" only hides one photo | `Match.hidden` | The same wrong face keeps matching in other photos of that person |

The face_recognition project README also warns the dlib model "does not work very well on children" at the default threshold **[Verify]**, which matters at a wedding.

## Fixes
Each fix has a setting so values come from data (T27), not guesses. Starting values marked **[Assumption]** are placeholders until T27.

### Fix 1: Store face quality, filter weak faces (C5, C6)
- For each event face store: `height_px` (from the box, in original pixels), `det_score` (use `detector.run(img, upsample, 0)` which returns scores), `sharpness` (variance of Laplacian on the face crop, same function as the selfie check).
- Faces below `SNAP_MIN_FACE_PX` or `SNAP_MIN_DET_SCORE` or `SNAP_MIN_FACE_SHARPNESS` are kept in the table (for the organiser and for reruns) but never matched. Start: min face 60 px, the lower bucket edge in doc 16 B7 **[Assumption]**; det score and sharpness off until T27 measures them.
- One command rescans existing photos so old faces get these fields.

### Fix 2: Better selfie anchor (C1, C7)
- Capture several frames. On HTTPS (tunnel and relay) use `getUserMedia` with a live preview and grab 3 frames over about a second after the guest taps. On plain HTTP (LAN mode) the browser blocks the camera stream, so fall back to the current file input with one photo.
- Each frame goes through the selfie checks (exactly one face, size, sharpness). Drop failed frames; need at least one good frame.
- Selfie vectors use `SNAP_SELFIE_JITTERS` (start 10 **[Assumption]**, T27 checks the time cost on the Mac). Event photos keep 1 for speed unless T27 shows the cost is fine.
- Anchor = mean of the good frame vectors. Only vectors are stored, never frames (CLAUDE.md rule 3).

### Fix 3: Several anchors and negatives per guest (C1, C8)
- New table `guest_vectors (id, guest_id, kind, vector, source_face_id null, created_at)` where kind is `selfie`, `confirmed` or `negative`.
- Distance from guest to a face = smallest distance to any `selfie` or `confirmed` vector.
- A face is rejected for a guest if it is closer to one of that guest's `negative` vectors than to their nearest anchor.
- "Not me" in the viewer adds the matched face's vector as a `negative` and reruns that guest.
- "Delete my data" and "Reset my link" remove these rows too. Purge removes them with the event.

### Fix 4: One face goes to one guest (C3, C4)
- For each face, find the nearest guest and the second nearest. Match only the nearest, and only if the gap between them is at least `SNAP_MATCH_MARGIN` (start 0.05 **[Assumption]**). If the gap is smaller, the face goes to the "maybe" band for the nearest guest instead.
- Within one photo, each guest matches at most one face.
- New guests arriving later can take a face from an earlier guest when they are clearly nearer. Do this in the rematch, and record the reason so it can be debugged.

### Fix 5: Strict threshold plus a "maybe" band (C2)
- `strict_threshold` (per event, start at the current 0.55 until T27 picks it) and `maybe_threshold` (start strict + 0.05 **[Assumption]**).
- Under strict and passing the margin: normal match, shown in the gallery.
- Between strict and maybe, or failing the margin: stored as `band = maybe`. Not in the gallery. Only used as candidates for the confirm step (Fix 6). Confirming promotes it.
- Organiser can move both values per event in the O9 settings, within limits T27 sets.

### Fix 6: Confirm step, the "3 face decision" (all causes)
- Right after the first search, if there are candidates, show screen **G3b "Is this you?"** with up to 3 face crops, each from a different photo:
  1. the nearest strict match (checks the selfie worked),
  2. and 3. the two nearest maybe faces; if there are fewer, fill with the next strict matches nearest the threshold.
- Each crop has "Me" and "Not me". "Skip" is always allowed.
- "Me": add the face vector as `confirmed`, mark that match confirmed, rerun the guest.
- "Not me": add as `negative`, drop that match, rerun the guest.
- If the guest says "Not me" to the nearest strict match, show "Your selfie may not have worked well. Take another?" with Retake.
- If no photos are indexed yet, skip G3b. Later, when the guest has maybe faces, the gallery shows a small card "Help us find you (3)" that opens the same screen. At most one card per day.
- **Privacy rule**: G3b shows a tight face crop (face box plus a little padding, served at about 160 px), never the full photo, and only for faces within `maybe_threshold` of this guest. Crops are made on the fly from the web variant, not stored, and the URL is signed over face id, guest id and day like other images. This is a small change to rule 4 in CLAUDE.md (a guest may see a crop of a face that turns out not to be theirs). **Decision for Vijay**: accept this, or limit G3b to strict matches only (safer, but catches fewer errors). Recommendation: accept, crop only.

### Fix 7: Better free detector (optional, C6)
- dlib's CNN detector `mmod_human_face_detector.dat` handles more angles than HOG. The dlib-models README releases its model files into the public domain **[Verify the training data note before the product launch]**. It is much slower on CPU, so only try it for selfies, or for event photos if T27 shows the Mac keeps up.
- It is a new model file, so CLAUDE.md rule 2 needs Vijay's yes first. Behind a setting `SNAP_DETECTOR=hog|cnn`, default hog.

## Measuring: test set and threshold script
Extends doc 16 B7 (`bench/accuracy_eval.py`). Do the small set now; the full D1 set stays in T10.

**Small labelled set (Vijay)**: 8 to 10 people who agree, 3 selfies each, and the event style photos they appear in, plus photos with lookalikes (siblings, cousins) and children if they agree. Put in `bench/data/small/` (gitignored):
```
selfies/<person>/1.jpg 2.jpg 3.jpg
photos/*.jpg
labels.csv        photo,people        (people separated by ;  empty means nobody from the list)
```
Photo level labels are enough. A helper `bench/label_photos.py` makes a simple local HTML contact sheet to tick names per photo and writes labels.csv.

**Script** `bench/accuracy_eval.py`:
- Runs the real matching code (imports `app.matching`, no copy of the logic), so it tests what ships.
- Sweeps strict threshold, maybe threshold, margin, min face px, and jitters (on or off). Grid ranges come from flags.
- For each setting prints precision, recall and F1 at photo level, wrong photos per guest, and how many photos land in the maybe band.
- `--pick --min-precision P` prints the setting with the best recall whose precision is at least P. Doc 16 targets 98% **[target from doc 01, not measured]**.
- Writes CSV plus an HTML page of false matches and misses as thumbnails, so Vijay can see why.
- Baseline: run once against the current code before any fix. That shows how bad things are and which fix helps most.

## Guest flow after the selfie
Replaces the "link page" in the phase 1 build. Follows doc 14 (token only in the URL fragment or `X-Guest-Token`, never in a path or query string).

1. G2 selfie. Tap "Use this photo" (or capture with frames).
2. G3 "Finding you" on the same page while the POST runs.
3. Response `{token, matches_count, candidates_count}`. JS saves the token (localStorage on the current origin) and:
   - with the relay: `location.replace("https://<relay>/e/<public_id>#g=<token>")`, the relay stores the token and forwards to the gallery, which opens straight away. This is automatic, the guest taps nothing.
   - in LAN mode: `location.replace("/g#g=<token>")`.
4. The gallery opens on G3b if `candidates_count > 0`, then the grid. Photos load in place with the usual polling.
5. **Share link is a separate button** in the gallery header ("Save link"), opening the G4 sheet (WhatsApp to self, Copy, Add to home screen, optional email). G4 no longer opens by itself. Instead a small dismissible banner "Save your link so you can come back" shows on the first visit.
6. Remove the old link page and its template (in the draft this is `guest_sent.html`).
7. Back button from the gallery must not resubmit the selfie (that is why `replace`, not a normal navigation).

## Screens to add to doc 13
- **G3b Is this you?**: title "Is this you?", line "Tap Me or Not me. This helps us show only your photos." 3 crop cards in a row at 360 px, each with two buttons. "Skip" link. States: loading skeletons, one or two candidates only, error "Could not load. Skip for now" with Skip.
- **Gallery card**: "Help us find you (N)" when maybe faces exist.
- **G2 capture**: live preview circle, "Hold still" while frames are taken, fallback to the file button when the stream is not allowed.

## Open points
- Vijay to confirm the reading of the "3 face decision" (above).
- Vijay to decide the G3b privacy rule (Fix 6).
- Vijay to approve or skip the CNN detector (Fix 7).
