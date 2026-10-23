"""Synthetic profile, fixed transport, and response tests for the read-only module CLI."""

from __future__ import annotations

import hashlib
import json
import os
from types import SimpleNamespace

import pytest
from multidict import CIMultiDict

from netbox_sdk import client as client_module
from netbox_sdk import readonly_status as status_module
from netbox_sdk.client import ApiResponse, NetBoxApiClient, _scoped_headers
from netbox_sdk.config import Config
from netbox_sdk.exceptions import ResponseSizeLimitError
from netbox_sdk.readonly_profile import ReadOnlyProfileError, load_readonly_profile
from netbox_sdk.readonly_status import (
    ReadOnlyStatusError,
    _metadata,
    fetch_readonly_status,
    main,
)

pytestmark = pytest.mark.suite_sdk
CANARY = "synthetic-credential-must-not-be-returned"
ORIGIN = "https://netbox.example.test"
PROFILE = {"base_url": ORIGIN, "ssl_verify": True, "token_key": "example", "token_secret": CANARY}
STATUS = {
    "netbox-version": "4.7.0",
    "python-version": "3.13.0",
    "plugins": {"example_plugin": "1.2.3"},
}


@pytest.fixture
def profile_file(tmp_path, monkeypatch):
    root = tmp_path / "configuration"
    parent = root / "netbox-sdk"
    parent.mkdir(parents=True, mode=0o700)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(root))
    path = parent / "config.json"
    write_profile(path, PROFILE)
    return path


def write_profile(path, value):
    path.write_text(json.dumps(value))
    path.chmod(0o600)


def timestamps(path):
    value = path.stat()
    return value.st_mode, value.st_atime_ns, value.st_mtime_ns, value.st_ctime_ns


def test_existing_flat_and_nested_profiles_preserve_all_profile_metadata(profile_file):
    for value in (PROFILE, {"profiles": {"default": PROFILE}}, {"profiles": {"selected": PROFILE}}):
        write_profile(profile_file, value)
        os.utime(profile_file, ns=(1, 2))
        before = timestamps(profile_file)
        parent_before = timestamps(profile_file.parent)
        name = "selected" if "selected" in value.get("profiles", {}) else "default"
        selected = load_readonly_profile(name)
        assert timestamps(profile_file) == before
        assert timestamps(profile_file.parent) == parent_before
        assert selected.sha256 == hashlib.sha256(json.dumps(value).encode()).hexdigest()
        assert selected.config.base_url == ORIGIN
        assert CANARY not in repr(selected)
        assert list(profile_file.parent.iterdir()) == [profile_file]


def test_profile_and_cache_paths_are_not_created_for_missing_configuration(
    tmp_path, monkeypatch, capsys
):
    missing = tmp_path / "absent"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(missing))
    assert main([]) == 1
    assert json.loads(capsys.readouterr().out)["error"] == "profile_missing"
    assert not missing.exists()


@pytest.mark.parametrize("mode", [0o644, 0o666, 0o000])
def test_unsafe_file_modes_refuse_without_chmod(profile_file, mode):
    profile_file.chmod(mode)
    before = timestamps(profile_file)
    with pytest.raises(ReadOnlyProfileError, match="profile_unsafe"):
        load_readonly_profile()
    assert timestamps(profile_file) == before


def test_unsafe_directory_link_hardlink_and_fifo_refuse(profile_file):
    profile_file.parent.chmod(0o755)
    with pytest.raises(ReadOnlyProfileError, match="profile_unsafe"):
        load_readonly_profile()
    profile_file.parent.chmod(0o700)
    other = profile_file.with_name("other")
    os.link(profile_file, other)
    with pytest.raises(ReadOnlyProfileError, match="profile_unsafe"):
        load_readonly_profile()
    profile_file.unlink()
    profile_file.symlink_to(other)
    with pytest.raises(ReadOnlyProfileError, match="profile_unsafe"):
        load_readonly_profile()
    profile_file.unlink()
    os.mkfifo(profile_file, 0o600)
    with pytest.raises(ReadOnlyProfileError, match="profile_unsafe"):
        load_readonly_profile()


