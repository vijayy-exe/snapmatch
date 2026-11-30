# 6. Roadmap

Dates assume Vijay working part time alongside final year **[Assumption]**.

## Phase 0: MVP (done in this repo)
- Photographer accounts, events, bulk upload, QR and printable poster
- Face indexing in background, two way matching
- Guest selfie page, email with private gallery, zip download, "not me", delete my data
- Retention purge, consent record
- Guest uploads: share own photos, sorted by face and reshared, with report and approval options
- Tests with sample faces

## Phase 1: Pilot ready (2 to 3 weeks)
- Deploy on one small server with HTTPS (EC2 or Lightsail, Mumbai)
- Real email via SES or Resend, domain with SPF, DKIM, DMARC
- Move photos to S3, signed URLs
- Resumable, parallel uploads from the browser; progress bar per batch
- Selfie resized on the phone before upload
- Privacy notice and terms page reviewed
- Admin page for support
- **Run 2 or 3 real events with photographer friends. Measure join rate, precision, recall, "not me" rate.**

## Phase 2: Launch (4 to 6 weeks after pilot)
- Next.js frontend with photographer branding
- Liveness check on selfie
- WhatsApp delivery
- Host approval mode
- Payments (Razorpay), plans and limits
- Tamil and Hindi notice and UI
- Postgres + pgvector, SQS workers on Fargate
- Decide face engine based on pilot data (dlib, Rekognition, or licensed InsightFace)

## Phase 3: Grow
- Lightroom plugin or desktop folder sync for live uploads during the event
- Live slideshow on the venue screen
- Find family: one selfie for a family, or "people who appear with me"
- Photographer analytics and print ordering
- Multi photographer events, team accounts
- Video highlights per guest

## Risks
| Risk | Effect | Mitigation |
|------|--------|-----------|
| Wrong person gets photos | Trust, privacy complaint | Strict threshold, "not me", liveness, host approval |
| Missed faces in group shots | Guests think it does not work | Better detector (CNN or RetinaFace), Rekognition |
| Low guest join rate | No value for photographer | Big QR posters, MC announcement, WhatsApp invite link from host |
| Face model licence | Legal block on paid launch | dlib now, buy licence or use Rekognition later |
| Crowded market | Hard to sell | Focus on one city and photographer niche, see competitors doc |
