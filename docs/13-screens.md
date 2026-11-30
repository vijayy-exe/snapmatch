# 13. Screens and states

Every screen below lists its states. "Copy" is the exact text to start from. Components come from doc 12.

## Guest flow (phone first, designed at 360 px)

### G1 Welcome `/e/<public_id>`
- Cover photo or accent band, event title (display font), subtitle, organiser logo small at top.
- Three short lines with icons: "Take a selfie", "We find you in the photos", "Your photos appear here, more as they arrive".
- Short privacy notice (4 lines, link to full notice), unticked checkbox "I agree", unticked checkbox "I am 18 or older".
- Language toggle (English, தமிழ்) top right.
- Primary button "Take a selfie" (disabled until both boxes ticked).
- **Returning guest**: if this phone already has a gallery for this event (cookie or localStorage), skip straight to G5 with a small "Not you? Start again" link.
- States: event closed ("This event is no longer taking new guests. If you already joined, open your saved link."), event not found, laptop offline (relay page, see doc 15).

### G2 Selfie
- Uses `<input type="file" accept="image/*" capture="user">`. This opens the front camera on Android and iPhone and works over plain HTTP in LAN mode. No live camera stream needed.
- Tips under the button: "Face the camera, good light, no sunglasses."
- After capture: preview, "Use this photo" and "Retake". Resize in the browser to 1280 px, JPEG 0.85, before sending.
- Errors (from the server check, shown on this screen, keep the preview):
  - No face: "We could not see a face. Try again in better light, facing the camera."
  - Several faces: "We found more than one face. Take a selfie with just you." (v2 rule: reject rather than guess the largest)
  - Face too small or blurry: "Move a little closer to the camera."
  - Network failed: "Could not send. Check your signal and try again." with retry, selfie kept in memory.
  - Too many tries: "Please wait a few minutes and try again."

### G3 Finding you
- Animated progress, copy "Looking through 1,240 photos". Usually 1 to 3 s.
- If it takes over 10 s: "Still looking. The host's laptop is busy adding new photos."

### G4 Save your link (bottom sheet, shown once after the first search)
- Title "Keep your gallery". Line: "This link is your key. Anyone with it can see your photos."
- Buttons: "Send to my WhatsApp" (opens `https://wa.me/?text=` with the link, guest picks their own chat), "Copy link", "Add to home screen" (shows OS specific steps), "Email me the link" (only if the organiser turned email on; field appears inline).
- "Done" closes it. A "Save link" button stays in the gallery header.

### G5 Gallery `/g#<token>` (token in the fragment, see doc 14)
- Header: event title, count "48 photos of you", Save link button, menu (Not me list, Settings, Help).
- Tabs: All, From the photographer, From guests (tabs hide when one source is empty).
- Grid, newest first. New photos since the last visit get a "New" badge.
- Live: a pill "3 new photos" slides in at the top when the poll finds more; tap to show them (no jump while scrolling).
- Bottom bar: "Download all" and (if guest uploads are on) "Add your photos".
- States:
  - Loading: skeleton grid.
  - **No matches yet**: "No photos of you yet. Photos are still being added. Keep this page or your saved link and check back. New photos appear here by themselves." Show "Last checked 10 seconds ago".
  - Processing backlog: banner "The photographer just added 600 photos. Yours will appear over the next few minutes."
  - Laptop offline (poll fails 3 times): banner "Can't reach the photo host right now. Your photos are safe. We'll keep trying." Grid stays from cache.
  - Link reset or deleted: "This link no longer works. Scan the event QR to start again."

### G6 Photo viewer
- Full screen, swipe, pinch zoom (native), counter "12 / 48".
- Actions: Download (web size), Download original (if allowed), Share (Web Share API with the file where supported), Not me.
- "Not me" asks once: "Hide this photo? It helps us improve your matches." Then removes it with an undo toast.

### G7 Download all
- Sheet showing "48 photos, about 22 MB". Options: "Phone size (recommended)" and, if the organiser allows, "Original quality, about 240 MB".
- Note for iPhone: "Saves to the Files app. To put photos in Photos, open each one and tap Save." Also offer "Save one by one" which opens the viewer in a save sequence.
- Progress while the zip streams; error with retry.

