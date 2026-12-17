"""Release-line registry for bundled NetBox OpenAPI and typed support."""

from __future__ import annotations

from pathlib import Path
from typing import Literal, cast

from pydantic import BaseModel, ConfigDict

SupportedNetBoxVersion = Literal["4.8", "4.7"]


class ReleaseLine(BaseModel):
    """Artifacts and lifecycle status owned by a supported NetBox release line."""

    model_config = ConfigDict(frozen=True)

    line: str
    status: Literal["stable", "preview"]
    openapi_asset: str
    models_module: str
    typed_module: str
    background_bulk_overlay: bool = False
    ga_response_shapes: bool = False

    @property
    def module_suffix(self) -> str:
        """Return the ``<major>_<minor>`` suffix shared by this line's modules."""
        return self.line.replace(".", "_")


_RELEASE_LINE_REGISTRY: dict[SupportedNetBoxVersion, ReleaseLine] = {
    "4.8": ReleaseLine(
        line="4.8",
        status="preview",
        openapi_asset="netbox-openapi-4.8.json",
        models_module="netbox_sdk.models.v4_8",
        typed_module="netbox_sdk.typed_versions.v4_8",
        background_bulk_overlay=True,
        ga_response_shapes=True,
    ),
    "4.7": ReleaseLine(
        line="4.7",
        status="stable",
        openapi_asset="netbox-openapi-4.7.json",
        models_module="netbox_sdk.models.v4_7",
        typed_module="netbox_sdk.typed_versions.v4_7",
        background_bulk_overlay=True,
        ga_response_shapes=True,
    ),
}

SUPPORTED_NETBOX_VERSIONS: tuple[SupportedNetBoxVersion, ...] = tuple(_RELEASE_LINE_REGISTRY)


class UnsupportedNetBoxVersionError(ValueError):
    """Raised when a requested NetBox version is outside the supported release lines."""


def release_lines() -> tuple[ReleaseLine, ...]:
    """Return supported release records in newest-to-oldest registry order."""
    return tuple(_RELEASE_LINE_REGISTRY.values())


def release_line(line: str) -> ReleaseLine:
    """Return the registry record for ``line`` after normalizing it."""
    normalized = normalize_netbox_version(line)
    return _RELEASE_LINE_REGISTRY[normalized]


def describe_supported_versions() -> str:
    """Return the canonical user-facing description of supported release lines.

    Lines are enumerated oldest-first and preview lines are labelled. A range
    summary ("4.3 through 4.7") would silently advertise a pre-release line as
    fully supported, and would also be wrong if the registry ever skipped a line.
    """
    return ", ".join(
        line if _RELEASE_LINE_REGISTRY[line].status == "stable" else f"{line} (preview)"
        for line in reversed(SUPPORTED_NETBOX_VERSIONS)
    )


def latest_stable_line() -> SupportedNetBoxVersion:
    """Return the newest release line marked stable in registry order."""
    for line, record in _RELEASE_LINE_REGISTRY.items():
        if record.status == "stable":
            return line
    raise RuntimeError("No stable NetBox release line is registered")


DEFAULT_NETBOX_VERSION: SupportedNetBoxVersion = latest_stable_line()


class RetiredNetBoxVersionError(UnsupportedNetBoxVersionError):
    """A retired server must never fall through to live or default schemas."""


def require_netbox_floor(version: str) -> str:
    """Reject retired release lines while allowing discovery of newer schemas."""
    parts = version.strip().removeprefix("v").split(".")
    if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit():
        if (int(parts[0]), int(parts[1])) < (4, 7):
            raise RetiredNetBoxVersionError(
                f"NetBox 4.7 or newer is required. Supported release lines: {', '.join(SUPPORTED_NETBOX_VERSIONS)}."
            )
    return version


def normalize_netbox_version(version: str | None) -> SupportedNetBoxVersion:
    if version is None:
        return DEFAULT_NETBOX_VERSION
    raw = require_netbox_floor(version).strip().removeprefix("v")
    parts = raw.split(".")
    if len(parts) < 2:
        raise UnsupportedNetBoxVersionError(
            f"Unsupported NetBox version '{version}'. Expected one of: {', '.join(SUPPORTED_NETBOX_VERSIONS)}."
        )
    release_line = f"{parts[0]}.{parts[1]}"
    if release_line not in SUPPORTED_NETBOX_VERSIONS:
        raise UnsupportedNetBoxVersionError(
            f"Unsupported NetBox version '{version}'. Supported release lines: {', '.join(SUPPORTED_NETBOX_VERSIONS)}."
        )
    return cast(SupportedNetBoxVersion, release_line)


def bundled_openapi_path(version: SupportedNetBoxVersion) -> Path:
    """Keep path discovery for future lines and refuse retired ones."""
    require_netbox_floor(version)
    record = _RELEASE_LINE_REGISTRY.get(version)
    asset = record.openapi_asset if record else f"netbox-openapi-{version}.json"
    return Path(__file__).resolve().parent / "reference" / "openapi" / asset


def version_module_suffix(version: SupportedNetBoxVersion) -> str:
    require_netbox_floor(version)
    record = _RELEASE_LINE_REGISTRY.get(version)
    return record.module_suffix if record else version.replace(".", "_")
