# 18. Roadmap v2

Today: Mon 30 Nov 2026. Wedding: Wed 27 Jan 2027. Code freeze: Wed 20 Jan. The task prompts for Claude Code are in [BUILD_PLAN.md](../BUILD_PLAN.md); this doc gives the phases, milestones and acceptance checks.

## Phase 1: Wedding ready (30 Nov to 20 Jan)
Runs **from source on Vijay's Mac**. No installer, no Windows build, no licence. The goal is a polished, measured, reliable single event.

| Week ending | Milestone | Tasks | Acceptance |
|-------------|-----------|-------|------------|
| Sun 6 Dec | Foundations | T0, T1, T2 | `docs/STATUS.md` lists what exists. Two ports work; admin is unreachable on the guest port. Face pool uses all but one core. All existing tests pass after changes. |
| Sun 13 Dec | Design system and guest entry | T3, T4 | Styleguide page shows every component in light and dark at 360 and 1280 px. G1 to G4 work on a real phone over the LAN. |
| Sun 20 Dec | In app gallery | T5 | Selfie to photos on the same page. New photos appear within 60 s without reload. Zip works on Android and iPhone. Reset and delete work. |
| Sun 27 Dec | Organiser dashboard and first measurements | T6, T7 | Event home, photos, guests, share kit restyled. Watch folder imports. B1 to B5, B9, B10 run on R1 and the R1 column of the capacity table is filled. |
| Sun 3 Jan | Internet access | T8, T9 | QR works from a phone on mobile data via relay. Killing the tunnel recovers within 60 s with the same QR. Optional email sends from the wedding Gmail. |
| Sun 10 Jan | Family test | T10 | 15+ relatives, 200+ photos. Threshold chosen from B7 with precision at least 98% on the family set, or a written note of what falls short. |
| Sun 17 Jan | Rehearsal | T11 | B4 profile M through the tunnel passes on R1. B8 done on 3 phones at a hall like the venue. Posters and table cards printed. |
| Wed 20 Jan | **Code freeze** | | Only bug fixes after this. Tag `v0.9-wedding`. |
| Sun 24 Jan | Final run | | Full flow from the printed QR on mobile data. Backup drive ready. |
| Wed 27 Jan | **Wedding** | | Laptop plugged in, lid open, app running, one cousin at a help table. |

**Must have for the wedding**: T0 to T8, T10, T11.
**Nice to have**: T9 (email), Tamil text, guest uploads restyle.
**If behind, cut in this order**: guest uploads, email, Tamil, watch folder (use folder import instead), dark mode.

### After the wedding (28 Jan onward)
- Import photographer batches as they arrive; guests see them live.
- Keep the Mac on and plugged in at home for the viewing window (suggest 30 days), then let retention delete everything (keep your own copy of photos separately).
- Write down what went wrong; it feeds Phase 2.

## Phase 2: Product beta (Feb to Mar 2027)
| Milestone | Tasks | Acceptance |
|-----------|-------|------------|
| Installable on Mac and Windows | T12 | A non technical friend installs from the guide and runs an event without help |
| First run wizard, health page, backups, export | T13, T15, T16 | Every O1 and O10 state works; restore on another machine keeps tokens working |
| Updates | T14 | Older version sees the update banner; data survives the update |
| Capacity on R2 and R3 | T7 rerun | Capacity table complete; minimum spec published |
| Tamil, PIN or liveness | T17, T19 | Native speaker checked Tamil; impersonation risk reduced |
| Beta | | 3 to 5 organisers run real events. Measure join rate, Not me rate, crashes, support questions |

## Phase 3: Launch (Apr to Jun 2027)
- Licence files and tiers (T20), decide on code signing, landing page on GitHub Pages, install guides with screenshots, support email.
- Optional "keep galleries online when the laptop is off": publish web size photos to a free object store and serve through the relay **[needs its own design and a privacy review; check free tier limits]**.
- Engine decision based on beta accuracy (dlib stays, or a paid or licensed engine).
- DPDP review with a lawyer before charging money (doc 17).

## Open decisions (only Vijay can make these)
| # | Decision | Recommendation |
|---|----------|----------------|
| 1 | Run the free relay on your own Cloudflare account (needed for a QR that never changes) | **Decided 30 Nov 2026: yes.** Deploy in T8 |
| 2 | Email in v2 | Optional extra, off by default. For the wedding, turn it on only if T9 is done in time |
| 3 | Where the wedding runs | Your Mac with the tunnel (same as the product). The old Oracle VM plan stays as a backup only |
| 4 | Viewing window after the wedding | 30 days with your Mac on at home, then purge at 60 days |
| 5 | App licence: closed source, source available, or open source | Closed for now; decide before the beta |
| 6 | Product name | Keep "SnapMatch" as a working name; check trademarks before the beta |
| 7 | Accept the quick tunnel's "testing and development" status for real events | Yes for the wedding and beta; plan Mode C for paying users |
