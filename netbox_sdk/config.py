"""Configuration loading, profile persistence, and private config file handling.

Security considerations:
- Token values have CR/LF/null bytes stripped to prevent HTTP header injection
- Config files are written with restrictive permissions (0o600)
- URLs are validated to reject non-HTTP schemes and embedded credentials
- Cache keys use SHA-256 fingerprints of tokens, never raw tokens
"""

from __future__ import annotations

import hmac
import json
import logging
import math
import os
import re
import stat
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from pydantic import BaseModel, ValidationInfo, field_validator

logger = logging.getLogger(__name__)

# Matches a URI scheme at the start of a string: one or more letters, digits,
# +, or - immediately followed by a colon.  Used to detect bare non-HTTP
# schemes (javascript:, data:, file:, …) before the auto-https prefix step.
# We only treat single-word tokens (no dots) as real URI schemes, because a
# string like "netbox.example.com:8080" should be auto-prefixed, not rejected.
_BARE_SCHEME_RE = re.compile(r"^([a-zA-Z][a-zA-Z0-9+\-]*):", re.ASCII)

DEFAULT_TIMEOUT = 30.0
# Every ordinary response body is read into memory; 64 MiB comfortably covers
# the largest NetBox list page (limit=1000 with nested objects) while refusing
# a body that would exhaust the caller.
DEFAULT_MAX_RESPONSE_BYTES = 64 * 1024 * 1024
# A single SSE block (one event) must fit in memory before it is parsed.
DEFAULT_MAX_SSE_BLOCK_BYTES = 1024 * 1024
DEFAULT_CONFIG_DIRNAME = "netbox-sdk"
LEGACY_CONFIG_DIRNAME = "netbox-cli"
DEFAULT_CONFIG_FILENAME = "config.json"
DEFAULT_HTTP_CACHE_DIRNAME = "http-cache"
HTTP_CACHE_DIR_ENV_VAR = "NETBOX_SDK_HTTP_CACHE_DIR"
TOKEN_KEY_ENV_VAR = "NETBOX_TOKEN_KEY"
TOKEN_SECRET_ENV_VAR = "NETBOX_TOKEN_SECRET"
BASE_URL_ENV_VAR = "NETBOX_URL"
DEMO_USERNAME_ENV_VAR = "DEMO_USERNAME"
DEMO_PASSWORD_ENV_VAR = "DEMO_PASSWORD"
SSL_VERIFY_ENV_VAR = "NETBOX_SSL_VERIFY"
MAX_RESPONSE_BYTES_ENV_VAR = "NETBOX_MAX_RESPONSE_BYTES"
OTEL_ENABLED_ENV_VAR = "NETBOX_OTEL_ENABLED"
DEFAULT_PROFILE = "default"
DEMO_PROFILE = "demo"
DEMO_BASE_URL = "https://demo.netbox.dev"


