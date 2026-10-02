"""Task-scoped cache selection preserves profile and cache security boundaries."""

import stat
from pathlib import Path

import pytest

from netbox_sdk import config
from netbox_sdk.client import ApiResponse, NetBoxApiClient
from netbox_sdk.http_cache import CachePolicy, HttpCacheStore, build_cache_key

pytestmark = pytest.mark.suite_sdk


def test_unset_cache_directory_preserves_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("NETBOX_SDK_HTTP_CACHE_DIR", raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert config.cache_dir() == tmp_path / "netbox-sdk" / "http-cache"


def test_override_does_not_access_profile_location(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    target = tmp_path / "task-cache with spaces"
    monkeypatch.setenv("NETBOX_SDK_HTTP_CACHE_DIR", str(target))

    def forbidden_profile_access() -> Path:
        raise AssertionError("Cache selection must not access the profile")

    monkeypatch.setattr(config, "config_path", forbidden_profile_access)
    assert config.cache_dir() == target
    assert not target.exists()


@pytest.mark.parametrize(
    "value",
    [
        "",
        " ",
        "relative/cache",
        "~/cache",
        "/",
        "/.",
        "/tmp/..",
        "/a/../..",
        "/tmp/../cache",
        "/tmp/\x00x",
        "/tmp/\nx",
        "/tmp/\rx",
        "/tmp/\tx",
        "/tmp/\x7fx",
    ],
)
def test_invalid_override_is_rejected_without_value_disclosure(
    value: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    environment = dict(config.os.environ)
    environment["NETBOX_SDK_HTTP_CACHE_DIR"] = value
    monkeypatch.setattr(config.os, "environ", environment)
    with pytest.raises(ValueError, match="NETBOX_SDK_HTTP_CACHE_DIR must be") as error:
        config.cache_dir()
    if value:
        assert repr(value) not in str(error.value)


def test_client_override_preserves_profile_and_private_cache(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    profile_root = tmp_path / "profile"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(profile_root))
    monkeypatch.delenv("NETBOX_SDK_HTTP_CACHE_DIR", raising=False)
    profile_path = config.config_path()
    profile_path.write_text('{"profiles":{}}', encoding="utf-8")
    original = profile_path.read_bytes()
    target = tmp_path / "task-cache"
    monkeypatch.setenv("NETBOX_SDK_HTTP_CACHE_DIR", str(target))
    client = NetBoxApiClient(
        config.Config(
            base_url="https://example.com", token_version="v1", token_secret="fixture-secret"
        )
    )
    assert client._cache.root == target  # noqa: SLF001
    key = build_cache_key(
        base_url="https://example.com",
        method="GET",
        path="/api/",
        query=None,
        authorization="Token fixture-secret",
    )
    store = HttpCacheStore(config.cache_dir())
    store.save(key, ApiResponse(status=200, text="{}", headers={}), CachePolicy())
    assert profile_path.read_bytes() == original
    assert not (profile_path.parent / "http-cache").exists()
    assert stat.S_IMODE(target.stat().st_mode) == 0o700
    assert stat.S_IMODE((target / f"{key}.json").stat().st_mode) == 0o600
    assert "fixture-secret" not in (target / f"{key}.json").read_text(encoding="utf-8")
