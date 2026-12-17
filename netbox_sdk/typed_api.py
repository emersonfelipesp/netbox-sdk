"""Public factory for versioned typed NetBox clients."""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Literal, overload

from netbox_sdk.versioning import (
    SupportedNetBoxVersion,
    normalize_netbox_version,
    release_line,
)

if TYPE_CHECKING:
    from netbox_sdk.typed_versions.v4_7 import TypedApiV4_7
    from netbox_sdk.typed_versions.v4_8 import TypedApiV4_8

    type TypedApiClient = TypedApiV4_7 | TypedApiV4_8
else:
    TypedApiClient = object


@overload
def typed_api(
    url: str, token: str | None = None, *, netbox_version: Literal["4.8"]
) -> TypedApiV4_8: ...


@overload
def typed_api(
    url: str, token: str | None = None, *, netbox_version: Literal["4.7"]
) -> TypedApiV4_7: ...


def typed_api(
    url: str,
    token: str | None = None,
    *,
    netbox_version: SupportedNetBoxVersion | str,
) -> TypedApiClient:
    """Return a version-specific typed NetBox client (Pydantic request/response models).

    Args:
        url: NetBox base URL.
        token: API token (same rules as :func:`netbox_sdk.facade.api`).
        netbox_version: Supported release line, e.g. ``"4.7"`` or ``"v4.7"``.

    Returns:
        Generated typed API for the requested NetBox line.

    Raises:
        UnsupportedNetBoxVersionError: If ``netbox_version`` is not a supported line.
    """
    version = normalize_netbox_version(netbox_version)
    module_name = release_line(version).typed_module
    module = import_module(module_name)
    return module.build_api(url, token)