class Config(BaseModel):
    base_url: str | None = None
    token_version: str = "v2"
    token_key: str | None = None
    token_secret: str | None = None
    demo_username: str | None = None
    demo_password: str | None = None
    timeout: float = DEFAULT_TIMEOUT
    max_response_bytes: int = DEFAULT_MAX_RESPONSE_BYTES
    max_sse_block_bytes: int = DEFAULT_MAX_SSE_BLOCK_BYTES
    ssl_verify: bool | None = None
    otel_enabled: bool | None = None

    @field_validator("base_url", mode="before")
    @classmethod
    def _normalize_url(cls, v: object) -> str | None:
        if v is None:
            return None
        raw = str(v).strip()
        if not raw:
            return None
        return normalize_base_url(raw)

    @field_validator("token_version", mode="before")
    @classmethod
    def _normalize_token_version(cls, v: object) -> str:
        raw = str(v or "v2").strip().lower()
        return raw if raw in {"v1", "v2"} else "v2"

    @field_validator("token_key", "token_secret", mode="before")
    @classmethod
    def _coerce_optional_str(cls, v: object) -> str | None:
        if v is None:
            return None
        s = str(v).strip()
        # Strip CR, LF, and null bytes so token values cannot inject extra
        # lines into HTTP Authorization headers.
        s = s.translate(str.maketrans("", "", "\r\n\x00"))
        return s if s else None

    @field_validator("timeout", mode="before")
    @classmethod
    def _coerce_timeout(cls, v: object) -> float:
        """Coerce the request deadline, refusing values that would disable it.

        ``aiohttp`` treats ``0`` and ``None`` as "no deadline", so a zero,
        negative, or non-finite timeout is rejected the same way as unparseable
        input: the default applies and the rejection is logged.
        """
        try:
            if v is None or v == "":
                return DEFAULT_TIMEOUT
            value = float(v)
        except (TypeError, ValueError):
            return DEFAULT_TIMEOUT
        if not math.isfinite(value) or value <= 0:
            logger.warning(
                "ignoring invalid request timeout; using the default",
                extra={"nbx_event": "config_invalid_timeout", "rejected": repr(v)},
            )
            return DEFAULT_TIMEOUT
        return value

    @field_validator("max_response_bytes", "max_sse_block_bytes", mode="before")
    @classmethod
    def _coerce_positive_bytes(cls, v: object, info: ValidationInfo) -> int:
        """Coerce a byte bound, refusing anything that would unbound the read."""
        default = (
            DEFAULT_MAX_RESPONSE_BYTES
            if info.field_name == "max_response_bytes"
            else DEFAULT_MAX_SSE_BLOCK_BYTES
        )
        try:
            if v is None or v == "":
                return default
            value = int(v)
        except (TypeError, ValueError):
            return default
        if isinstance(v, bool) or value <= 0:
            logger.warning(
                "ignoring invalid byte bound; using the default",
                extra={
                    "nbx_event": "config_invalid_byte_bound",
                    "field": info.field_name,
                    "rejected": repr(v),
                },
            )
            return default
        return value

    @field_validator("ssl_verify", "otel_enabled", mode="before")
    @classmethod
    def _coerce_optional_bool(cls, v: object) -> bool | None:
        if v is None or v == "":
            return None
        if isinstance(v, bool):
            return v
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            if v == 1:
                return True
            if v == 0:
                return False
        s = str(v).strip().lower()
        if s in {"1", "true", "yes", "on"}:
            return True
        if s in {"0", "false", "no", "off"}:
            return False
        return None


def normalize_base_url(value: str) -> str:
    """Normalize user input into an ``http``/``https`` URL without credentials or query parts.

    Raises:
        ValueError: If the URL is empty, uses a disallowed scheme, embeds credentials, or
            contains control characters.
    """
    url = value.strip()
    if not url:
        raise ValueError("base_url cannot be empty")
    if any(c in url for c in ("\r", "\n", "\x00")):
        raise ValueError("base_url must not contain control characters")
    # Detect bare non-HTTP schemes (javascript:, data:, file:, etc.) before
    # the auto-https prefix step.  We only flag single-word scheme tokens
    # (no dots) so that bare hostnames like "netbox.example.com:8080" are
    # still auto-prefixed rather than rejected.
    if "://" not in url:
        m = _BARE_SCHEME_RE.match(url)
        if m and m.group(1).lower() not in {"http", "https"}:
            raise ValueError("base_url must use http or https")
        url = f"https://{url}"
    parsed = urlsplit(url)
    scheme = parsed.scheme.lower()
    if scheme not in {"http", "https"}:
        raise ValueError("base_url must use http or https")
    if not parsed.netloc:
        raise ValueError("base_url must include a host")
    if parsed.username or parsed.password:
        raise ValueError("base_url must not include embedded credentials")
    if parsed.query or parsed.fragment:
        raise ValueError("base_url must not include query parameters or fragments")
    normalized_path = parsed.path.rstrip("/")
    return urlunsplit((scheme, parsed.netloc, normalized_path, "", ""))


def _set_private_permissions(path: Path, mode: int) -> None:
    try:
        if os.name != "nt":
            path.chmod(mode)
    except OSError:
        return


