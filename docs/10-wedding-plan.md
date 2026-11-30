# 10. Sister's wedding plan (zero cost)

> **Updated 30 Nov 2026**: delivery is now in the web app, not by email (doc 14), and the wedding runs on Vijay's Mac with a Cloudflare tunnel and a free relay for a stable QR (doc 15). The timeline below is replaced by [doc 18](18-roadmap-v2.md). The people tasks, photographer handover, children, venue signal and accuracy sections still apply. The Oracle VM option stays only as a backup.

Goal: working at Vijay's sister's wedding on **27 January 2027**, costing **₹0**. One event only. Vijay builds it with Claude Code using [BUILD_PLAN.md](../BUILD_PLAN.md).

Everything in docs 01 to 09 still applies as the long term product. For the wedding, use the simpler setup below. The paid AWS parts in [Costs](05-costs.md) are **not** needed.

## What changes for the wedding
| Product plan | Wedding version |
|--------------|-----------------|
| Many photographers, signup | One account (Vijay). Signup turned off after the first account. |
| AWS S3, RDS, SQS, SES | Local disk, SQLite, worker thread, Gmail SMTP |
| Next.js frontend | The FastAPI + Jinja pages already drafted |
| Liveness check, payments, WhatsApp API, languages | Skipped |
| Retention 30 days | 60 days **[Assumption: family will want longer]** |
| Guest uploads | Included as stage 2, after the core works |

## Free tools
| Need | Free option | Notes |
|------|-------------|-------|
| Face matching | dlib (`dlib-bin` wheels exist for Windows, Mac and Linux ARM, checked 27 Nov 2026) | Runs on CPU. No GPU needed. |
| Server (choice A, recommended) | [Oracle Cloud Always Free](https://docs.oracle.com/iaas/Content/FreeTier/resourceref.htm) ARM VM | Runs 24/7, so guests can open links any time. Signup asks for a card for identity checks; Always Free resources are not billed **[Verify on Oracle's page before signing up]**. ARM capacity is sometimes unavailable in a region; retry or pick another. |
| Server (choice B, fallback) | Your laptop + Cloudflare quick tunnel (`cloudflared tunnel --url http://localhost:8000`, no account needed) | Laptop must stay on while guests view photos. The tunnel URL changes on every restart, so see "stable link" below. |
| Stable link for the QR | Choice A: free [DuckDNS](https://www.duckdns.org) subdomain + Caddy (free HTTPS from Let's Encrypt). Choice B: a GitHub Pages page that forwards to the current tunnel URL. | The QR is printed once, so its URL must never change. |
| Email | Gmail SMTP with an app password (needs 2 step verification on the Google account) | Free Gmail accounts have a daily sending cap, commonly quoted as about 500 per day **[Verify]**. 300 guests × 2 emails fits, spread over days. Use a new Gmail like `<sister>wedding.photos@gmail.com`. |
| Backups | Copy the `data/` folder to an external drive or Google Drive (15 GB free) | Originals also stay with the photographer. |

**Home internet note**: most Indian home connections are behind CGNAT, so port forwarding to a laptop usually fails. That is why choice B uses a tunnel instead.

### Choice B detail: stable link with GitHub Pages
1. Create a free GitHub Pages site, for example `https://<you>.github.io/w/`.
2. Its `index.html` has one line to edit: `const TARGET = "https://<random>.trycloudflare.com";` and forwards `/?e=<code>` and `/?g=<token>` to the same path on `TARGET`.
3. QR and emails always use the GitHub Pages address. After each laptop restart, update `TARGET` and push.
BUILD_PLAN task 8 has the prompt for Claude Code.

## Timeline (today is 27 Nov 2026; wedding on Wed 27 Jan 2027)
| By | Milestone |
|----|-----------|
| 6 Dec | Core app works on your laptop: upload, QR, selfie, match, email to outbox, gallery (task 1). |
| 13 Dec | Tests pass, folder import works (tasks 2 and 3). |
| 20 Dec | Gmail sending works, phone pages polished (tasks 4 and 5). |
| 3 Jan | Guest uploads (task 6). |
| 10 Jan | Deployed (task 8). **Family test**: 10 relatives sign up, you upload 200 old family photos, tune the threshold (task 7). |
| 15 Jan | Load test and backup (task 9). |
| 18 Jan | Posters, table cards and WhatsApp message ready (task 10). QR link added to the invite message. Photographer agreed on handover. |
| 20 Jan | **Code freeze.** Only bug fixes after this. |
| 24 Jan | Final run through on the real server from a phone on mobile data. Print everything. |
| 27 Jan | Wedding. Server up, worker running, backup drive ready, one cousin at a "photo help" table. |
| After | Import photographer photos as they arrive. Guests get emails automatically. Delete everything after 60 days (around 28 Mar 2027 if the event is created on the wedding day). |

About 8 weeks, with buffer. If you fall behind, drop task 6 (guest uploads) first.

## Things to sort out with people (not code)
1. **Photographer**: ask how and when they deliver. Many Indian wedding photographers deliver edited photos weeks later. Ask for unedited or quick edit JPEGs within a few days, or a first batch the same night. Get their OK to share through this app.
2. **Your sister and family**: they decide which photos go out. If any photos should stay private (getting ready, rituals), keep them out of the upload or use approval mode.
3. **Guests without email or smartphones** (elders): a cousin at the help table signs them up with a family member's email.
4. **Children**: the app is 18+. A parent can sign up the child using their own email if you allow it, but that bends the rule. Simplest: parents find kids in their own family photos.
5. **Venue signal**: check mobile data in the hall. If weak, put the QR near the entrance or dining area, or let guests sign up later from the WhatsApp link.

## Day of checklist
- [ ] Server reachable on mobile data (not just venue WiFi)
- [ ] Test signup with your own phone from the printed QR
- [ ] Gmail sent count checked, not near the daily cap
- [ ] QR posters at entrance, stage side, dining; table cards on each table
- [ ] Short line for the MC: "Scan the QR, take a selfie, get every photo you are in by email"
- [ ] Laptop charger and power bank (choice B)
- [ ] Backup drive

## Accuracy check before the wedding
Run the threshold script (BUILD_PLAN task 7) on old family photos. Things that can hurt matching: heavy bridal makeup, side angles, dim stage lighting, small faces in big group photos. Lower the threshold if strangers get photos; raise it if family members miss obvious ones. Precision matters more than recall: a wrong photo is worse than a missed one.
