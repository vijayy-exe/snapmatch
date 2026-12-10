"""Settings read from environment variables. See .env.example."""
import os
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def _default_data_dir() -> Path:
    """Data folder per OS user (docs/11 architecture rule 7), so an installed app keeps
    its data outside the app bundle/repo. One subfolder per event lives under photos/."""
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "SnapMatch"
    if sys.platform.startswith("win"):
        appdata = os.environ.get("APPDATA", str(Path.home()))
        return Path(appdata) / "SnapMatch"
    return Path.home() / ".local" / "share" / "snapmatch"


def _env(name: str, default: str) -> str:
    return os.environ.get(name, default)


class Settings:
    def __init__(self) -> None:
        self.data_dir = Path(_env("SNAP_DATA_DIR", str(_default_data_dir())))
        self.models_dir = Path(_env("SNAP_MODELS_DIR", str(BASE_DIR / "models")))
        self.database_url = _env("SNAP_DATABASE_URL", f"sqlite:///{self.data_dir / 'snapmatch.db'}")
        self.secret_key = _env("SNAP_SECRET_KEY", "dev-only-change-me")
        self.base_url = _env("SNAP_BASE_URL", "http://localhost:8000").rstrip("/")
        # Two listeners in one process (docs/11 architecture rule 1). Admin always binds to
        # 127.0.0.1 -- not configurable -- since it must never be reachable through a tunnel.
        # The guest app binds to SNAP_GUEST_HOST, which LAN mode sets to 0.0.0.0.
        self.guest_host = _env("SNAP_GUEST_HOST", "127.0.0.1")
        self.guest_port = int(_env("SNAP_GUEST_PORT", "8000"))
        self.admin_port = int(_env("SNAP_ADMIN_PORT", "8001"))
        # Face matching
        self.match_threshold = float(_env("SNAP_MATCH_THRESHOLD", "0.55"))
        self.max_detect_side = int(_env("SNAP_MAX_DETECT_SIDE", "2000"))
        # Longest side of the stored "original" (0 = keep the full resolution).
        # Measured 5 Dec on real engagement photos: a full-res q95 copy is 7.6 MB,
        # the same photo capped at 2400px/q90 is 1.0 MB -- 4,000 photos is 32.5 GB
        # against 5.6 GB. The cap costs matching nothing (detection downsamples to
        # max_detect_side = 2000 anyway) and the photographer keeps the true
        # originals; this folder is a working copy, not the archive.
        self.original_max_side = int(_env("SNAP_ORIGINAL_MAX_SIDE", "2400"))
        self.original_quality = int(_env("SNAP_ORIGINAL_QUALITY", "90"))
        self.detect_upsample = int(_env("SNAP_DETECT_UPSAMPLE", "1"))
        # Phase 1 upgrade (CHANGES_PHASE1_UPGRADE.md part 1). Every value here is a
        # starting point only -- part 5's bench/accuracy_eval.py sweep sets the real
        # ones from measured precision/recall, and until that runs on real consented
        # photos these are explicitly unmeasured guesses, not facts.
        #
        # dlib only averages jittered descriptors when num_jitters > 1, so the selfie
        # (one shot, the vector everything else is compared against) was getting none.
        self.selfie_jitters = int(_env("SNAP_SELFIE_JITTERS", "10"))
        # Quality gates for faces found in event photos: a face smaller/blurrier/less
        # confidently detected than this is still stored, but never matched -- a 20px
        # blurry face in a crowd carries no reliable identity and only adds false
        # matches. Score and sharpness default to 0 (off) until part 5 measures them.
        # NOTE this is in the coordinate space of the *stored* original, so its
        # meaning moves with original_max_side above. Measured 5 Dec on one real
        # engagement photo: the same faces are 156-222px tall when the original is
        # kept at ~6000px, but only 62-155px once it is capped at 2400 -- so the
        # old default of 60 went from generous to sitting right on top of genuine
        # faces in group shots, which would silently cost guests photos. Lowered
        # to 40 (~1.7% of a 2400px long side) until part 5 measures it properly,
        # in whatever storage setting is actually in use.
        self.min_face_px = int(_env("SNAP_MIN_FACE_PX", "40"))
        self.min_det_score = float(_env("SNAP_MIN_DET_SCORE", "0"))
        self.min_face_sharpness = float(_env("SNAP_MIN_FACE_SHARPNESS", "0"))
        # How much nearer the best guest must be than the second best for a face to be
        # a *strong* match. This is what stops two siblings both claiming one face:
        # if they are near-equidistant, nobody gets it outright.
        self.match_margin = float(_env("SNAP_MATCH_MARGIN", "0.05"))
        # Faces past match_threshold but within this much of it become band="maybe":
        # not shown in the gallery, but offered to the guest as "Is this you?" (part 4).
        self.maybe_gap = float(_env("SNAP_MAYBE_GAP", "0.05"))
        # Selfie checks (docs/14 "Matching rules"); final values come from T10's family test.
        self.selfie_min_face_px = int(_env("SNAP_SELFIE_MIN_FACE", "120"))
        self.selfie_min_sharpness = float(_env("SNAP_SELFIE_MIN_SHARPNESS", "60"))
        # docs/14 API table default (6 per 10 min); docs/15 notes shared venue Wi-Fi
        # needs this much higher (60 per 10 min) since many guests share one IP there.
        self.selfie_rate_limit = int(_env("SNAP_SELFIE_RATE_LIMIT", "6"))
        # Face process pool (docs/11 architecture rule 2): total workers = max(1, cpu-1),
        # with one of them reserved for selfies so a big indexing backlog cannot delay a
        # guest's selfie. On a single-core machine this still runs 2 processes (1 each)
        # rather than starving one of them entirely -- see app/pool.py.
        self.face_pool_workers = int(_env("SNAP_FACE_POOL_WORKERS", "0")) or None  # None = auto
        # Email: if SMTP host is empty, emails are written to data/outbox as .eml files
        self.smtp_host = _env("SNAP_SMTP_HOST", "")
        self.smtp_port = int(_env("SNAP_SMTP_PORT", "587"))
        self.smtp_user = _env("SNAP_SMTP_USER", "")
        self.smtp_password = _env("SNAP_SMTP_PASSWORD", "")
        self.mail_from = _env("SNAP_MAIL_FROM", "SnapMatch <photos@example.com>")
        # Worker
        self.start_worker = _env("SNAP_START_WORKER", "1") == "1"
        self.worker_interval = float(_env("SNAP_WORKER_INTERVAL", "2"))
        self.notify_debounce_seconds = int(_env("SNAP_NOTIFY_DEBOUNCE", "600"))
        self.default_retention_days = int(_env("SNAP_RETENTION_DAYS", "30"))
        # Internet access (docs/15): a deployed relay Worker's URL, e.g.
        # https://snapmatch-relay.<account>.workers.dev. Empty = no relay -- the
        # tunnel's own (changing) trycloudflare.com address is used directly.
        self.relay_url = _env("SNAP_RELAY_URL", "").rstrip("/")
        self.start_tunnel = _env("SNAP_START_TUNNEL", "1") == "1"
        # app.launcher only (docs/15 step 7, "open the dashboard in the default
        # browser"). Found missing, not previously a setting at all, while
        # testing the launcher by hand with a real webbrowser.open() firing on
        # every single run -- added so a real end-to-end test doesn't have to
        # keep opening real browser tabs.
        self.open_browser = _env("SNAP_OPEN_BROWSER", "1") == "1"
        # cloudflared's own metrics/readiness server, pinned so the tunnel
        # manager can ask it (over localhost) whether the tunnel connection is
        # actually up -- see app/tunnel.py's _healthy().
        self.tunnel_metrics_port = int(_env("SNAP_TUNNEL_METRICS_PORT", "20241"))
        # Updates (docs/15 "Updates"): a small {version, url, notes,
        # min_supported} JSON feed on GitHub Releases or Pages. Empty by default
        # -- there is no public releases repo publishing this yet (T11's
        # v0.9-wedding tag hasn't happened), so by default app/updates.py checks
        # nothing and the dashboard shows nothing, keeping CLAUDE.md rule 1 (zero
        # cost, ask before adding an external service) satisfied until Vijay
        # points this at a real, deployed feed.
        self.update_feed_url = _env("SNAP_UPDATE_FEED_URL", "")
        self.start_update_check = _env("SNAP_START_UPDATE_CHECK", "1") == "1"

    @property
    def photos_dir(self) -> Path:
        return self.data_dir / "photos"

    @property
    def outbox_dir(self) -> Path:
        return self.data_dir / "outbox"


settings = Settings()