def _write_private_json(path: Path, payload: dict[str, object]) -> None:
    serialized = json.dumps(payload, indent=2)
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
    fd = os.open(path, flags, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(serialized)
    finally:
        _set_private_permissions(path, stat.S_IRUSR | stat.S_IWUSR)


def config_dir() -> Path:
    """Return (and create) the XDG-style config directory for netbox-sdk."""
    root = os.environ.get("XDG_CONFIG_HOME")
    if root:
        cfg_dir = Path(root) / DEFAULT_CONFIG_DIRNAME
    else:
        cfg_dir = Path.home() / ".config" / DEFAULT_CONFIG_DIRNAME
    cfg_dir.mkdir(parents=True, exist_ok=True)
    _set_private_permissions(cfg_dir, stat.S_IRWXU)
    return cfg_dir


def config_path() -> Path:
    return config_dir() / DEFAULT_CONFIG_FILENAME


def legacy_config_path() -> Path:
    root = os.environ.get("XDG_CONFIG_HOME")
    if root:
        return Path(root) / LEGACY_CONFIG_DIRNAME / DEFAULT_CONFIG_FILENAME
    return Path.home() / ".config" / LEGACY_CONFIG_DIRNAME / DEFAULT_CONFIG_FILENAME


def cache_dir() -> Path:
    """Return the HTTP cache directory without changing connection profiles."""
    raw = os.environ.get(HTTP_CACHE_DIR_ENV_VAR)
    if raw is not None:
        if not raw or any(ord(character) < 32 or ord(character) == 127 for character in raw):
            raise ValueError("NETBOX_SDK_HTTP_CACHE_DIR must be a nonempty absolute directory path")
        path = Path(raw)
        if not path.is_absolute() or path == Path(path.anchor) or ".." in path.parts:
            raise ValueError(
                "NETBOX_SDK_HTTP_CACHE_DIR must be an absolute non-root directory path"
            )
        return path
    return config_path().parent / DEFAULT_HTTP_CACHE_DIRNAME


def _parse_ssl_verify_env() -> bool | None:
    raw = os.environ.get(SSL_VERIFY_ENV_VAR)
    if raw is None:
        return None
    s = str(raw).strip().lower()
    if s in ("1", "true", "yes", "on"):
        return True
    if s in ("0", "false", "no", "off"):
        return False
    return None


def _parse_otel_enabled_env() -> bool | None:
    raw = os.environ.get(OTEL_ENABLED_ENV_VAR)
    if raw is None:
        return None
    s = str(raw).strip().lower()
    if s in ("1", "true", "yes", "on"):
        return True
    if s in ("0", "false", "no", "off"):
        return False
    return None


def _load_raw_document() -> dict[str, object]:
    path = config_path()
    if not path.exists():
        legacy = legacy_config_path()
        if legacy.exists():
            path = legacy
            logger.debug(
                "using legacy config path",
                extra={"nbx_event": "config_legacy_path", "path": str(path)},
            )
        else:
            return {}
    try:
        raw_text = path.read_text(encoding="utf-8")
    except OSError as exc:
        logger.warning(
            "config file unreadable: %s",
            exc,
            extra={"nbx_event": "config_read_error", "path": str(path)},
        )
        return {}
    try:
        loaded = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        logger.warning(
            "config file is not valid JSON: %s",
            exc,
            extra={"nbx_event": "config_json_error", "path": str(path)},
        )
        return {}
    if not isinstance(loaded, dict):
        logger.warning(
            "config file root must be a JSON object",
            extra={"nbx_event": "config_shape_error", "path": str(path)},
        )
        return {}
    return loaded


def _coerce_config(payload: dict[str, object], *, apply_env: bool) -> Config:
    raw: dict[str, object] = dict(payload)
    if apply_env:
        raw["base_url"] = raw.get("base_url") or os.environ.get(BASE_URL_ENV_VAR)
        raw["token_key"] = raw.get("token_key") or os.environ.get(TOKEN_KEY_ENV_VAR)
        raw["token_secret"] = raw.get("token_secret") or os.environ.get(TOKEN_SECRET_ENV_VAR)
    if apply_env:
        raw["max_response_bytes"] = raw.get("max_response_bytes") or os.environ.get(
            MAX_RESPONSE_BYTES_ENV_VAR
        )
    raw["demo_username"] = raw.get("demo_username") or os.environ.get(DEMO_USERNAME_ENV_VAR)
    raw["demo_password"] = raw.get("demo_password") or os.environ.get(DEMO_PASSWORD_ENV_VAR)
    if apply_env:
        env_ssl = _parse_ssl_verify_env()
        if env_ssl is not None:
            raw["ssl_verify"] = env_ssl
        env_otel = _parse_otel_enabled_env()
        if env_otel is not None:
            raw["otel_enabled"] = env_otel
    return Config.model_validate(raw)


def load_profile_config(profile: str = DEFAULT_PROFILE) -> Config:
    """Load ``Config`` for a named profile, merging environment variables for the default profile."""
    stored = _load_raw_document()

    # Backward-compatible flat config: treat root fields as the default profile.
    if "base_url" in stored or "token_key" in stored or "token_secret" in stored:
        if profile == DEFAULT_PROFILE:
            return _coerce_config(stored, apply_env=True)
        if profile == DEMO_PROFILE:
            return Config(base_url=DEMO_BASE_URL)
        return Config()

    profiles_obj = stored.get("profiles")
    profiles: dict[str, object] = profiles_obj if isinstance(profiles_obj, dict) else {}
    selected_obj = profiles.get(profile)
    selected = selected_obj if isinstance(selected_obj, dict) else {}
    cfg = _coerce_config(selected, apply_env=profile == DEFAULT_PROFILE)
    if profile == DEMO_PROFILE:
        cfg.base_url = DEMO_BASE_URL
    return cfg


def load_config() -> Config:
    return load_profile_config(DEFAULT_PROFILE)


def save_profile_config(profile: str, cfg: Config) -> None:
    """Persist ``cfg`` under ``profile`` in the shared config document (private permissions)."""
    path = config_path()
    stored = _load_raw_document()
    profiles: dict[str, object]
    if "base_url" in stored or "token_key" in stored or "token_secret" in stored:
        profiles = {
            DEFAULT_PROFILE: {
                "base_url": stored.get("base_url"),
                "token_version": stored.get("token_version") or "v2",
                "token_key": stored.get("token_key"),
                "token_secret": stored.get("token_secret"),
                "timeout": stored.get("timeout") or DEFAULT_TIMEOUT,
                "ssl_verify": stored.get("ssl_verify"),
                "otel_enabled": stored.get("otel_enabled"),
            }
        }
    else:
        profiles_obj = stored.get("profiles")
        profiles = profiles_obj if isinstance(profiles_obj, dict) else {}
    # Never persist demo_password to disk — it is only needed within the
    # current process session for automatic token refresh.  Keeping a
    # plaintext credential on disk is unnecessary because a fresh token can
    # be obtained interactively the next time the demo profile is loaded.
    serialized = cfg.model_dump(exclude={"demo_password"})
    if profile == DEMO_PROFILE:
        serialized["base_url"] = DEMO_BASE_URL
    profiles[profile] = serialized
    _write_private_json(path, {"profiles": profiles})
    logger.info(
        "saved profile config",
        extra={"nbx_event": "config_save", "profile": profile, "path": str(path)},
    )


def save_config(cfg: Config) -> None:
    save_profile_config(DEFAULT_PROFILE, cfg)


def clear_profile_config(profile: str) -> None:
    path = config_path()
    stored = _load_raw_document()

    if "base_url" in stored or "token_key" in stored or "token_secret" in stored:
        if profile == DEFAULT_PROFILE:
            for candidate in (path, legacy_config_path()):
                if candidate.exists():
                    candidate.unlink()
        return

    profiles_obj = stored.get("profiles")
    profiles = profiles_obj if isinstance(profiles_obj, dict) else {}
    if profile in profiles:
        del profiles[profile]
    _write_private_json(path, {"profiles": profiles})


def resolved_token(cfg: Config) -> str | None:
    if cfg.token_version == "v1" and cfg.token_secret:
        return cfg.token_secret
    if cfg.token_key and cfg.token_secret:
        key = cfg.token_key
        if not key.startswith("nbt_"):
            key = f"nbt_{key}"
        return f"{key}.{cfg.token_secret}"
    return None


def authorization_header_value(cfg: Config) -> str | None:
    token = resolved_token(cfg)
    if not token:
        return None
    if cfg.token_version == "v1":
        return f"Token {token}"
    return f"Bearer {token}"


def is_runtime_config_complete(cfg: Config) -> bool:
    if not cfg.base_url or not cfg.token_secret:
        return False
    if cfg.token_version == "v1":
        return True
    return bool(cfg.token_key)


def timing_safe_token_compare(a: str | None, b: str | None) -> bool:
    """Compare two tokens in timing-safe manner to prevent timing attacks.

    Uses hmac.compare_digest() for constant-time comparison to avoid
    leaking information about token contents via timing side channels.

    Args:
        a: First token or None
        b: Second token or None

    Returns:
        True if both are None or tokens are equal, False otherwise
    """
    if a is None and b is None:
        return True
    if a is None or b is None:
        return False
    return hmac.compare_digest(a, b)
