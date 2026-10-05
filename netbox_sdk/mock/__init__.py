"""netbox_sdk.mock — Schema-driven in-memory FastAPI mock for the NetBox REST API."""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Any

from netbox_sdk.mock.schema_helpers import RefResolver, schema_fingerprint
from netbox_sdk.mock.state import ThreadSafeMockStore, mock_store, reset_mock_state

if TYPE_CHECKING:
    from netbox_sdk.mock.app import create_mock_app
    from netbox_sdk.mock.routes import register_netbox_mock_routes

__all__ = [
    "create_mock_app",
    "register_netbox_mock_routes",
    "ThreadSafeMockStore",
    "mock_store",
    "reset_mock_state",
    "RefResolver",
    "schema_fingerprint",
]


_SERVER_EXPORTS = {
    "create_mock_app": "netbox_sdk.mock.app",
    "register_netbox_mock_routes": "netbox_sdk.mock.routes",
}


def __getattr__(name: str) -> Any:
    """Keep optional server imports outside standalone client/mock helpers."""
    module = _SERVER_EXPORTS.get(name)
    if module is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(import_module(module), name)
    globals()[name] = value
    return value