@pytest.mark.parametrize(
    "value",
    [
        None,
        [],
        True,
        {},
        {"profiles": []},
        {"profiles": None},
        {"profiles": {"default": []}},
        {"profiles": {"default": None}},
        {"base_url": ORIGIN, "profiles": {"default": PROFILE}},
        {"ssl_verify": False, "profiles": {"default": PROFILE}},
        {"token_key": CANARY, "profiles": {"default": PROFILE}},
        {"profiles": {"default": PROFILE, "other": "invalid"}},
        {**PROFILE, "base_url": [ORIGIN]},
        {**PROFILE, "base_url": ORIGIN + "/\n"},
        {**PROFILE, "token_version": "unknown"},
        {**PROFILE, "token_secret": "bad\nvalue"},
    ],
)
def test_malformed_and_ambiguous_profiles_refuse_without_secrets(profile_file, value, capsys):
    write_profile(profile_file, value)
    assert main([]) == 1
    result = capsys.readouterr()
    assert json.loads(result.out)["ok"] is False
    assert CANARY not in result.out + result.err
    assert ORIGIN not in result.out + result.err


def test_duplicate_and_nonfinite_profile_values_refuse(profile_file):
    for payload in ('{"base_url":"a","base_url":"b"}', '{"profiles":NaN}'):
        profile_file.write_text(payload)
        with pytest.raises(ReadOnlyProfileError, match="profile_invalid"):
            load_readonly_profile()


def test_credentials_do_not_fall_back_to_environment_or_another_profile(profile_file, monkeypatch):
    monkeypatch.setenv("NETBOX_TOKEN_KEY", "ambient")
    monkeypatch.setenv("NETBOX_TOKEN_SECRET", CANARY)
    monkeypatch.setenv("NETBOX_URL", ORIGIN)
    write_profile(
        profile_file,
        {"profiles": {"default": {"base_url": ORIGIN, "ssl_verify": True}, "other": PROFILE}},
    )
    with pytest.raises(ReadOnlyProfileError, match="profile_incomplete"):
        load_readonly_profile()
    with pytest.raises(ReadOnlyProfileError, match="profile_not_found"):
        load_readonly_profile("missing")


@pytest.mark.parametrize(
    "change",
    [
        {"ssl_verify": False},
        {"ssl_verify": None},
        {"ssl_verify": "true"},
        {"base_url": "http://netbox.example.test"},
    ],
)
def test_tls_cannot_be_disabled_by_profile_or_environment(profile_file, monkeypatch, change):
    monkeypatch.setenv("NETBOX_SSL_VERIFY", "1")
    write_profile(profile_file, {**PROFILE, **change})
    with pytest.raises(ReadOnlyProfileError, match="tls_required"):
        load_readonly_profile()


def test_disabled_cache_never_calls_path_or_store_factory(monkeypatch):
    def unexpected(*args, **kwargs):
        raise AssertionError("filesystem cache was initialized")

    monkeypatch.setattr(client_module, "cache_dir", unexpected)
    monkeypatch.setattr(client_module, "HttpCacheStore", unexpected)
    client = NetBoxApiClient(Config(base_url=ORIGIN), http_cache=False)
    assert (
        client._cache_policy(method="GET", path="/api/dcim/devices/", query=None, payload=None)
        is None
    )


async def test_fixed_request_uses_only_selected_auth_and_no_refresh(profile_file, monkeypatch):
    calls = []

    def forbid_refresh(*args, **kwargs):
        raise AssertionError("refresh factory was reached")

    async def request(client, method, path, **kwargs):
        calls.append((method, path, kwargs, client.config))
        assert client._cache_store is None
        assert client._on_token_refresh is not None
        return ApiResponse(
            status=200,
            text=json.dumps({**STATUS, "secret": CANARY}),
            headers={"Content-Type": "application/json"},
        )

    monkeypatch.setattr(NetBoxApiClient, "_default_token_refresh_callback", forbid_refresh)
    monkeypatch.setattr(NetBoxApiClient, "request_one_shot", request)
    monkeypatch.setenv("NETBOX_URL", "https://other.example.test")
    monkeypatch.setenv("NETBOX_TOKEN_SECRET", "ambient")
    token = _scoped_headers.set({"Authorization": "ambient"})
    try:
        result = await fetch_readonly_status()
    finally:
        _scoped_headers.reset(token)
    assert CANARY not in json.dumps(result)
    method, path, options, config = calls[0]
    assert len(calls) == 1
    assert (method, path) == ("GET", "/api/status/")
    assert options["max_response_bytes"] == 65536
    assert options["single_attempt"] is True and options["identity_encoding"] is True
    assert options["headers"] == {
        "Accept-Encoding": "identity",
        "Authorization": "Bearer nbt_example." + CANARY,
    }
    assert config.base_url == ORIGIN and config.ssl_verify is True and config.timeout == 10


