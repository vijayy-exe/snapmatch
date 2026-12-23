# Real-phone check (15 minutes)

Automatic tests drive the Safari, Chrome and Firefox engines on this Mac. They cannot hold a
real phone on mobile data. Do this once before the wedding, with two or three phones from
family: an iPhone, a cheap Android, and if you can, an old one (iPhone 7/8 or Android 8-9).

Before you start: on the laptop run `~/SnapMatchLive/current/scripts/live/status.sh`. It must
end with `READY TO SCAN`. Use the test event "Check (test only)" or a new practice event,
not the wedding event.

| # | Do this on the phone | It should | Tick |
|---|---|---|---|
| 1 | Turn Wi-Fi **off** (mobile data only). Scan the printed QR with the camera app. | Open the event page in under 5 s. | |
| 2 | Tick both boxes, press "Take a selfie", allow the camera. | Front camera opens inside the page. | |
| 3 | Take the selfie. | "Finding you" then your photos, or "no photos yet". | |
| 4 | Press the bookmark/Save button, then close the browser fully. Open the saved link. | Same gallery, no new selfie needed. | |
| 5 | Open one photo, swipe to the next, press Download. | Photo saves to the phone's photos. | |
| 6 | On the laptop, add a photo of yourself (organiser page, Photos). Wait on the gallery. | New photo appears by itself within a minute. | |
| 7 | In a new private tab, press "Don't allow" when the page asks for the camera, then tap the selfie frame. | The phone's own camera app (or photo picker) opens; the selfie taken there works. | |
| 8 | On an iPhone, choose a HEIC photo from the gallery in "Add photos". | It uploads; organiser sees it to approve. | |
| 9 | Switch the page to தமிழ். | Text is Tamil, nothing cut off or overlapping. | |
| 10 | Private / incognito tab: scan again. | Works. After the private tab is closed, only the saved link (row 4) brings the gallery back. | |
| 11 | Turn on Wi-Fi at home (or venue Wi-Fi if you can). Reload the gallery. | Still works. If not, note the Wi-Fi name: some venue Wi-Fi blocks tunnels, guests then use mobile data. | |
| 12 | On the laptop run `launchctl kickstart -k gui/$(id -u)/com.snapmatch.app` while the gallery is open. | Gallery shows "trying again" and comes back by itself within a minute. | |
| 13 | Old phone only: open the QR. | Works, or shows "This browser is too old" with what to do. Never a blank page. | |

Write down any row that failed, with the phone model and what it showed.
