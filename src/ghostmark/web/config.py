"""Environment-driven configuration for the web app.

Every knob here has a safe default for running GhostMark locally
(``ghostmark ui``). The production deployment (docker-compose.prod.yml)
overrides a handful of these for public internet exposure -- a lower
upload limit, a shorter session TTL, rate limiting, and "hosted" mode
copy in the UI.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

_MAX_SESSION_TTL_MINUTES = 15
_DEFAULT_SESSION_TTL_MINUTES = 12


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _env_str(name: str, default: str) -> str:
    return os.environ.get(name, default).strip() or default


@dataclass(frozen=True)
class WebConfig:
    mode: str  # "local" | "hosted"
    base_path: str  # always starts and ends with "/", e.g. "/" or "/ghostmark/"
    public_url: str
    session_ttl_seconds: int
    rate_limit_per_minute: int
    max_concurrent_jobs: int
    processing_timeout_seconds: int
    max_upload_mb: int
    # Path to the durable, aggregate-only usage-stats SQLite DB. None ->
    # a default temp-dir file (fine for local/dev; ephemeral). Production
    # sets GHOSTMARK_STATS_DB to a file on a dedicated writable volume so
    # the counter survives restarts (see docker-compose.prod.yml).
    stats_db_path: str | None = None
    # --- Optional paid batch lot (see ghostmark.web.batch) -----------------
    # Disabled by default. When enabled, both Stripe values must be set or
    # the feature stays off (the free single-file tool is never affected
    # either way). The secret key is read from the environment only and is
    # never serialized by /api/config.
    batch_enabled: bool = False
    commerce_db_path: str | None = None
    # Mandatory "I accept the terms of sale" box on Stripe Checkout. Off by
    # default: Stripe rejects it until a terms URL is set in the account.
    stripe_terms_consent: bool = False
    stripe_secret_key: str = ""
    stripe_price_id: str = ""
    # The server re-checks every paid Checkout Session against this amount
    # (in EUR cents) before opening a lot -- the UI shows the same number.
    batch_price_cents: int = 199
    # One payment = this many cleanings (GHOSTMARK_BATCH_MAX_FILES, default 5).
    batch_max_files: int = 5
    # How many hours a paid lot stays usable, counted from the Stripe payment
    # (GHOSTMARK_LOT_HOURS, default 24, clamped to 1..72). The legacy
    # GHOSTMARK_LOT_DAYS is still honoured when LOT_HOURS is absent.
    lot_hours: int = 24
    # --- Optional daily limit on the free single-file download -------------
    # 0 (default) = unlimited, i.e. the historical behaviour. The limit is
    # enforced with HMAC-signed cookies (see ghostmark.web.quota) and only
    # when GHOSTMARK_QUOTA_SECRET is set AND the paid batch lot is available
    # to point visitors to. The secret is read from the environment only and
    # never serialized by /api/config.
    free_cleans_per_day: int = 0
    quota_secret: str = ""

    @property
    def is_hosted(self) -> bool:
        return self.mode == "hosted"


def _normalize_base_path(raw: str) -> str:
    if not raw or raw == "/":
        return "/"
    path = "/" + raw.strip("/") + "/"
    return path


_HOSTED_DEFAULT_RATE_LIMIT_PER_MINUTE = 20
# RateLimitMiddleware is always attached regardless of mode (see app.py),
# but per-IP request throttling exists to protect a PUBLIC deployment from
# abuse -- see SECURITY.md's threat model, which only lists rate limiting
# under "Hosted mode." A single local user (127.0.0.1-only, no adversarial
# exposure) legitimately doing routine batch work -- dragging in a folder
# of files through the web UI, or a script driving the API directly -- can
# easily exceed 20 requests/minute across inspect+clean+verify+download
# calls for even a handful of files. Local mode's default is high enough
# to be a non-factor for real usage while still bounding a runaway loop.
_LOCAL_DEFAULT_RATE_LIMIT_PER_MINUTE = 1000


def _lot_hours() -> int:
    """GHOSTMARK_LOT_HOURS (default 24, 1..72). Backward compatible: if only the
    old GHOSTMARK_LOT_DAYS is set, it is converted to hours (then clamped)."""

    if os.environ.get("GHOSTMARK_LOT_HOURS", "").strip():
        hours = _env_int("GHOSTMARK_LOT_HOURS", 24)
    elif os.environ.get("GHOSTMARK_LOT_DAYS", "").strip():
        hours = _env_int("GHOSTMARK_LOT_DAYS", 1) * 24
    else:
        hours = 24
    return max(1, min(hours, 72))


def load_config() -> WebConfig:
    mode = _env_str("GHOSTMARK_MODE", "local").lower()
    if mode not in ("local", "hosted"):
        mode = "local"

    ttl_minutes = _env_int("GHOSTMARK_SESSION_TTL_MINUTES", _DEFAULT_SESSION_TTL_MINUTES)
    ttl_minutes = max(1, min(ttl_minutes, _MAX_SESSION_TTL_MINUTES))

    default_rate_limit = (
        _HOSTED_DEFAULT_RATE_LIMIT_PER_MINUTE if mode == "hosted" else _LOCAL_DEFAULT_RATE_LIMIT_PER_MINUTE
    )

    return WebConfig(
        mode=mode,
        base_path=_normalize_base_path(_env_str("GHOSTMARK_BASE_PATH", "/")),
        public_url=_env_str("GHOSTMARK_PUBLIC_URL", "https://markmyass.com"),
        session_ttl_seconds=ttl_minutes * 60,
        rate_limit_per_minute=_env_int("GHOSTMARK_RATE_LIMIT_PER_MINUTE", default_rate_limit),
        max_concurrent_jobs=_env_int("GHOSTMARK_MAX_CONCURRENT", 4),
        processing_timeout_seconds=_env_int("GHOSTMARK_PROCESSING_TIMEOUT_SECONDS", 30),
        max_upload_mb=_env_int("GHOSTMARK_MAX_UPLOAD_MB", 50),
        stats_db_path=(os.environ.get("GHOSTMARK_STATS_DB", "").strip() or None),
        batch_enabled=_env_str("GHOSTMARK_BATCH_ENABLED", "false").lower() in ("1", "true", "yes"),
        stripe_terms_consent=_env_str("GHOSTMARK_STRIPE_TERMS_CONSENT", "false").lower() in ("1", "true", "yes"),
        commerce_db_path=(os.environ.get("GHOSTMARK_COMMERCE_DB", "").strip() or None),
        stripe_secret_key=_env_str("GHOSTMARK_STRIPE_SECRET_KEY", ""),
        stripe_price_id=_env_str("GHOSTMARK_STRIPE_PRICE_ID", ""),
        batch_price_cents=max(1, _env_int("GHOSTMARK_BATCH_PRICE_CENTS", 199)),
        batch_max_files=max(1, min(_env_int("GHOSTMARK_BATCH_MAX_FILES", 5), 50)),
        lot_hours=_lot_hours(),
        free_cleans_per_day=max(0, _env_int("GHOSTMARK_FREE_CLEANS_PER_DAY", 0)),
        quota_secret=_env_str("GHOSTMARK_QUOTA_SECRET", ""),
    )
