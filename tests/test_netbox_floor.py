"""Admission checks for archived NetBox versions."""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest

from netbox_sdk.mock.app import create_mock_app
from netbox_sdk.schema import fetch_schema_for_client
from netbox_sdk.versioning import RetiredNetBoxVersionError, normalize_netbox_version


@pytest.mark.parametrize("line", ["3.9", "4.0", "4.5.10", "v4.6.99"])
def test_old_targets_are_refused(line: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NETBOX_MOCK_VERSION", line)
    with pytest.raises(RetiredNetBoxVersionError):
        normalize_netbox_version(line)
    with pytest.raises(RetiredNetBoxVersionError):
        create_mock_app()


@pytest.mark.asyncio
async def test_retired_server_cannot_fall_through_to_live_schema() -> None:
    client = AsyncMock()
    client.status.return_value = {"netbox-version": "4.6.6"}
    client.get_version.return_value = "4.6"
    with pytest.raises(RetiredNetBoxVersionError):
        await fetch_schema_for_client(client)
    client.openapi.assert_not_awaited()


@pytest.mark.asyncio
async def test_retired_server_cannot_use_lenient_default() -> None:
    from netbox_sdk.schema_resolution import resolve_index

    client = AsyncMock()
    client.status.return_value = {"netbox-version": "4.6.6"}
    with pytest.raises(RetiredNetBoxVersionError):
        await resolve_index(client, prefer_live=True, fall_back_on_error=True)
    client.openapi.assert_not_awaited()


@pytest.mark.asyncio
async def test_retired_server_cannot_enable_offset_fallback() -> None:
    from netbox_sdk import api

    client = AsyncMock()
    client.get_version.side_effect = RetiredNetBoxVersionError("4.6")
    facade = api("https://example.invalid", token="test", client=client)
    with pytest.raises(RetiredNetBoxVersionError):
        await facade._resolve_pagination_mode()
