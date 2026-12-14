"""Contract tests for the official plugin registry."""

from __future__ import annotations

import pytest

from netbox_sdk.plugins import official_plugin, official_plugins

pytestmark = pytest.mark.suite_sdk


def test_official_plugin_registry_is_explicit_and_resolvable() -> None:
    assert [plugin.package for plugin in official_plugins()] == [
        "netbox-openbao",
        "netbox-proxbox",
    ]
    assert official_plugin("proxbox") == official_plugin("netbox-proxbox")
    assert official_plugin("third-party") is None
