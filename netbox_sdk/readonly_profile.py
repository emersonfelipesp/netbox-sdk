"""Strict existing-profile reads without persistence, repair, or environment credentials."""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from pydantic import ValidationError

from netbox_sdk.config import DEFAULT_CONFIG_DIRNAME, DEFAULT_CONFIG_FILENAME, Config

PROFILE_LIMIT = 64 * 1024
STATUS_TIMEOUT = 10.0
STATUS_BODY_LIMIT = 64 * 1024
PROFILE_ERRORS = frozenset(
    {
        "profile_missing",
        "profile_not_found",
        "profile_unsafe",
        "profile_invalid",
        "profile_incomplete",
        "tls_required",
        "platform_unsupported",
    }
)


class ReadOnlyProfileError(RuntimeError):
    """A closed diagnostic code that never contains profile or filesystem data."""

    def __init__(self, code: str) -> None:
        self.code = code if code in PROFILE_ERRORS else "profile_invalid"
        super().__init__(self.code)


@dataclass(frozen=True)
class ReadOnlyProfile:
    config: Config = field(repr=False)
    sha256: str


def _profile_path() -> Path:
    root = os.environ.get("XDG_CONFIG_HOME")
    parent = Path(root) if root is not None else Path.home() / ".config"
    if not parent.is_absolute() or ".." in parent.parts:
        raise ReadOnlyProfileError("profile_unsafe")
    if re.search(r"[\x00-\x1f\x7f]", str(parent)):
        raise ReadOnlyProfileError("profile_unsafe")
    return parent / DEFAULT_CONFIG_DIRNAME / DEFAULT_CONFIG_FILENAME


def _safe_directory(path: Path, uid: int) -> None:
    metadata = path.lstat()
    if not stat.S_ISDIR(metadata.st_mode) or metadata.st_uid not in {0, uid}:
        raise ReadOnlyProfileError("profile_unsafe")
    root_sticky = metadata.st_uid == 0 and bool(metadata.st_mode & stat.S_ISVTX)
    if stat.S_IMODE(metadata.st_mode) & 0o022 and not root_sticky:
        raise ReadOnlyProfileError("profile_unsafe")


def _safe_ancestors(path: Path, uid: int) -> None:
    for directory in (path.parent, *path.parent.parents):
        _safe_directory(directory, uid)
    metadata = path.parent.lstat()
    mode = stat.S_IMODE(metadata.st_mode)
    if metadata.st_uid != uid or mode & 0o077 or mode & 0o500 != 0o500:
        raise ReadOnlyProfileError("profile_unsafe")


def _identity(value: os.stat_result) -> tuple[int, ...]:
    return (
        value.st_dev,
        value.st_ino,
        value.st_mode,
        value.st_uid,
        value.st_gid,
        value.st_nlink,
        value.st_size,
        value.st_mtime_ns,
        value.st_ctime_ns,
    )


def _validate_file(value: os.stat_result, uid: int) -> None:
    if not stat.S_ISREG(value.st_mode) or value.st_nlink != 1 or value.st_uid != uid:
        raise ReadOnlyProfileError("profile_unsafe")
    if stat.S_IMODE(value.st_mode) not in {0o400, 0o600}:
        raise ReadOnlyProfileError("profile_unsafe")
    if not 0 < value.st_size <= PROFILE_LIMIT:
        raise ReadOnlyProfileError("profile_invalid")


