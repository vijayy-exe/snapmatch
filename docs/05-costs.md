# 5. Cost estimate

All prices are approximate AWS list prices for the Mumbai region as I know them, **[Verify]** on the AWS pricing pages before quoting anyone. ₹88 per USD **[Assumption]**.

## Example event
**[Assumption]** A big wedding: 3,000 photos at 6 MB each, 300 guests sign up, each guest matched in 40 photos, half the guests download their originals as a zip, retention 30 days.

| Item | Working | USD | INR |
|------|---------|-----|-----|
| S3 storage | 18 GB originals + 3 GB web and thumbs = 21 GB for one month at about $0.025/GB | 0.53 | 47 |
| Bandwidth to guests | Viewing: 300 × 40 × 0.8 MB = 9.6 GB. Zips: 150 × 40 × 6 MB = 36 GB. About 46 GB at about $0.11/GB via CloudFront | 5.00 | 440 |
| Face processing (dlib) | 3,000 × 0.5 s = 25 CPU minutes on Fargate | 0.05 | 4 |
| Email (SES) | about 900 emails at about $0.10 per 1,000 | 0.09 | 8 |
| **Total with dlib** | | **≈ 5.70** | **≈ 500** |
| Option: Rekognition instead of dlib | 3,300 images at about $0.001 each | +3.30 | +290 |
| Option: WhatsApp alerts | 600 utility messages; Meta price per message in India **[Verify]** | varies | varies |

**Bandwidth is the biggest cost.** Ways to cut it:
- Show web size (about 0.8 MB) in the gallery, originals only on tap.
- Zip downloads of web size by default, originals as an extra.
- Move originals to S3 Infrequent Access after a week.

## Fixed monthly costs (production, low traffic)
| Item | USD per month |
|------|---------------|
| API container (Fargate, 0.5 vCPU, always on) | about 15 to 20 |
| Postgres (RDS t4g.micro, 20 GB) | about 15 to 20 |
| Load balancer | about 18 |
| Domain, Sentry free tier, SES base | about 2 |
| **Total** | **about 50 to 60 (₹4,400 to ₹5,300)** |

Cheaper start: one Lightsail or EC2 t4g.small running the MVP as is with SQLite and local disk, about $12 to $15 per month, fine for a pilot of a few events per month.

## Pricing ideas (to test with photographers)
**[Assumption]** Not based on market research. Check what competitors charge (see [Competitors](08-competitors.md)).
| Plan | Price | Includes |
|------|-------|----------|
| Free trial | ₹0 | 1 event, 500 photos, 7 day retention |
| Per event | ₹1,499 to ₹2,999 | Up to 5,000 photos, 30 day retention, branding |
| Studio monthly | ₹2,999 to ₹5,999 | Unlimited events within a photo cap, 90 day retention |

At ₹500 cost per big wedding, a ₹1,999 price leaves about 75% gross margin before fixed costs and payment fees.
