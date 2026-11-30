# SnapMatch

An app an organiser runs on their laptop at an event. Guests scan a QR, take a selfie, and see every photo they are in, right in their phone browser, with new photos arriving live.

**Start here**
1. [docs/11-product-v2.md](docs/11-product-v2.md): what v2 is and how it works
2. [BUILD_PLAN.md](BUILD_PLAN.md): tasks T0 to T20 with ready to paste prompts for Claude Code
3. [CLAUDE.md](CLAUDE.md): rules and context Claude Code reads automatically
4. [docs/18-roadmap-v2.md](docs/18-roadmap-v2.md): phases, wedding milestones, open decisions
5. [docs/](docs/README.md): all docs

T0 (audit) and T1 (foundations: two listeners, organiser profile, data model, Alembic
migrations) are done -- see [docs/STATUS.md](docs/STATUS.md). `python -m app.run`
starts both apps; `pytest -q` passes.
