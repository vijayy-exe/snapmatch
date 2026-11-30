# 3. Tech stack

## MVP (this repo)
| Part | Choice | Why |
|------|--------|-----|
| Web + API | FastAPI with Jinja pages | One process, one language, fast to change. Vijay already knows FastAPI. |
| Database | SQLite, SQLAlchemy 2 | Zero setup. Same models run on Postgres by changing one env var. |
| Face model | dlib (HOG detector, 5 point landmarks, ResNet 128d) via `dlib-bin` wheel | Runs on CPU, installs without compiling, models usable commercially (see below). |
| Background jobs | Thread in the same process, database as queue | No Redis or broker needed to try it. |
| Email | SMTP, or `.eml` files in `data/outbox` when no SMTP is set | Works with SES, Resend, Brevo, Gmail SMTP. |
| QR | `qrcode` + Pillow | Simple, offline. |

## Production
| Part | Choice | Why |
|------|--------|-----|
| Frontend | Next.js (App Router) on Vercel or CloudFront | Vijay's main stack, good mobile performance |
| API | Keep FastAPI (face code is Python anyway), or NestJS for the dashboard API with a FastAPI face service | One language is simpler; split only if the team prefers TS |
| DB | Postgres 16 + pgvector on RDS ap-south-1 | Vectors and business data in one place |
| Storage | S3 ap-south-1 with SSE encryption, CloudFront signed URLs | Cheap, durable, private by default |
| Queue + workers | SQS + ECS Fargate (or Lambda with container image) | Scale to zero between events |
| Email | Amazon SES (Mumbai region) | Low cost per email **[Verify current price]** |
| WhatsApp | Meta WhatsApp Cloud API, utility template messages | Guests in India open WhatsApp faster than email |
| Auth | Email + password now, Google sign in later | Photographers already use Google |
| Monitoring | Sentry + CloudWatch | Errors and queue depth |

## Face recognition options
| Option | Accuracy | Cost | Licence for a paid product | Notes |
|--------|----------|------|----------------------------|-------|
| **dlib ResNet (MVP choice)** | 99.38% on LFW per dlib author **[Verify]** | Free, CPU | Model released for any use by dlib's author **[Verify licence text before launch]**. Do not use the 68 point landmark model, which is trained on data with a non commercial licence. | Weaker on small, side on or blurry faces. HOG detector misses faces under about 40px. |
| InsightFace (ArcFace, buffalo_l) | Higher, especially in crowds and varied lighting | Free, CPU or GPU | **Pretrained models are for non commercial research only.** Commercial use needs a licence from InsightFace. | Best accuracy, but licence blocks a paid launch unless bought. |
| AWS Rekognition | High | About $0.001 per image indexed or searched, plus small per face storage fee **[Verify]** | Commercial use allowed | No ML ops, Mumbai region available. Face data is stored by AWS; mention in privacy notice. |
| Self trained or other open model (for example a FaceNet variant with a permissive licence) | Varies | GPU time | Depends on training data licence | Only worth it later. |

**Recommendation**: launch the pilot on dlib (free, already working). Measure precision and recall on 2 or 3 real weddings. If misses are high in group shots, switch the engine to Rekognition (paid, but legally simple) or buy an InsightFace licence. The code has one `FaceEngine` class to swap.
