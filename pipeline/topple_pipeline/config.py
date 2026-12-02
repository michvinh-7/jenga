"""Settings read from the environment."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from contextvars import ContextVar
from functools import lru_cache


PARSE_MEMORY_MB_DEFAULT = "391"  # measured: idle worker ~90 MB virtual (Linux, PyMuPDF 2.2); 1.5x + 256 MB


def _origins() -> list[str]:
    raw = os.environ.get("ALLOWED_ORIGINS")
    if not raw:
        return ["http://localhost:3000"]
    return [o.strip() for o in raw.split(",") if o.strip()]


def _opt(name: str) -> str | None:
    return os.environ.get(name) or None


def _str(name: str, default: str) -> str:
    return os.environ.get(name) or default


@dataclass(frozen=True)
class Settings:
    database_url: str = field(default_factory=lambda: _str("DATABASE_URL", "sqlite:///./topple.db"), repr=False)
    anthropic_api_key: str | None = field(default_factory=lambda: _opt("ANTHROPIC_API_KEY"), repr=False)
    extract_model: str = field(default_factory=lambda: _str("EXTRACT_MODEL", "claude-sonnet-5-5"))
    grade_model_public: str = field(default_factory=lambda: _str("GRADE_MODEL_PUBLIC", "claude-sonnet-5-5"))
    grade_model_demo: str = field(default_factory=lambda: _str("GRADE_MODEL_DEMO", "claude-opus-5-5"))
    daily_spend_cap_usd: float = field(default_factory=lambda: float(_str("DAILY_SPEND_CAP_USD", "10.0")))
    allowed_origins: list[str] = field(default_factory=_origins)
    contact_email: str | None = field(default_factory=lambda: _opt("CONTACT_EMAIL"))
    # Owner-only: with this token (header X-Topple-Admin) the library also lists uploaded papers. Under 16 characters = off.
    admin_token: str | None = field(default_factory=lambda: _opt("ADMIN_TOKEN"), repr=False)
    openalex_api_key: str | None = field(default_factory=lambda: _opt("OPENALEX_API_KEY"), repr=False)
    upload_dir: str = field(default_factory=lambda: _str("UPLOAD_DIR", "./uploads"))
    retention_days: int = field(default_factory=lambda: int(_str("RETENTION_DAYS", "7")))
    trusted_proxy_hops: int = field(default_factory=lambda: int(_str("TRUSTED_PROXY_HOPS", "1")))
    # PDF parsing runs in a child process: its virtual-memory limit (Linux) and wall-clock timeout.
    parse_memory_mb: int = field(default_factory=lambda: int(_str("PARSE_MEMORY_MB", PARSE_MEMORY_MB_DEFAULT)))
    parse_timeout_s: float = field(default_factory=lambda: float(_str("PARSE_TIMEOUT_S", "60")))
    # Per-run cost bounds: Claude spend one run may use for grading, links graded, links kept.
    run_budget_usd: float = field(default_factory=lambda: float(_str("RUN_BUDGET_USD", "2.00")))
    max_graded_links: int = field(default_factory=lambda: int(_str("MAX_GRADED_LINKS", "200")))
    max_links: int = field(default_factory=lambda: int(_str("MAX_LINKS", "400")))


def load_env_file(path: str = ".env") -> int:
    """Read KEY=value lines from a .env file into the environment. Variables already set win, so a real
    environment (a deploy, an `export`) always overrides the file. Returns how many it set; a missing file is fine."""
    try:
        with open(path, encoding="utf-8") as f:
            lines = f.read().splitlines()
    except OSError:
        return 0
    n = 0
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip().removeprefix("export ").strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if key and key not in os.environ and value:
            os.environ[key] = value
            n += 1
    return n


@lru_cache
def get_settings() -> Settings:
    return Settings()


# A visitor's own contact email for the registries' polite pool, for the run it belongs to. A task copies the
# context it was created in, so setting it inside a run's task never leaks into another run.
_CONTACT_OVERRIDE: ContextVar[str | None] = ContextVar("topple_contact_override", default=None)


def set_contact_override(email: str | None) -> None:
    _CONTACT_OVERRIDE.set(email)


def contact_email() -> str | None:
    """The contact email to send to registries: this run's own, else the server's."""
    return _CONTACT_OVERRIDE.get() or get_settings().contact_email