@pytest.mark.parametrize(
    "status,code",
    [
        (301, "redirect_refused"),
        (307, "redirect_refused"),
        (401, "authentication_failed"),
        (403, "authentication_failed"),
        (500, "upstream_failed"),
    ],
)
def test_status_failures_never_reflect_body_or_location(status, code):
    response = ApiResponse(status=status, text=CANARY, headers={"Location": ORIGIN})
    with pytest.raises(ReadOnlyStatusError, match=code) as error:
        _metadata(response, "a" * 64)
    assert CANARY not in str(error.value)


@pytest.mark.parametrize(
    "headers,text",
    [
        ({}, json.dumps(STATUS)),
        ({"Content-Type": "text/html"}, CANARY),
        ({"Content-Type": "application/json", "Content-Encoding": "gzip"}, json.dumps(STATUS)),
        ({"Content-Type": "application/json", "Content-Length": "-1"}, json.dumps(STATUS)),
        (
            {"Content-Type": "application/json", "content-type": "application/json"},
            json.dumps(STATUS),
        ),
        ({"Content-Type": "application/json"}, "[]"),
        ({"Content-Type": "application/json"}, '{"netbox-version":"1","netbox-version":"2"}'),
        ({"Content-Type": "application/json"}, '{"netbox-version":NaN}'),
        (
            {"Content-Type": "application/json"},
            json.dumps({**STATUS, "plugins": {"unsafe-name": "1"}}),
        ),
        ({"Content-Type": "application/json"}, json.dumps({**STATUS, "python-version": CANARY})),
    ],
)
def test_unsupported_response_framing_and_metadata_are_closed(headers, text):
    with pytest.raises(ReadOnlyStatusError, match="response_invalid"):
        _metadata(ApiResponse(status=200, text=text, headers=headers), "a" * 64)


def test_metadata_only_returns_closed_status_fields():
    response = ApiResponse(
        status=200,
        text=json.dumps({**STATUS, "secret": CANARY}),
        headers={"Content-Type": "application/json; charset=utf-8", "Content-Encoding": "identity"},
    )
    assert _metadata(response, "a" * 64) == {
        "schema": 1,
        "ok": True,
        "http_status": 200,
        "tls_verified": True,
        "profile_sha256": "a" * 64,
        "netbox_version": "4.7.0",
        "python_version": "3.13.0",
        "plugins": {"example_plugin": "1.2.3"},
    }


def test_unknown_arguments_never_echo_caller_values(capsys):
    assert main(["--url", CANARY]) == 1
    result = capsys.readouterr()
    assert json.loads(result.out) == {"schema": 1, "ok": False, "error": "arguments_invalid"}
    assert CANARY not in result.out + result.err


def test_v1_private_readonly_profile_needs_no_v2_key(profile_file):
    write_profile(profile_file, {**PROFILE, "token_version": "v1", "token_key": None})
    profile_file.chmod(0o400)
    profile_file.parent.chmod(0o500)
    selected = load_readonly_profile()
    assert selected.config.token_version == "v1"
    assert selected.config.token_key is None
    assert selected.config.token_secret == CANARY
    assert profile_file.stat().st_mode & 0o777 == 0o400
    assert profile_file.parent.stat().st_mode & 0o777 == 0o500


@pytest.mark.parametrize("payload", [b"", b"x" * 65537])
def test_invalid_profile_size_is_refused_before_parsing(profile_file, payload):
    profile_file.write_bytes(payload)
    with pytest.raises(ReadOnlyProfileError, match="profile_invalid"):
        load_readonly_profile()


def test_profile_replacement_during_read_is_refused(profile_file, monkeypatch):
    original_read = os.read

    def replace_after_read(descriptor, maximum):
        payload = original_read(descriptor, maximum)
        replacement = profile_file.with_name("replacement")
        write_profile(replacement, PROFILE)
        replacement.replace(profile_file)
        return payload

    monkeypatch.setattr(os, "read", replace_after_read)
    with pytest.raises(ReadOnlyProfileError, match="profile_unsafe"):
        load_readonly_profile()


