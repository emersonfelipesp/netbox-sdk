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
    from netbox_sdk.typed_versions.v4_3 import TypedApiV4_3
    from netbox_sdk.typed_versions.v4_4 import TypedApiV4_4
    from netbox_sdk.typed_versions.v4_5 import TypedApiV4_5
    from netbox_sdk.typed_versions.v4_6 import TypedApiV4_6
    from netbox_sdk.typed_versions.v4_7 import TypedApiV4_7
    from netbox_sdk.typed_versions.v4_8 import TypedApiV4_8

    type TypedApiClient = (
        TypedApiV4_3 | TypedApiV4_4 | TypedApiV4_5 | TypedApiV4_6 | TypedApiV4_7 | TypedApiV4_8
    )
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


@overload
def typed_api(
    url: str, token: str | None = None, *, netbox_version: Literal["4.6"]
) -> TypedApiV4_6: ...


@overload
def typed_api(
    url: str, token: str | None = None, *, netbox_version: Literal["4.5"]
) -> TypedApiV4_5: ...


@overload
def typed_api(
    url: str, token: str | None = None, *, netbox_version: Literal["4.4"]
) -> TypedApiV4_4: ...


@overload
def typed_api(
    url: str, token: str | None = None, *, netbox_version: Literal["4.3"]
) -> TypedApiV4_3: ...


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
        netbox_version: Supported release line, e.g. ``"4.5"`` or ``"v4.4"``.

    Returns:
        Generated typed API for the requested NetBox line.

    Raises:
        UnsupportedNetBoxVersionError: If ``netbox_version`` is not a supported line.
    """
    version = normalize_netbox_version(netbox_version)
    module_name = release_line(version).typed_module
    module = import_module(module_name)
    return module.build_api(url, token)
