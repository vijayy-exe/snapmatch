# 1. Product requirements (PRD)

## Problem
At a wedding or event, a photographer takes 1,000 to 5,000 photos. Guests rarely see the ones they are in. Today the couple or host shares a Google Drive link with everything, and each guest scrolls through thousands of photos to find themselves, or never does.

## Idea
The photographer uploads photos to a dashboard. QR codes are placed around the hall. A guest scans, takes a selfie, enters an email, and gets a private link to every photo they appear in. Photos uploaded later reach them automatically.

## Users
| User | Wants | Pays? |
|------|-------|-------|
| Photographer or studio | Delight clients, look premium, get referrals, less "send me my photos" messages | Yes, per event or subscription **[Assumption]** |
| Host (couple, family, company) | Every guest gets their photos without effort | Sometimes, through the photographer |
| Guest | Their photos, fast, without installing an app | No |

## Core flows

**Photographer**
1. Signs up, creates an event (name, date).
2. Downloads the QR or a printable poster, places it at the venue.
3. Uploads photos in bulk, during or after the event. Sees progress (processed, faces found).
4. Sees how many guests joined and how many photos were matched.
5. Adjusts match strictness, closes requests, or deletes the event.

**Guest**
1. Scans QR, page opens in the phone browser (no app).
2. Reads a short consent notice, ticks consent and "I am 18 or older".
3. Takes a selfie, enters email, submits.
4. Gets an email with a private gallery link. Opening it also confirms the email.
5. Views, downloads one or all photos (zip), marks "not me", or deletes their data.
6. Gets a new email when later uploads contain them, at most once every 10 minutes.
7. Can add their own photos from the gallery page. Each one reaches everyone who appears in it.

## Requirements

**Must have (MVP)**
- Photographer accounts, events, bulk upload, QR and poster.
- Face detection and indexing for every uploaded photo, in the background.
- Guest selfie page that works on any phone browser.
- Matching both ways: new guest against old photos, new photos against old guests.
- Email with gallery link, not attachments (attachments fail above about 25 MB).
- Guest gallery with download and zip.
- Consent capture with version and time, "delete my data", automatic deletion after the retention period.
- Selfie image never stored, only the face vector.
- **Guest uploads**: confirmed guests upload their own photos, which are sorted by face and reshared to the people in them. See [Guest uploads](09-guest-uploads.md).

**Should have (pilot)**
- Upload from Lightroom or a watched folder, resumable uploads for big batches.
- Liveness check on the selfie, so someone cannot use another person's photo.
- WhatsApp delivery as an option to email.
- Photographer branding on guest pages and emails.
- Host view to approve or hide photos before guests see them.

**Could have**: see [Feature ideas](07-feature-ideas.md).

## Non functional
- Guest flow under 60 seconds from scan to "check your email".
- Photo indexed within 2 minutes of upload at normal load.
- Works on a 3G connection: selfie resized on the phone before upload **[Pilot]**.
- Matching precision target above 98% (wrong photos are worse than missed ones), recall above 90% for front facing photos **[Assumption, measure in pilot]**.
- Data stored in India (AWS Mumbai) **[Assumption, not legally required for most data under DPDP, but simpler to explain]**.

## Success metrics
- Guest join rate: guests who submit a selfie / estimated guest count. Target 30%+ **[Assumption]**.
- Email open rate on gallery links.
- Photos downloaded per guest.
- Photographer repeat use: second event within 60 days.
- "Not me" rate as a proxy for false matches. Target under 2%.

## Out of scope for MVP
Payments, mobile apps, video, printing, multiple photographers per event, languages other than English.

## Open questions for Vijay
1. Who is the first customer: photographers (B2B) or couples and hosts directly?
2. Email only, or WhatsApp too from day one? Most Indian guests respond faster on WhatsApp.
3. Should the host approve photos before guests see them (some families will want this)?
4. Retention default: 30 days after the event? Longer costs more and raises privacy risk.
5. Guest uploads: approval by default or not? See questions in [Guest uploads](09-guest-uploads.md).