@pytest.mark.parametrize("root", ["relative", "/tmp/../configuration", "/tmp/bad\nroot"])
def test_unsafe_profile_root_is_not_repaired(monkeypatch, root):
    monkeypatch.setenv("XDG_CONFIG_HOME", root)
    with pytest.raises(ReadOnlyProfileError, match="profile_unsafe"):
        load_readonly_profile()


@pytest.mark.parametrize(
    "error,code",
    [
        (TimeoutError(), "timeout"),
        (RuntimeError(CANARY), "transport_failed"),
        (ResponseSizeLimitError(65536), "response_too_large"),
    ],
)
async def test_failed_transport_is_not_replayed_and_closes_errors(
    profile_file, monkeypatch, error, code
):
    attempts = []

    async def refuse(client, method, path, **kwargs):
        attempts.append((method, path))
        raise error

    monkeypatch.setattr(NetBoxApiClient, "request_one_shot", refuse)
    with pytest.raises(ReadOnlyStatusError, match=code) as result:
        await fetch_readonly_status()
    assert attempts == [("GET", "/api/status/")]
    assert CANARY not in str(result.value)


async def test_disabled_cache_write_never_initializes_or_invalidates_store(monkeypatch):
    def unexpected(*args, **kwargs):
        raise AssertionError("disabled filesystem cache was reached")

    async def response(client, session, **kwargs):
        return ApiResponse(status=204, text="", headers={})

    monkeypatch.setattr(client_module, "cache_dir", unexpected)
    monkeypatch.setattr(client_module, "HttpCacheStore", unexpected)
    monkeypatch.setattr(NetBoxApiClient, "_invalidate_related_cache", unexpected)
    monkeypatch.setattr(NetBoxApiClient, "_request_once", response)
    async with NetBoxApiClient(Config(base_url=ORIGIN), http_cache=False) as client:
        assert (await client.request_one_shot("POST", "/api/example/")).status == 204


@pytest.mark.parametrize(
    "method,length,maximum,expected",
    [
        ("GET", None, None, 65536),
        ("GET", "invalid", 100, 100),
        ("HEAD", "999999", 100, 100),
        ("GET", "99", 100, 100),
    ],
)
def test_existing_body_limit_semantics_preserve_head_and_invalid_length(
    method, length, maximum, expected
):
    response = ApiResponse(
        status=200, text="", headers={} if length is None else {"Content-Length": length}
    )
    client = NetBoxApiClient(Config(base_url=ORIGIN, max_response_bytes=65536), http_cache=False)
    assert client._response_limit(response, method, maximum, False) == expected


def test_identity_encoding_refuses_before_body_and_default_options_remain_unchanged():
    client = NetBoxApiClient(Config(base_url=ORIGIN), http_cache=False)
    response = ApiResponse(status=200, text="", headers={"Content-Encoding": "gzip"})
    assert client._request_options(True, False, False) == {}
    with pytest.raises(ValueError, match="identity"):
        client._response_limit(response, "GET", 65536, True)
    with pytest.raises(ValueError, match="positive"):
        client._response_limit(response, "GET", 0, False)
    with pytest.raises(ResponseSizeLimitError):
        client._response_limit(
            ApiResponse(status=200, text="", headers={"Content-Length": "101"}), "GET", 100, False
        )


@pytest.mark.parametrize("unsafe", ["writable", "symlink"])
def test_unsafe_ancestor_is_refused_without_repair(profile_file, unsafe):
    parent = profile_file.parent
    if unsafe == "writable":
        parent.parent.chmod(0o777)
    else:
        moved = parent.with_name("original")
        parent.rename(moved)
        parent.symlink_to(moved, target_is_directory=True)
    with pytest.raises(ReadOnlyProfileError, match="profile_unsafe"):
        load_readonly_profile()


def test_missing_noatime_primitive_is_explicitly_unsupported(profile_file, monkeypatch):
    monkeypatch.delattr(os, "O_NOATIME")
    with pytest.raises(ReadOnlyProfileError, match="platform_unsupported"):
        load_readonly_profile()


def test_profile_content_change_during_read_is_refused(profile_file, monkeypatch):
    original = os.read

    def alter_after_read(descriptor, maximum):
        payload = original(descriptor, maximum)
        with profile_file.open("ab") as changed:
            changed.write(b" ")
        return payload

    monkeypatch.setattr(os, "read", alter_after_read)
    with pytest.raises(ReadOnlyProfileError, match="profile_unsafe"):
        load_readonly_profile()


