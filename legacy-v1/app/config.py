"""Settings read from environment variables. See .env.example."""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def _load_dotenv() -> None:
    """Load KEY=VALUE lines from .env into os.environ, without overriding what is already set."""
    path = BASE_DIR / ".env"
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip()
        if value[:1] in ('"', "'") and value.count(value[0]) >= 2:
            quote = value[0]
            value = value[1:value.index(quote, 1)]
        else:
            value = value.split(" #", 1)[0].rstrip()  # drop a trailing "  # comment" like .env.example uses
        os.environ.setdefault(key, value)


_load_dotenv()


def _env(name: str, default: str) -> str:
    return os.environ.get(name, default)


class Settings:
    def __init__(self) -> None:
        self.data_dir = Path(_env("SNAP_DATA_DIR", str(BASE_DIR / "data")))
        self.models_dir = Path(_env("SNAP_MODELS_DIR", str(BASE_DIR / "models")))
        self.database_url = _env("SNAP_DATABASE_URL", f"sqlite:///{self.data_dir / 'snapmatch.db'}")
        self.secret_key = _env("SNAP_SECRET_KEY", "dev-only-change-me")
        self.base_url = _env("SNAP_BASE_URL", "http://localhost:8000").rstrip("/")
        self.allow_signup = _env("SNAP_ALLOW_SIGNUP", "1") == "1"
        # "path" (default): guest/gallery links are SNAP_BASE_URL/e/<code> and /g/<token>.
        # "redirect": links are SNAP_BASE_URL/?e=<code> and /?g=<token> instead, for deploy/laptop.md's
        # setup, where SNAP_BASE_URL is a fixed GitHub Pages address that forwards to the
        # real (changing) tunnel URL -- see deploy/laptop.md and deploy/gh-pages-redirect/index.html.
        self.link_style = _env("SNAP_LINK_STYLE", "path")
        # Face matching
        self.match_threshold = float(_env("SNAP_MATCH_THRESHOLD", "0.55"))
        self.max_detect_side = int(_env("SNAP_MAX_DETECT_SIDE", "2000"))
        self.detect_upsample = int(_env("SNAP_DETECT_UPSAMPLE", "1"))
        # Email: if SMTP host is empty, emails are written to data/outbox as .eml files
        self.smtp_host = _env("SNAP_SMTP_HOST", "")
        self.smtp_port = int(_env("SNAP_SMTP_PORT", "587"))
        self.smtp_user = _env("SNAP_SMTP_USER", "")
        self.smtp_password = _env("SNAP_SMTP_PASSWORD", "")
        self.mail_from = _env("SNAP_MAIL_FROM", "SnapMatch <photos@example.com>")
        self.mail_daily_cap = int(_env("SNAP_MAIL_DAILY_CAP", "400"))
        # Worker
        self.start_worker = _env("SNAP_START_WORKER", "1") == "1"
        self.worker_interval = float(_env("SNAP_WORKER_INTERVAL", "2"))
        self.notify_debounce_seconds = int(_env("SNAP_NOTIFY_DEBOUNCE", "600"))
        self.default_retention_days = int(_env("SNAP_RETENTION_DAYS", "30"))
        # Per-IP rate limit on guest selfie submissions. Many guests on the venue's shared
        # WiFi can share one public IP (NAT), so a low limit here blocks real guests, not
        # just abuse -- raise it (or widen the window) if the venue's WiFi is the expected
        # path, keep it low if guests are expected on their own mobile data.
        self.guest_rate_limit = int(_env("SNAP_GUEST_RATE_LIMIT", "40"))
        self.guest_rate_window_seconds = int(_env("SNAP_GUEST_RATE_WINDOW", "3600"))

    @property
    def photos_dir(self) -> Path:
        return self.data_dir / "photos"

    @property
    def outbox_dir(self) -> Path:
        return self.data_dir / "outbox"


settings = Settings()
