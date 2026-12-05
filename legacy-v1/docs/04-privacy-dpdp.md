# 4. Privacy, consent and data retention

> Not legal advice. Have a lawyer review the notice and the roles below before a paid launch. Facts marked **[Verify]** should be checked against the Act and the DPDP Rules text.

## Why this matters
The product stores face vectors, which identify a person. In India this falls under the **Digital Personal Data Protection Act, 2023 (DPDP Act)**. The **DPDP Rules, 2025** were notified in November 2025 with a phased rollout over 18 months, so most duties apply fully by around May 2027 **[Verify exact dates]**. Building it right now is cheaper than retrofitting.

The DPDP Act has no separate "biometric" category, but face data is high risk and treated with extra care here. If guests are in the EU or UK (common at NRI weddings), GDPR treats face data used to identify people as special category data that needs explicit consent.

## Who is who
| Role under DPDP | Who | Responsibility |
|-----------------|-----|----------------|
| Data Principal | Guest (and anyone in the photos) | Has rights to info, correction, erasure, grievance |
| Data Fiduciary | **Option A**: the photographer or host decides to use face matching, we are their Data Processor. **Option B**: we are the Fiduciary for guest signups. | Notice, consent, security, breach reporting, erasure |
| Data Processor | SnapMatch under option A; AWS in both | Acts only on the Fiduciary's instructions under a contract |

**[Assumption]** Option B is simpler and more honest for the guest flow, because the guest gives the selfie to us directly. Photographer contract should still say they have the right to upload the event photos.

## What we collect and why
| Data | From | Purpose | Kept |
|------|------|---------|------|
| Selfie image | Guest | Make a face vector | **Never stored.** Processed in memory, then dropped. |
| Selfie face vector | Guest | Find the guest in photos | Until guest deletes, or event retention ends |
| Email | Guest | Send gallery link and new photo alerts | Same as above |
| Consent record (text version, time) | Guest | Prove consent | With the guest record; consider keeping a minimal log for one year **[Verify Rules on log retention]** |
| Event photos | Photographer | Delivery | Until event retention ends or photographer deletes |
| Face vectors from photos | Derived | Matching | Same as photos |

## Consent design (DPDP sections 5 and 6)
Consent must be free, specific, informed, unconditional and unambiguous, with a clear affirmative action, and limited to the data needed **[Verify wording]**. In the product:
- A short notice on the guest page **before** the selfie: what is collected, why, how long, how to delete, how to complain. Link to the full notice.
- An **unticked** checkbox for consent (no pre ticked boxes), separate from the age checkbox.
- The notice must be available in English or any language in the Eighth Schedule of the Constitution. Plan Tamil and Hindi first **[Assumption: target market South India]**.
- Store `consent_text_version` and `consented_at` per guest (built).
- **Withdrawal as easy as giving consent**: a "Delete my data" button on the gallery page, one click (built).

Sample notice (short form, on the guest page):
> We will use your selfie to create a face pattern and find you in photos from this event. We do not keep the selfie itself. Your face pattern and email are deleted when the event's photos are removed (after N days) or whenever you choose "Delete my data". Questions or complaints: privacy@yourdomain. You may also complain to the Data Protection Board of India.

## Guest uploaded photos
Guests who upload photos become a source of other people's data. Those photos follow the same retention and deletion rules, have GPS data stripped, are only sent to people who appear in them, and can be reported. Details in [Guest uploads](09-guest-uploads.md).

## Children
Under DPDP, anyone under 18 is a child, and processing their data needs verifiable consent from a parent **[Verify Rules on how to verify]**. Weddings have many children. MVP approach:
- Guest must confirm "I am 18 or older" (built).
- No child signups in MVP. **Pilot option**: a parent signs up and adds a child selfie under their own verified account.
- Children still appear in photographer photos. Those photos are the photographer's content; we only index faces to match adults who signed up. Consider not storing vectors of faces never matched once the event closes **[Feature idea: shrink stored vectors]**.

## Retention and deletion
- Default retention: 30 days after event creation, photographer can set 1 to 365 (built). Purge job deletes photos, face vectors, guests and matches (built, runs hourly).
- Guest "Delete my data" removes their vector, email and matches at once (built).
- Photographer "Delete event" removes everything for that event (built).
- Backups: keep at most 7 days so deleted data truly disappears within a week **[Production]**.
- Under DPDP, data must be erased once the purpose is served or consent is withdrawn, unless the law needs it kept.

## Security safeguards
DPDP requires reasonable security safeguards; failing to have them can draw a penalty up to ₹250 crore **[Verify]**. Plan:
- Encryption in transit (HTTPS) and at rest (S3 SSE, RDS encryption).
- Random event codes and gallery tokens, signed expiring photo URLs in production.
- Least privilege IAM, no face data in logs, access logs kept.
- Pen test before public launch.

## Breach plan
- Notify the Data Protection Board and **each affected guest** without delay, then a detailed report within 72 hours **[Verify timeline in Rules]**.
- Keep a contact email for every guest (already have it) and a template ready.
- Rotate tokens, invalidate all gallery links for the event.

## Grievance
- Publish a privacy contact. Respond to requests within the time the Rules set (90 days is the outer limit as far as known) **[Verify]**. Aim for 7 days.

## Checklist before launch
- [ ] Lawyer review of notice, terms, photographer contract (photographer confirms they may share photos)
- [ ] Notice in English, Tamil, Hindi
- [ ] Liveness check, so a person cannot use someone else's photo
- [ ] Parent flow for children, or keep 18+ only
- [ ] DPA with AWS / email provider reviewed
- [ ] Data map and a register of processing
- [ ] Breach response runbook tested