def test_invalid_profile_json_and_flat_named_selection_are_closed(profile_file):
    with pytest.raises(ReadOnlyProfileError, match="profile_not_found"):
        load_readonly_profile("another")
    with pytest.raises(ReadOnlyProfileError, match="profile_invalid"):
        load_readonly_profile("../invalid")
    profile_file.write_text("{")
    with pytest.raises(ReadOnlyProfileError, match="profile_invalid"):
        load_readonly_profile()


@pytest.mark.parametrize(
    "arguments,error",
    [(["--profile", "selected"], RuntimeError(CANARY)), ([], KeyboardInterrupt())],
)
def test_unexpected_cli_failure_and_interrupt_never_reflect_secrets(
    monkeypatch, capsys, arguments, error
):
    def fail(profile):
        raise error

    monkeypatch.setattr(status_module, "_run_status", fail)
    assert main(arguments) == 1
    result = capsys.readouterr()
    assert json.loads(result.out)["error"] in {"internal_error", "cancelled"}
    assert CANARY not in result.out + result.err


def test_help_is_local_and_refresh_callback_refuses(monkeypatch, capsys):
    def unexpected(*args):
        raise AssertionError("local help attempted profile/status access")

    monkeypatch.setattr(status_module, "_run_status", unexpected)
    assert main(["--help"]) == 0
    assert "Usage:" in capsys.readouterr().out
    with pytest.raises(ReadOnlyStatusError, match="authentication_failed"):
        status_module._no_refresh(Config())


@pytest.mark.parametrize("metadata", [{"netbox-version": "4.7.0"}, {**STATUS, "plugins": None}])
def test_missing_optional_metadata_remains_null(metadata):
    result = _metadata(
        ApiResponse(
            status=200, text=json.dumps(metadata), headers={"Content-Type": "application/json"}
        ),
        "a" * 64,
    )
    assert result["plugins"] is None
    if "python-version" not in metadata:
        assert result["python_version"] is None


@pytest.mark.parametrize(
    "change",
    [
        {"plugins": []},
        {"plugins": {str(index): "1" for index in range(65)}},
        {"netbox-version": CANARY},
    ],
)
def test_unbounded_or_invalid_metadata_refuses(change):
    with pytest.raises(ReadOnlyStatusError, match="response_invalid"):
        _metadata(
            ApiResponse(
                status=200,
                text=json.dumps({**STATUS, **change}),
                headers={"Content-Type": "application/json"},
            ),
            "a" * 64,
        )


@pytest.mark.parametrize("length,text", [("65537", "{}"), (None, " " * 65537)])
def test_declared_and_actual_status_limits_refuse(length, text):
    headers = {"Content-Type": "application/json"}
    if length is not None:
        headers["Content-Length"] = length
    with pytest.raises(ReadOnlyStatusError, match="response_too_large"):
        _metadata(ApiResponse(status=200, text=text, headers=headers), "a" * 64)


async def test_invalid_success_response_is_not_replayed(profile_file, monkeypatch):
    attempts = []

    async def invalid(client, method, path, **kwargs):
        attempts.append(path)
        return ApiResponse(status=200, text="[]", headers={"Content-Type": "application/json"})

    monkeypatch.setattr(NetBoxApiClient, "request_one_shot", invalid)
    with pytest.raises(ReadOnlyStatusError, match="response_invalid"):
        await fetch_readonly_status()
    assert attempts == ["/api/status/"]


@pytest.mark.parametrize(
    "name,first,second",
    [
        ("Content-Type", "application/json", "text/html"),
        ("Content-Encoding", "identity", "gzip"),
        ("Content-Length", "2", "3"),
    ],
)
def test_raw_exact_name_framing_duplicates_refuse_only_on_strict_path(name, first, second):
    response = SimpleNamespace(headers=CIMultiDict([(name, first), (name, second)]))
    client = NetBoxApiClient(Config(base_url=ORIGIN), http_cache=False)
    with pytest.raises(ValueError, match="Ambiguous response framing"):
        client._response_limit(response, "GET", 65536, True)
    assert client._response_limit(response, "GET", 65536, False) == 65536


def test_strict_headers_preserve_other_repeatable_fields():
    response = SimpleNamespace(
        headers=CIMultiDict([("Set-Cookie", "first=1"), ("Set-Cookie", "second=2")])
    )
    client = NetBoxApiClient(Config(base_url=ORIGIN), http_cache=False)
    assert client._response_limit(response, "GET", 65536, True) == 65536