### G8 Settings and privacy
- Language, Not me list (restore), "Reset my link" (new token, old one stops), email opt in or out (if enabled), "Delete my data" (confirm sheet; if guest uploaded photos, checkbox "Also delete the photos I added", ticked).
- After delete: "Your data has been deleted." No way back.

### G9 Add your photos (if enabled, doc 09)
- Picker for many photos, rights checkbox, per file progress, summary "18 added, 2 skipped as duplicates". "My uploads" tab with delete.

### Relay pages (served by the Cloudflare Worker, doc 15)
- Checking: event title, spinner "Connecting to the photo host".
- Offline: "The photo host is offline right now. Your photos are safe. Try again in a little while." Retry button, auto retry every 30 s.

## Organiser flow (laptop first, 1280 px, must still work at 960 px)

### O1 First run
1. Welcome, what the app does in 3 lines.
2. Your name or studio name, optional logo and accent (studio defaults).
3. Optional dashboard password (recommended on shared laptops).
4. Connection check: starts the tunnel, shows "Guests can reach this laptop" or explains the problem.
5. "Create your first event".

### O2 Events home
- Cards per event: cover, title, date, status badge (Draft, Live, Closed, Archived), counts (photos, guests).
- Header: link health dot (Online, Starting, Offline, Local only), CPU and queue mini meter, update badge.
- Empty: "No events yet. Create one in a minute." Button.

### O3 Create or edit event (single page, sections)
Basics (title, subtitle, date), Look (accent, cover, logo, preview of the guest welcome screen live at the side), Guests (languages, guest uploads, approval, shared album, zip size allowed, email extras on or off), Privacy (retention days, how long guests can view, notice preview), Matching (strictness slider with labels "Fewer wrong photos" to "Fewer missed photos", hidden under Advanced).

### O4 Event dashboard
- Top: status, big QR card with link, "Preview as guest", "Print poster", "Copy WhatsApp message".
- Stats: photos added, processed, faces found, guests joined, guests with photos, photos delivered.
- Processing panel: progress bar, rate ("about 95 photos per minute"), ETA, failed count with "View".
- Activity feed: "Guest joined, 23 photos found", "Batch of 120 photos added". No emails or names shown.
- States: draft (checklist: add cover, print QR, test with your phone), live, closed, offline warning.

### O5 Photos
- Dropzone (files or a whole folder via `webkitdirectory`), "Import from folder" (server side path, faster for thousands), "Watch a folder" (auto import new files every 10 s, for card dumps or tethered shooting).
- Grid with filters: All, Processing, No faces, Failed, From guests, Hidden. Bulk select: hide, delete, retry.
- States: empty, uploading (per batch progress), disk almost full warning at 90%, failed files list with reasons.

### O6 Guests
- Table: joined time, photos matched, last seen, email given (yes or no, never the address in the list), actions (delete).
- Count of guests with zero matches, which is a signal to check photos or threshold.

### O7 Guest photos (if guest uploads on)
Approval queue, reported photos, block uploader. As in doc 09.

### O8 Share kit
A4 poster, A6 table cards (8 per A4 with cut marks), WhatsApp message text, invite line in English and Tamil. All preview and print through the browser.

### O9 Settings
Studio defaults, email (SMTP with a "Send test" button and Gmail help), network mode (Internet via relay, Local Wi-Fi only), storage location and usage, backups and export, updates, about and licences, delete all data.

### O10 System health
CPU, memory, disk, face pool workers, queue length, tunnel status and URL, relay status, last error. "Copy diagnostics" button that copies a redacted report (no tokens, no emails).

## Cross cutting states
| Situation | Guest sees | Organiser sees |
|-----------|-----------|----------------|
| Laptop asleep or off | Relay offline page | Nothing (app is off). On wake: "The app was asleep for 2 h. Guests could not connect." |
| Tunnel restarting | Relay checking page, then redirect | Status dot Starting, then Online |
| Queue very long | Backlog banner | ETA and a hint "Close other apps to go faster" |
| Disk full | Upload refused with friendly copy | Red banner, uploads paused, nothing corrupted |
| Rate limited | "Please wait a few minutes" | Count in health page |