def _read_existing(path: Path) -> bytes:
    required = ("geteuid", "O_NOFOLLOW", "O_NONBLOCK", "O_CLOEXEC", "O_NOATIME")
    if any(not hasattr(os, name) for name in required):
        raise ReadOnlyProfileError("platform_unsupported")
    uid = os.geteuid()
    _safe_ancestors(path, uid)
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC | os.O_NOATIME
    descriptor = os.open(path, flags)
    try:
        before = os.fstat(descriptor)
        _validate_file(before, uid)
        payload = os.read(descriptor, PROFILE_LIMIT + 1)
        if len(payload) != before.st_size or _identity(before) != _identity(os.fstat(descriptor)):
            raise ReadOnlyProfileError("profile_unsafe")
        if _identity(before) != _identity(path.lstat()):
            raise ReadOnlyProfileError("profile_unsafe")
        _safe_ancestors(path, uid)
        return payload
    finally:
        os.close(descriptor)


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for name, value in pairs:
        if name in result:
            raise ReadOnlyProfileError("profile_invalid")
        result[name] = value
    return result


def _invalid_constant(_: str) -> None:
    raise ReadOnlyProfileError("profile_invalid")


def _nested_profile(value: dict[str, Any], profile: str) -> dict[str, Any]:
    if set(value) != {"profiles"}:
        raise ReadOnlyProfileError("profile_invalid")
    profiles = value["profiles"]
    if not isinstance(profiles, dict):
        raise ReadOnlyProfileError("profile_invalid")
    if any(not isinstance(item, dict) for item in profiles.values()):
        raise ReadOnlyProfileError("profile_invalid")
    if profile not in profiles:
        raise ReadOnlyProfileError("profile_not_found")
    return profiles[profile]


def _select_profile(value: Any, profile: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ReadOnlyProfileError("profile_invalid")
    if "profiles" in value:
        return _nested_profile(value, profile)
    if profile != "default":
        raise ReadOnlyProfileError("profile_not_found")
    if not {"base_url", "token_key", "token_secret"}.intersection(value):
        raise ReadOnlyProfileError("profile_invalid")
    return value


def _credential(value: Any) -> str:
    if value is None or value == "":
        raise ReadOnlyProfileError("profile_incomplete")
    if not isinstance(value, str) or re.fullmatch(r"[!-~]{1,4096}", value) is None:
        raise ReadOnlyProfileError("profile_invalid")
    return value


def _verified_origin(value: Any) -> str:
    if not isinstance(value, str) or re.search(r"[\x00-\x20\x7f]", value):
        raise ReadOnlyProfileError("profile_invalid")
    origin = urlsplit(value)
    if origin.scheme != "https" or not origin.hostname:
        raise ReadOnlyProfileError("tls_required")
    return value


def _validated_config(value: dict[str, Any]) -> Config:
    base_url = _verified_origin(value.get("base_url"))
    if value.get("ssl_verify") is not True:
        raise ReadOnlyProfileError("tls_required")
    version = value.get("token_version", "v2")
    if version not in {"v1", "v2"}:
        raise ReadOnlyProfileError("profile_invalid")
    secret = _credential(value.get("token_secret"))
    key = _credential(value.get("token_key")) if version == "v2" else None
    return Config(
        base_url=base_url,
        token_version=version,
        token_key=key,
        token_secret=secret,
        ssl_verify=True,
        timeout=STATUS_TIMEOUT,
        max_response_bytes=STATUS_BODY_LIMIT,
        otel_enabled=False,
    )


def load_readonly_profile(profile: str = "default") -> ReadOnlyProfile:
    """Read one existing safe profile without fallback, environment auth, or persistence."""
    if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", profile) is None:
        raise ReadOnlyProfileError("profile_invalid")
    try:
        payload = _read_existing(_profile_path())
        document = json.loads(
            payload, object_pairs_hook=_unique_object, parse_constant=_invalid_constant
        )
        config = _validated_config(_select_profile(document, profile))
        return ReadOnlyProfile(config, hashlib.sha256(payload).hexdigest())
    except FileNotFoundError:
        raise ReadOnlyProfileError("profile_missing") from None
    except OSError:
        raise ReadOnlyProfileError("profile_unsafe") from None
    except (ValueError, TypeError, RecursionError, ValidationError):
        raise ReadOnlyProfileError("profile_invalid") from None
