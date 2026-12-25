<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="app/static/brand/logo-white.svg">
    <img src="app/static/brand/logo.svg" alt="SnapMatch" width="340">
  </picture>
</p>

Guests at an event scan a QR code, take a selfie, and see every photo they appear in, on their
own phone, in the browser. New photos of them arrive by themselves while the photographer shoots.

The organiser runs it on their own laptop. Guests install no app and make no account. Faces are
matched on the laptop.

<p align="center">
  <img src="docs/images/guest-welcome.png" alt="The guest welcome page for a made-up event" height="420">
  &nbsp;
  <img src="docs/images/organiser-setup.png" alt="The organiser's first screen" height="420">
</p>

## What it does

- **Guests** get their own gallery: save, share, download all, "Not me", and "Delete my data".
  They can add their own photos too. English and Tamil.
- **Organisers** get a dashboard: import a folder or watch one, see guests and matches live,
  approve guest photos, and print a poster and table cards with the event's QR.
- **Each event** has its own colour, cover photo or initials, and an optional PIN.

## Status

In active development and testing. Runs from source on macOS.

| | |
|---|---|
| Works today | Guest pages, live matching, organiser dashboard, printed QR through a stable relay link, verified backups every 6 hours, automatic restart after a crash |
| Built, not live | An always-on guest page on Cloudflare's free plan, so the page opens even when the laptop is off ([docs/20](docs/20-edge.md)). Runs on staging only |
| Not proven yet | 300 guests joining at once during a photo import; real phones on every Indian mobile network |
| Not done | Accuracy measured on a labelled photo set; a check that a selfie is a live person |

[docs/STATUS.md](docs/STATUS.md) has the dated detail.

## Running it

Needs Python 3.11 or newer.

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python scripts/fetch_models.py        # face models
python scripts/fetch_cloudflared.py   # the tunnel guests come in through
python -m app.run                     # starts both listeners and prints their addresses
pytest -q
```

For a real event, use the scripts in `scripts/live/` and the one-page
[runbook](docs/RUNBOOK.md): `start.sh`, `status.sh` (says `READY TO SCAN` or what to fix),
`stop.sh` and `backup.sh`.

Two listeners by design: the organiser console binds to `127.0.0.1` only, while the guest app
binds where the tunnel or LAN needs it. They are never the same port, and the admin side is
not reachable from the network ([docs/11](docs/11-product-v2.md)).

## How it handles people's faces

This matters more than the feature list, so it is here rather than buried in the docs:

- Matching happens on the organiser's laptop. In the way it runs today, photos and face data are
  stored only there; guests load their pictures from it through a Cloudflare tunnel.
- The optional always-on path keeps small copies of matched photos on Cloudflare, and a waiting
  selfie there until the laptop has it, for 24 hours at most. It has its own consent text.
- **The selfie image is never written to disk, logs or temp files on the laptop.** Only the face
  vector made from it is stored.
- Each event has a keep-until date. Nothing is deleted automatically: the organiser confirms it.
- Guests agree before a selfie is taken, confirm they are 18 or older, and can delete their data
  at any time.
- An event can require a PIN, printed only on the table cards and never on the poster, so someone
  who only saw the QR on social media cannot join.
- The organiser can remove a guest, and export or delete an event.

[docs/17](docs/17-privacy-laptop-model.md) sets out the privacy model and the open risks,
including the missing live-person check above.

## Documentation

| Start here | |
|---|---|
| [docs/11-product-v2.md](docs/11-product-v2.md) | What v2 is and how it works |
| [docs/INSTALL.md](docs/INSTALL.md) | Installing the packaged app |
| [docs/RUNBOOK.md](docs/RUNBOOK.md) | Running a real event, on one page |
| [docs/12-design-system.md](docs/12-design-system.md) | The logo, type, colour and components |
| [docs/STATUS.md](docs/STATUS.md) | What is built, dated, in detail |
| [docs/18-roadmap-v2.md](docs/18-roadmap-v2.md) | Phases, milestones, open decisions |
| [docs/](docs/README.md) | Everything else |

[BUILD_PLAN.md](BUILD_PLAN.md) and [CLAUDE.md](CLAUDE.md) are the development working files —
task breakdowns and the context Claude Code reads. They are kept in the repo because they are
the real record of how this was built, not because a reader needs them first.

`legacy-v1/` is SnapMatch v1, kept for reference after v2 became the root of this repository.

## Licence

**Not yet licensed.** No licence file means default copyright — all rights reserved — so this
code cannot currently be reused. If you want to use it, open an issue and ask.

Third-party components bundled in the packaged app are listed with their licences in
[THIRD_PARTY_NOTICES.txt](THIRD_PARTY_NOTICES.txt), regenerated by
`scripts/generate_third_party_notices.py`.
