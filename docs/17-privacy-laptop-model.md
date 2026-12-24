# 17. Privacy and DPDP for the laptop model

> Not legal advice. Updates doc 04 for v2. Items marked **[Verify]** need checking against the DPDP Act 2023 and DPDP Rules 2025 text, ideally with a lawyer, before any paid launch.

## What changed and why it matters
| Change | Privacy effect |
|--------|---------------|
| Data lives on the organiser's laptop, not on a server Vijay runs | The organiser decides why and how guest data is used, so the **organiser is the Data Fiduciary**. Vijay is a software vendor and, if no personal data reaches him, not a Data Processor **[Verify]**. |
| No email needed | Less personal data collected (good). But the email check that tied a gallery to a real inbox is gone, so the gallery link is the only key. |
| Link is the key | Anyone with the link sees the photos. Guests must be told this plainly (G4). |
| Traffic passes through Cloudflare (tunnel and relay) | Cloudflare terminates HTTPS at its edge, so selfies and photos pass through Cloudflare in transit. Name Cloudflare in the notice as a service provider. |
| Relay run by Vijay | Sees event ids, guest IP addresses and the tunnel address. Never sees tokens (fragment design, doc 14). Turn Worker logs off. |
| Laptop can be lost or stolen | Theft of a laptop with an event on it is a personal data breach. |

## Roles
| Who | Role | Duty in practice |
|-----|------|------------------|
| Organiser (photographer, studio, family) | Data Fiduciary | Shows the notice (the app does it), keeps the laptop secure, honours deletion (the app does it), deletes after retention (the app does it), handles complaints |
| Guest | Data Principal | Consents, can delete any time |
| Vijay (software maker) | Vendor; runs the relay | Ship secure defaults, publish what the relay stores, respond if the relay is breached |
| Cloudflare | Service provider for transport | Named in the notice |

**Family weddings**: the DPDP Act does not apply to personal data processed by an individual for a personal or domestic purpose **[Verify section 3(c)(i) wording]**. A family member running it for a relative's wedding may fall under this. A photographer or planner running it as a paid service does not. Design for the stricter case either way.

## Guest notice (v2, short form on G1)
> To find your photos, we turn your selfie into a face pattern and compare it with this event's photos. The selfie itself is not saved. Your face pattern is kept on {organiser}'s computer until {date} or until you choose "Delete my data". Your gallery link works like a key: anyone with it can see your photos, so keep it private. Pages are delivered through Cloudflare. Questions or complaints: {organiser contact}. You can also complain to the Data Protection Board of India.

The app fills the braces from event settings and requires an organiser contact before an event can go Live. Store `consent_text_version` with each guest.

## Required product behaviour
1. Consent and 18+ checkboxes unticked, separate, required (unchanged).
2. Selfie processed in memory only; never written to disk, logs, crash reports or the temp folder (test B10).
3. "Delete my data" and "Reset my link" on G8, working without email.
4. Retention: event data deleted automatically after the retention date. Guest viewing can end earlier (`guest_view_until`).
5. Face vectors of people who never signed up (faces in photos) are deleted with the event; option to delete unmatched face vectors when the event closes **[Phase 2]**.
6. Guest uploads: GPS and EXIF stripped (doc 09).
7. Organiser dashboard never shows guest emails in lists, only "email given: yes".
8. Diagnostics export is redacted (no tokens, emails, vectors, photos).
9. Images served with `Referrer-Policy: no-referrer` and `Cache-Control: private`.

## Organiser checklist (shown in the app before going Live)
- [ ] Laptop has a login password and disk encryption on (FileVault on Mac, BitLocker or Device Encryption on Windows). The app checks where it can and warns.
- [ ] Organiser contact for privacy questions filled in.
- [ ] Photographer has agreed to share the photos through this app.
- [ ] Retention date set.
- [ ] Backups (if any) are kept on an encrypted drive and deleted with the event.

## Breach plan (organiser, with a template in the app)
Lost laptop or leaked data: inform affected guests and the Data Protection Board as the Rules require **[Verify timelines]**. Without guest emails, the organiser may only reach guests through the host's WhatsApp groups; the template covers this. "Reset all links" button invalidates every token for an event.

## Children
Unchanged from doc 04: 18+ only for selfies. Children may appear in photos; their faces are indexed but never shown to anyone they did not match.

## Open risk: someone uses another person's photo
Without email or liveness, a person with a good photo of someone else (for example from Instagram) can get that person's gallery. This was also possible in v1. Mitigations by phase:
- Wedding: acceptable for a family event; the organiser can turn on host approval for guest uploads and can delete a guest.
- Phase 2: simple liveness (short front camera video with a head turn, checked on the laptop) **[needs design and its own accuracy test]**.
- Phase 2: event PIN printed only on table cards, so only people at the venue can join.

## Tests
See doc 16, B10.

## The edge (consent version 2026-12-v3-edge, added 24 Dec 2026)
When guests join through the edge (docs/20-edge.md) two things are stored online with
Cloudflare, both approved by Vijay in the edge brief:
1. The selfie waits in private storage until the laptop confirms it has checked it, then it
   is deleted; a job that is never collected is deleted after 24 hours. On the laptop the
   selfie is still used in memory only.
2. The photos a guest matched are kept as thumb (400 px) and 1600 px copies, never the
   originals, until the event's photos are removed.
The edge stores only the SHA-256 of each guest token. Logs carry no tokens, selfies, face
data or emails. Cloudflare is a processor for the organiser. Guest notice text (en):
"We turn it into a face pattern and compare that with this event's photos. Your selfie waits
privately online until the organiser's laptop has checked it, then it is deleted, always
within 24 hours." The privacy page adds that matched photos are kept online as small and
phone-size copies, never the originals. Guests who joined on the edge are recorded with
consent_text_version 2026-12-v3-edge.
