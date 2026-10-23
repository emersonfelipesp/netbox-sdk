"""Official fixed status CLI: python -I -B -m netbox_sdk.readonly_status."""

from __future__ import annotations

import asyncio
import contextvars
import json
import re
import sys
from typing import Any

from netbox_sdk.client import ApiResponse, NetBoxApiClient
from netbox_sdk.config import Config, authorization_header_value
from netbox_sdk.exceptions import ResponseSizeLimitError
from netbox_sdk.readonly_profile import (
    PROFILE_ERRORS,
    STATUS_BODY_LIMIT,
    STATUS_TIMEOUT,
    ReadOnlyProfileError,
    load_readonly_profile,
)

STATUS_ERRORS = PROFILE_ERRORS | frozenset(
    {
        "arguments_invalid",
        "timeout",
        "transport_failed",
        "response_too_large",
        "redirect_refused",
        "authentication_failed",
        "upstream_failed",
        "response_invalid",
        "cancelled",
        "internal_error",
    }
)
HELP = (
    "Usage: python -I -B -m netbox_sdk.readonly_status [--profile NAME]\n"
    "Read one existing safe profile and GET only /api/status/ without persistence.\n"
)


class ReadOnlyStatusError(RuntimeError):
    """A closed status failure with no reflected request or response content."""

    def __init__(self, code: str) -> None:
        self.code = code if code in STATUS_ERRORS else "internal_error"
        super().__init__(self.code)


def _arguments(arguments: list[str]) -> str:
    if not arguments:
        return "default"
    if len(arguments) == 2 and arguments[0] == "--profile":
        if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", arguments[1]):
            return arguments[1]
    raise ReadOnlyStatusError("arguments_invalid")


def _header(response: ApiResponse, name: str) -> str | None:
    values = [value for key, value in response.headers.items() if key.lower() == name.lower()]
    if len(values) > 1:
        raise ReadOnlyStatusError("response_invalid")
    return values[0] if values else None


def _response_framing(response: ApiResponse) -> None:
    if 300 <= response.status < 400:
        raise ReadOnlyStatusError("redirect_refused")
    if response.status in {401, 403}:
        raise ReadOnlyStatusError("authentication_failed")
    if response.status != 200:
        raise ReadOnlyStatusError("upstream_failed")
    content_type = _header(response, "Content-Type") or ""
    parts = [part.strip().lower() for part in content_type.split(";")]
    if parts[0] != "application/json" or len(parts) > 2:
        raise ReadOnlyStatusError("response_invalid")
    if len(parts) == 2 and parts[1] not in {"charset=utf-8", 'charset="utf-8"'}:
        raise ReadOnlyStatusError("response_invalid")
    _identity_framing(response)


def _identity_framing(response: ApiResponse) -> None:
    encoding = _header(response, "Content-Encoding")
    if encoding is not None and encoding.strip().lower() != "identity":
        raise ReadOnlyStatusError("response_invalid")
    length = _header(response, "Content-Length")
    if length is not None and re.fullmatch(r"[0-9]{1,10}", length) is None:
        raise ReadOnlyStatusError("response_invalid")
    if length is not None and int(length) > STATUS_BODY_LIMIT:
        raise ReadOnlyStatusError("response_too_large")
    if len(response.text.encode("utf-8")) > STATUS_BODY_LIMIT:
        raise ReadOnlyStatusError("response_too_large")


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    value: dict[str, Any] = {}
    for name, item in pairs:
        if name in value:
            raise ReadOnlyStatusError("response_invalid")
        value[name] = item
    return value


def _invalid_constant(_: str) -> None:
    raise ReadOnlyStatusError("response_invalid")


def _version(value: Any) -> str:
    if not isinstance(value, str) or re.fullmatch(r"v?[0-9][A-Za-z0-9.+-]{0,63}", value) is None:
        raise ReadOnlyStatusError("response_invalid")
    return value


def _plugins(value: Any) -> dict[str, str] | None:
    if value is None:
        return None
    if not isinstance(value, dict) or len(value) > 64:
        raise ReadOnlyStatusError("response_invalid")
    result = {}
    for name, version in value.items():
        if re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,63}", name) is None:
            raise ReadOnlyStatusError("response_invalid")
        result[name] = _version(version)
    return result


def _metadata(response: ApiResponse, profile_sha256: str) -> dict[str, Any]:
    _response_framing(response)
    try:
        value = json.loads(
            response.text, object_pairs_hook=_unique_object, parse_constant=_invalid_constant
        )
    except (ValueError, RecursionError):
        raise ReadOnlyStatusError("response_invalid") from None
    if not isinstance(value, dict):
        raise ReadOnlyStatusError("response_invalid")
    python = value.get("python-version")
    return {
        "schema": 1,
        "ok": True,
        "http_status": 200,
        "tls_verified": True,
        "profile_sha256": profile_sha256,
        "netbox_version": _version(value.get("netbox-version")),
        "python_version": _version(python) if python is not None else None,
        "plugins": _plugins(value.get("plugins")),
    }


def _no_refresh(_: Config) -> None:
    raise ReadOnlyStatusError("authentication_failed")


async def fetch_readonly_status(profile: str = "default") -> dict[str, Any]:
    """Fetch one bounded status response using only the existing selected credential."""
    selected = load_readonly_profile(profile)
    client = NetBoxApiClient(
        selected.config,
        http_cache=False,
        on_token_refresh=_no_refresh,
    )
    try:
        async with asyncio.timeout(STATUS_TIMEOUT), client:
            response = await client.request_one_shot(
                "GET",
                "/api/status/",
                max_response_bytes=STATUS_BODY_LIMIT,
                single_attempt=True,
                identity_encoding=True,
                headers={
                    "Accept-Encoding": "identity",
                    "Authorization": authorization_header_value(selected.config) or "",
                },
            )
            return _metadata(response, selected.sha256)
    except TimeoutError:
        raise ReadOnlyStatusError("timeout") from None
    except ResponseSizeLimitError:
        raise ReadOnlyStatusError("response_too_large") from None
    except (ReadOnlyStatusError, ReadOnlyProfileError):
        raise
    except Exception:  # noqa: BLE001 -- The diagnostic boundary must not reflect transport secrets.
        raise ReadOnlyStatusError("transport_failed") from None


def _run_status(profile: str) -> dict[str, Any]:
    return asyncio.run(fetch_readonly_status(profile))


def main(arguments: list[str] | None = None) -> int:
    """Run the supported noninteractive module CLI without ordinary CLI initialization."""
    arguments = list(sys.argv[1:]) if arguments is None else arguments
    if arguments == ["--help"]:
        print(HELP, end="")
        return 0
    try:
        profile = _arguments(arguments)
        result = contextvars.Context().run(_run_status, profile)
    except (ReadOnlyProfileError, ReadOnlyStatusError) as error:
        result = {"schema": 1, "ok": False, "error": error.code}
    except KeyboardInterrupt:
        result = {"schema": 1, "ok": False, "error": "cancelled"}
    except Exception:  # noqa: BLE001 -- Emit only a closed code for unexpected diagnostic failures.
        result = {"schema": 1, "ok": False, "error": "internal_error"}
    print(json.dumps(result, sort_keys=True, separators=(",", ":"), allow_nan=False))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
