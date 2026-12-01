"""Fixed transport oracles for the maintained netbox-openbao contract."""

from __future__ import annotations

import json
import stat
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from netbox_cli import openbao as openbao_cli
from netbox_sdk.client import ApiResponse, NetBoxApiClient
from netbox_sdk.config import Config
from netbox_sdk.exceptions import RequestError, ResponseSizeLimitError
from netbox_sdk.openbao import (
    OpenBaoCapabilityError,
    OpenBaoClient,
    build_openbao_schema_index,
    find_openbao_action,
    find_openbao_resource,
    openbao_actions,
    openbao_resources,
)
from netbox_sdk.openbao_paths import (
    is_openbao_material_response_path,
    is_openbao_secret_write_path,
    refuse_generic_openbao_material_path,
)
from netbox_sdk.plugins import official_plugin
from tests.conftest import strip_terminal_control

pytestmark = pytest.mark.suite_sdk

EXPECTED_COLLECTIONS = {
    "clusters",
    "engines",
    "policies",
    "credentials",
    "assignments",
    "type-schemas",
    "access-logs",
    "administration-logs",
    "procedure-runs",
    "settings",
    "auth-material",
    "ssh-public-keys",
}

# Independent route oracle transcribed from netbox-openbao develop 43a9a42.
EXPECTED_ACTION_PATHS = {
    "engine.health": "engines/{id}/health/",
    "engine.run-procedure": "engines/{id}/run-procedure/",
    "credential.resolve-automation": "credentials/resolve-automation/",
    "credential.reveal": "credentials/{id}/reveal/",
    "credential.rotate": "credentials/{id}/rotate/",
    "credential.stage": "credentials/{id}/stage/",
    "credential.promote": "credentials/{id}/promote/",
    "credential.discard": "credentials/{id}/discard/",
    "credential.versions": "credentials/{id}/versions/",
    "credential.quick-add-ssh": "credentials/quick-add-ssh/",
    "assignment.reveal-credential": "assignments/{id}/reveal-credential/",
    "settings.singleton": "settings/singleton/",
    "resolve": "resolve/",
    "assignable-object-types": "assignable-object-types/",
    "cluster.health": "clusters/{id}/health/",
    "cluster.capabilities": "clusters/{id}/capabilities/",
    "cluster.state": "clusters/{id}/state/",
    "cluster.initialize": "clusters/{id}/initialize/",
    "cluster.raft-join": "clusters/{id}/raft/join/",
    "cluster.unseal": "clusters/{id}/unseal/",
    "cluster.seal": "clusters/{id}/seal/",
    "cluster.raft-remove-peer": "clusters/{id}/raft/remove-peer/",
    "cluster.raft-snapshot-download": "clusters/{id}/raft/snapshot/",
    "cluster.raft-snapshot-restore": "clusters/{id}/raft/snapshot/restore/",
    "cluster.raft-snapshot-restore-force": "clusters/{id}/raft/snapshot/restore-force/",
    "cluster.access-resources": "clusters/{id}/access-resources/",
    "cluster.access-preview": "clusters/{id}/access-resources/preview/",
    "cluster.access-execute": "clusters/{id}/access-resources/execute/",
    "cluster.secret-engines": "clusters/{id}/secret-engines/",
    "cluster.secret-engine-configuration": "clusters/{id}/secret-engines/configuration/",
    "cluster.secret-engine-tuning": "clusters/{id}/secret-engines/tuning/",
    "cluster.secret-engine-enable": "clusters/{id}/secret-engines/enable/",
    "cluster.secret-engine-tune": "clusters/{id}/secret-engines/tune/",
    "cluster.secret-engine-remount": "clusters/{id}/secret-engines/remount/",
    "cluster.secret-engine-remount-status": "clusters/{id}/secret-engines/remount-status/",
    "cluster.secret-engine-disable": "clusters/{id}/secret-engines/disable/",
    "cluster.secret-operations": "clusters/{id}/secret-operations/",
    "cluster.secret-operation-execute": "clusters/{id}/secret-operations/execute/",
    "cluster.secret-engine-journeys": "clusters/{id}/secret-engine-journeys/",
    "cluster.secret-engine-journey-execute": "clusters/{id}/secret-engine-journeys/execute/",
    "cluster.final-resources": "clusters/{id}/final-resources/",
    "cluster.final-conformance": "clusters/{id}/final-conformance/",
    "cluster.final-resource-operate": "clusters/{id}/final-resources/operate/",
    "cluster.auth-methods": "clusters/{id}/auth-methods/",
    "cluster.auth-method": "clusters/{id}/auth-methods/{mount_path}/",
    "cluster.auth-remount": "clusters/{id}/auth-remount/",
    "cluster.auth-remount-status": "clusters/{id}/auth-remount/{migration_id}/",
    "cluster.auth-config": "clusters/{id}/auth-config/{mount_path}/",
    "cluster.auth-resource-list": "clusters/{id}/auth-resources/{mount_path}/{resource_key}/",
    "cluster.auth-resource": "clusters/{id}/auth-resources/{mount_path}/{resource_key}/{name}/",
    "cluster.approle-secret-id": "clusters/{id}/auth-approle/{mount_path}/{role_name}/secret-id/",
    "cluster.approle-role-id": "clusters/{id}/auth-approle/{mount_path}/{role_name}/role-id/",
    "cluster.approle-secret-id-accessor": "clusters/{id}/auth-approle/{mount_path}/{role_name}/secret-id-accessor/",
    "cluster.auth-login": "clusters/{id}/auth-login/{mount_path}/",
    "cluster.auth-oidc-start": "clusters/{id}/auth-oidc/{mount_path}/start/",
    "cluster.auth-oidc-poll": "clusters/{id}/auth-oidc/{mount_path}/poll/",
    "cluster.auth-mfa-validate": "clusters/{id}/auth-mfa/validate/",
    "cluster.auth-mfa-methods": "clusters/{id}/auth-mfa/methods/",
    "cluster.auth-mfa-method": "clusters/{id}/auth-mfa/methods/{method_type}/{method_id}/",
    "cluster.auth-mfa-method-create": "clusters/{id}/auth-mfa/methods/{method_type}/",
    "cluster.auth-mfa-totp-self": "clusters/{id}/auth-mfa/totp/{method_id}/self/",
    "cluster.auth-mfa-totp-self-reset": "clusters/{id}/auth-mfa/totp/{method_id}/self/reset/",
    "cluster.auth-mfa-totp-entity": "clusters/{id}/auth-mfa/totp/{method_id}/entities/{entity_id}/",
    "cluster.auth-mfa-enforcements": "clusters/{id}/auth-mfa/enforcements/",
    "cluster.auth-mfa-enforcement": "clusters/{id}/auth-mfa/enforcements/{name}/",
    "cluster.auth-token": "clusters/{id}/auth-tokens/{operation}/",
}

EXPECTED_GET_ONLY = {
    "engine.health",
    "credential.versions",
    "cluster.health",
    "cluster.capabilities",
    "cluster.state",
    "cluster.access-resources",
    "cluster.secret-engines",
    "cluster.secret-operations",
    "cluster.secret-engine-journeys",
    "cluster.final-resources",
    "cluster.final-conformance",
    "cluster.auth-remount-status",
    "cluster.auth-mfa-methods",
    "cluster.auth-mfa-enforcements",
    "resolve",
    "assignable-object-types",
}
EXPECTED_MULTI_METHODS = {
    "credential.reveal": ("GET", "POST"),
    "cluster.raft-snapshot-download": ("GET", "POST"),
    "cluster.auth-methods": ("GET", "POST"),
    "cluster.auth-method": ("GET", "POST", "DELETE"),
    "cluster.auth-config": ("GET", "POST"),
    "cluster.auth-resource-list": ("GET", "POST", "DELETE"),
    "cluster.auth-resource": ("GET", "POST", "DELETE"),
    "cluster.approle-role-id": ("GET", "POST"),
    "cluster.approle-secret-id-accessor": ("POST", "DELETE"),
    "cluster.auth-mfa-method": ("GET", "POST", "DELETE"),
    "cluster.auth-mfa-totp-entity": ("POST", "DELETE"),
    "cluster.auth-mfa-enforcement": ("GET", "POST", "DELETE"),
    "settings.singleton": ("GET", "PATCH"),
}
EXPECTED_MATERIAL = {
    "credential.resolve-automation",
    "credential.reveal",
    "credential.rotate",
    "credential.stage",
    "credential.promote",
    "credential.discard",
    "credential.quick-add-ssh",
    "cluster.initialize",
    "cluster.raft-join",
    "cluster.unseal",
    "cluster.access-execute",
    "cluster.secret-operation-execute",
    "cluster.secret-engine-journey-execute",
    "cluster.final-resource-operate",
    "cluster.approle-secret-id",
    "cluster.approle-role-id",
    "cluster.approle-secret-id-accessor",
    "cluster.auth-login",
    "cluster.auth-oidc-start",
    "cluster.auth-oidc-poll",
    "cluster.auth-mfa-validate",
    "cluster.auth-mfa-totp-self",
    "cluster.auth-mfa-totp-self-reset",
    "cluster.auth-token",
    "assignment.reveal-credential",
}
EXPECTED_BINARY = {
    "cluster.raft-snapshot-download": "download",
    "cluster.raft-snapshot-restore": "upload",
    "cluster.raft-snapshot-restore-force": "upload",
}


class FakeClient:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def request(self, method: str, path: str, **kwargs: Any) -> ApiResponse:
        self.calls.append({"kind": "json", "method": method, "path": path, **kwargs})
        return ApiResponse(status=200, text=json.dumps({"ok": True}), headers={})

    async def request_one_shot(self, method: str, path: str, **kwargs: Any) -> ApiResponse:
        self.calls.append({"kind": "json", "method": method, "path": path, **kwargs})
        return ApiResponse(status=200, text=json.dumps({"ok": True}), headers={})

    async def request_binary(self, method: str, path: str, **kwargs: Any) -> bytes:
        self.calls.append({"kind": "download", "method": method, "path": path, **kwargs})
        return b"snapshot"

    async def request_binary_upload(self, method: str, path: str, **kwargs: Any) -> ApiResponse:
        self.calls.append({"kind": "upload", "method": method, "path": path, **kwargs})
        return ApiResponse(status=202, text="{}", headers={})

    async def close(self) -> None:
        return None


class _ChunkedContent:
    def __init__(self, chunks: list[bytes]) -> None:
        self.chunks = chunks

    async def iter_chunked(self, size: int):
        del size
        for chunk in self.chunks:
            yield chunk


class _TransportResponse:
    def __init__(self, *, status: int = 200, chunks: list[bytes] | None = None) -> None:
        self.status = status
        self.headers: dict[str, str] = {}
        self.charset = "utf-8"
        self.content = _ChunkedContent(chunks or [b"{}"])

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args: object) -> None:
        return None


class _TransportSession:
    def __init__(self, response: _TransportResponse) -> None:
        self.response = response
        self.calls: list[dict[str, Any]] = []

    def request(self, **kwargs: Any) -> _TransportResponse:
        self.calls.append(kwargs)
        return self.response


async def _async_value(value: object):
    return value


def test_openbao_is_an_official_plugin() -> None:
    plugin = official_plugin("netbox-openbao")
    assert plugin is not None
    assert plugin.sdk_module == "netbox_sdk.openbao"
    assert plugin.cli_command == "openbao"


def test_fixed_collection_inventory_and_restrictions() -> None:
    assert {spec.key for spec in openbao_resources()} == EXPECTED_COLLECTIONS
    assert find_openbao_resource("access-logs").supported_actions == ("list", "get")
    assert "create" in find_openbao_resource("credentials").supported_actions
    index = build_openbao_schema_index()
    assert index.resource_paths("plugins", "openbao/credentials") is not None


def test_fixed_action_inventory_matches_canonical_routes() -> None:
    actual = {
        spec.key: spec.path_template.removeprefix("/api/plugins/openbao/")
        for spec in openbao_actions()
    }
    assert actual == EXPECTED_ACTION_PATHS
    assert len(actual) == len(openbao_actions())
    method_routes = [
        (method, spec.path_template) for spec in openbao_actions() for method in spec.methods
    ]
    assert len(method_routes) == len(set(method_routes))
    assert find_openbao_action("credential.quick-add-ssh").planned is False
    assert not any("generated-key" in key for key in actual)


def test_fixed_action_methods_material_and_binary_are_independent_oracles() -> None:
    actions = {spec.key: spec for spec in openbao_actions()}
    for key, spec in actions.items():
        expected_methods = EXPECTED_MULTI_METHODS.get(
            key, ("GET",) if key in EXPECTED_GET_ONLY else ("POST",)
        )
        assert spec.methods == expected_methods, key
        assert spec.material is (key in EXPECTED_MATERIAL), key
        assert spec.binary == EXPECTED_BINARY.get(key, "none"), key


def test_fixed_collection_crud_matrix_is_independent() -> None:
    actual = {spec.key: spec.supported_actions for spec in openbao_resources()}
    mutable = (
        "list",
        "get",
        "create",
        "update",
        "patch",
        "delete",
        "bulk-update",
        "bulk-patch",
        "bulk-delete",
    )
    assert actual == {
        "clusters": mutable,
        "engines": mutable,
        "policies": mutable,
        "credentials": mutable,
        "assignments": mutable,
        "type-schemas": mutable,
        "access-logs": ("list", "get"),
        "administration-logs": ("list", "get"),
        "procedure-runs": ("list", "get"),
        "settings": mutable,
        "auth-material": mutable,
        "ssh-public-keys": mutable,
    }


@pytest.mark.parametrize(
    "path",
    [
        "/api/plugins/openbao/credentials/12/reveal/",
        "/api/plugins%2Fopenbao/credentials/12/reveal/",
        "/api/ignored/%2e%2e/plugins/openbao/credentials/12/reveal/",
        "/api/ignored/../plugins/openbao/credentials/12/reveal/",
        "/API//PLUGINS/OPENBAO/CREDENTIALS/12/REVEAL",
        "/api/plugins/openbao/assignments/7/reveal-credential/",
        "/api/plugins/openbao/clusters/3/raft/snapshot/",
    ],
)
def test_material_path_classifier_canonicalizes_hostile_variants(path: str) -> None:
    assert is_openbao_material_response_path(path)


def test_material_path_classifier_does_not_overclassify_metadata_routes() -> None:
    assert not is_openbao_material_response_path("/api/plugins/openbao/credentials/")
    assert not is_openbao_material_response_path("/api/plugins/openbao/auth-material/4/")
    assert not is_openbao_material_response_path("/api/plugins/openbao/clusters/3/health/")
    for action in ("rotate", "stage", "promote", "discard"):
        assert not is_openbao_material_response_path(
            f"/api/plugins/openbao/credentials/1/{action}/"
        )


@pytest.mark.parametrize("resource", ["credentials", "auth-material", "engines", "clusters"])
@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH"])
def test_secret_write_classifier_refuses_collection_variants(resource: str, method: str) -> None:
    path = f"/api/ignored/%2e%2e/plugins//openbao/{resource}/"
    assert is_openbao_secret_write_path(path, method)
    with pytest.raises(ValueError, match="use `nbx openbao` instead"):
        refuse_generic_openbao_material_path(path, method)
    assert not is_openbao_secret_write_path(path, "GET")
    refuse_generic_openbao_material_path(path, "GET")


@pytest.mark.parametrize("status", [404, 405])
async def test_missing_action_capability_fails_without_fallback(status: int) -> None:
    transport = FakeClient()

    async def missing(method: str, path: str, **kwargs: Any) -> ApiResponse:
        transport.calls.append({"method": method, "path": path, **kwargs})
        return ApiResponse(status=status, text='{"detail":"Not found."}', headers={})

    transport.request_one_shot = missing  # type: ignore[method-assign]
    client = OpenBaoClient(transport)  # type: ignore[arg-type]
    with pytest.raises(
        OpenBaoCapabilityError,
        match="this netbox-openbao version does not support settings.singleton",
    ):
        await client.request_action("settings.singleton")
    assert len(transport.calls) == 1


def test_material_body_json_is_rejected_before_client_creation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(openbao_cli, "_get_client", lambda: pytest.fail("client created"))
    result = CliRunner().invoke(
        openbao_cli.openbao_app,
        [
            "actions",
            "credential-reveal",
            "--id",
            "12",
            "--body-json",
            '{"reason":"maintenance"}',
            "--confirm",
            "--json",
        ],
        terminal_width=240,
        env={"COLUMNS": "300"},
    )
    assert result.exit_code != 0
    assert "--body-json" in strip_terminal_control(result.output)
    assert "forbidden" in strip_terminal_control(result.output)


def test_raw_cli_refuses_material_before_client_creation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import netbox_cli

    monkeypatch.setattr(netbox_cli, "_get_client", lambda: pytest.fail("client created"))
    result = CliRunner().invoke(
        netbox_cli.app,
        ["call", "GET", "/api/plugins%2Fopenbao/credentials/12/reveal/"],
        terminal_width=240,
    )
    assert result.exit_code != 0
    assert "use `nbx openbao` instead" in strip_terminal_control(result.output)


def test_dynamic_plugin_get_allows_nonsecret_credential_record() -> None:
    from netbox_cli.dynamic import _handle_dynamic_invocation

    client = FakeClient()
    _handle_dynamic_invocation(
        ["plugins", "openbao/credentials", "get", "--id", "12"],
        client_factory=lambda: client,  # type: ignore[arg-type, return-value]
        index_factory=build_openbao_schema_index,
    )
    assert client.calls[0]["path"] == "/api/plugins/openbao/credentials/12/"


def test_private_material_input_requires_regular_owner_private_file(tmp_path: Path) -> None:
    source = tmp_path / "secret.json"
    source.write_text('{"password":"replacement"}', encoding="utf-8")
    source.chmod(0o644)
    with pytest.raises(Exception, match="mode 0600 or stricter"):
        openbao_cli._read_private_json(source, param_hint="--secrets-file")
    source.chmod(0o700)
    with pytest.raises(Exception, match="mode 0600 or stricter"):
        openbao_cli._read_private_json(source, param_hint="--secrets-file")
    source.chmod(0o600)
    assert openbao_cli._read_private_json(source, param_hint="--secrets-file") == {
        "password": "replacement"
    }
    link = tmp_path / "secret-link.json"
    link.symlink_to(source)
    with pytest.raises(Exception, match="owner-private"):
        openbao_cli._read_private_json(link, param_hint="--secrets-file")


@pytest.mark.parametrize(
    ("command", "expected_path"),
    [
        (["credentials", "list", "--json"], "/api/plugins/openbao/credentials/"),
        (["credentials", "get", "--id", "12", "--json"], "/api/plugins/openbao/credentials/12/"),
        (["engines", "list", "--json"], "/api/plugins/openbao/engines/"),
    ],
)
def test_typed_resource_reads_allow_nonsecret_records(
    monkeypatch: pytest.MonkeyPatch, command: list[str], expected_path: str
) -> None:
    client = FakeClient()
    monkeypatch.setattr(openbao_cli, "_get_client", lambda: client)
    result = CliRunner().invoke(openbao_cli.openbao_app, command)
    assert result.exit_code == 0, result.output
    assert client.calls[0]["path"] == expected_path


def test_typed_secret_resource_write_rejects_body_json_before_client(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(openbao_cli, "_get_client", lambda: pytest.fail("client created"))
    result = CliRunner().invoke(
        openbao_cli.openbao_app,
        [
            "credentials",
            "create",
            "--dry-run",
            "--body-json",
            '{"name":"x","secret_data":{"password":"hidden"}}',
        ],
    )
    assert result.exit_code != 0
    assert "--body-json is forbidden" in strip_terminal_control(result.output)


@pytest.mark.parametrize("source", ["file", "stdin"])
def test_typed_secret_resource_write_accepts_private_sources(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, source: str
) -> None:
    client = FakeClient()
    monkeypatch.setattr(openbao_cli, "_get_client", lambda: client)
    body = '{"name":"x","secret_data":{"password":"hidden"}}'
    args = ["credentials", "create", "--confirm", "--json"]
    input_text = None
    if source == "file":
        path = tmp_path / "credential.json"
        path.write_text(body, encoding="utf-8")
        path.chmod(0o600)
        args.extend(["--body-file", str(path)])
    else:
        args.append("--body-stdin")
        input_text = body
    result = CliRunner().invoke(openbao_cli.openbao_app, args, input=input_text)
    assert result.exit_code == 0, result.output
    assert client.calls[0]["payload"]["secret_data"]["password"] == "hidden"


def test_typed_secret_resource_dry_run_redacts_write_only_fields(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    path = tmp_path / "credential.json"
    path.write_text('{"name":"x","secret_data":{"password":"never-preview"}}', encoding="utf-8")
    path.chmod(0o600)
    monkeypatch.setattr(openbao_cli, "_get_client", lambda: pytest.fail("client created"))
    result = CliRunner().invoke(
        openbao_cli.openbao_app,
        ["credentials", "create", "--body-file", str(path), "--dry-run"],
    )
    assert result.exit_code == 0, result.output
    assert "never-preview" not in strip_terminal_control(result.output)
    assert "redacted" in strip_terminal_control(result.output)


def test_material_response_defaults_to_private_file_and_redacted_json(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    response = ApiResponse(
        status=200,
        text='{"secret_data":{"password":"do-not-print"}}',
        headers={},
    )
    output = tmp_path / "reveal.json"
    openbao_cli._emit_material_response(
        response,
        output_file=output,
        force=False,
        show_secret=False,
        as_json=False,
    )
    rendered = capsys.readouterr().out
    assert "do-not-print" not in rendered
    assert output.read_text(encoding="utf-8") == response.text
    assert stat.S_IMODE(output.stat().st_mode) == 0o600
    openbao_cli._emit_material_response(
        response,
        output_file=None,
        force=False,
        show_secret=False,
        as_json=True,
    )
    rendered = capsys.readouterr().out
    assert "do-not-print" not in rendered
    assert '"status": 200' in rendered


def test_material_response_force_secures_existing_file_and_refuses_symlink(
    tmp_path: Path,
) -> None:
    response = ApiResponse(status=200, text='{"secret_data":{"password":"new"}}', headers={})
    output = tmp_path / "reveal.json"
    output.write_text("old", encoding="utf-8")
    output.chmod(0o644)
    openbao_cli._emit_material_response(
        response,
        output_file=output,
        force=True,
        show_secret=False,
        as_json=False,
    )
    assert output.read_text(encoding="utf-8") == response.text
    assert stat.S_IMODE(output.stat().st_mode) == 0o600
    link = tmp_path / "reveal-link.json"
    link.symlink_to(output)
    with pytest.raises(Exception, match="not a symlink"):
        openbao_cli._emit_material_response(
            response,
            output_file=link,
            force=True,
            show_secret=False,
            as_json=False,
        )


def test_show_secret_requires_tty(monkeypatch: pytest.MonkeyPatch) -> None:
    response = ApiResponse(status=200, text='{"secret_data":{"password":"new"}}', headers={})
    monkeypatch.setattr(openbao_cli.sys.stdout, "isatty", lambda: False)
    with pytest.raises(Exception, match="interactive terminal"):
        openbao_cli._emit_material_response(
            response,
            output_file=None,
            force=False,
            show_secret=True,
            as_json=False,
        )


def test_plain_confirmation_cannot_authorize_destructive_action(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(openbao_cli, "_get_client", lambda: pytest.fail("client created"))
    result = CliRunner().invoke(
        openbao_cli.openbao_app,
        ["actions", "credential-discard", "--id", "12", "--confirm", "--json"],
    )
    assert result.exit_code != 0
    assert "--confirm-identity 12" in strip_terminal_control(result.output)


def test_typed_commands_have_no_secret_value_options() -> None:
    from typer.main import get_command

    root = get_command(openbao_cli.openbao_app)
    forbidden = {"password", "private_key", "passphrase", "secret", "secret_data", "token"}
    pending = [root]
    while pending:
        command = pending.pop()
        pending.extend(getattr(command, "commands", {}).values())
        assert forbidden.isdisjoint(parameter.name for parameter in command.params)


def test_typed_credential_create_uses_private_secret_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    client = FakeClient()
    source = tmp_path / "credential.json"
    source.write_text('{"password":"replacement"}', encoding="utf-8")
    source.chmod(0o600)
    monkeypatch.setattr(openbao_cli, "_get_client", lambda: client)
    result = CliRunner().invoke(
        openbao_cli.openbao_app,
        [
            "credential",
            "create",
            "--name",
            "router",
            "--credential-type",
            "username-password",
            "--policy",
            "4",
            "--secrets-file",
            str(source),
            "--confirm",
            "--json",
        ],
    )
    assert result.exit_code == 0, result.output
    assert client.calls == [
        {
            "kind": "json",
            "method": "POST",
            "path": "/api/plugins/openbao/credentials/",
            "query": {},
            "payload": {
                "name": "router",
                "credential_type": "username-password",
                "policy": 4,
                "generate_ssh_key": False,
                "secret_data": {"password": "replacement"},
            },
            "headers": None,
        }
    ]


@pytest.mark.parametrize("action", ["rotate", "stage"])
def test_typed_rotation_commands_never_take_secret_values_on_argv(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, action: str
) -> None:
    client = FakeClient()
    source = tmp_path / f"{action}.json"
    source.write_text('{"password":"replacement"}', encoding="utf-8")
    source.chmod(0o600)
    monkeypatch.setattr(openbao_cli, "_get_client", lambda: client)
    result = CliRunner().invoke(
        openbao_cli.openbao_app,
        [
            "credential",
            action,
            "12",
            "--secrets-file",
            str(source),
            "--confirm",
            "--json",
        ],
    )
    assert result.exit_code == 0, result.output
    call = client.calls[0]
    assert call["method"] == "POST"
    assert call["path"] == f"/api/plugins/openbao/credentials/12/{action}/"
    assert call["payload"] == {"secret_data": {"password": "replacement"}}


def test_typed_reveal_writes_private_output(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    client = FakeClient()
    output = tmp_path / "credential-12.json"
    monkeypatch.setattr(openbao_cli, "_get_client", lambda: client)
    result = CliRunner().invoke(
        openbao_cli.openbao_app,
        [
            "credential",
            "reveal",
            "12",
            "--reason",
            "maintenance",
            "--output-file",
            str(output),
            "--confirm",
        ],
        terminal_width=240,
        env={"COLUMNS": "300"},
    )
    assert result.exit_code == 0, result.output
    assert client.calls[0]["method"] == "POST"
    assert client.calls[0]["path"] == "/api/plugins/openbao/credentials/12/reveal/"
    assert client.calls[0]["payload"] == {"reason": "maintenance"}
    assert stat.S_IMODE(output.stat().st_mode) == 0o600


def test_typed_promote_discard_versions_and_assign_transports(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = FakeClient()
    monkeypatch.setattr(openbao_cli, "_get_client", lambda: client)
    runner = CliRunner()
    commands = [
        ["credential", "promote", "12", "--verified", "--confirm", "--json"],
        ["credential", "discard", "12", "--confirm-identity", "12", "--json"],
        ["credential", "versions", "12", "--json"],
        [
            "credential",
            "assign",
            "--credential",
            "12",
            "--object-type",
            "dcim.device",
            "--object-id",
            "1",
            "--purpose",
            "management",
            "--confirm",
            "--json",
        ],
    ]
    for command in commands:
        result = runner.invoke(openbao_cli.openbao_app, command)
        assert result.exit_code == 0, result.output
    assert [(call["method"], call["path"]) for call in client.calls] == [
        ("POST", "/api/plugins/openbao/credentials/12/promote/"),
        ("POST", "/api/plugins/openbao/credentials/12/discard/"),
        ("GET", "/api/plugins/openbao/credentials/12/versions/"),
        ("POST", "/api/plugins/openbao/assignments/"),
    ]
    assert client.calls[-1]["payload"] == {
        "credential": 12,
        "assigned_object_type": "dcim.device",
        "assigned_object_id": 1,
        "is_primary": False,
        "enabled": True,
        "purpose": "management",
    }


def test_assignment_reveal_builds_bound_post_body(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    class AssignmentClient(FakeClient):
        async def request_one_shot(self, method: str, path: str, **kwargs: Any) -> ApiResponse:
            self.calls.append({"kind": "json", "method": method, "path": path, **kwargs})
            if path.endswith("/assignments/7/"):
                return ApiResponse(
                    status=200,
                    text=json.dumps(
                        {
                            "id": 7,
                            "last_updated": "2026-12-01T00:00:00Z",
                            "assigned_object_type": {"app_label": "dcim", "model": "device"},
                            "assigned_object_id": 1,
                            "purpose": "management",
                            "credential": {
                                "uuid": "00000000-0000-0000-0000-000000000012",
                                "credential_type": "username-password",
                                "kv_version": 3,
                                "live_kv_version": 2,
                            },
                        }
                    ),
                    headers={},
                )
            return ApiResponse(
                status=200,
                text='{"secret_data":{"password":"not-on-terminal"}}',
                headers={},
            )

    client = AssignmentClient()
    output = tmp_path / "assignment.json"
    monkeypatch.setattr(openbao_cli, "_get_client", lambda: client)
    result = CliRunner().invoke(
        openbao_cli.openbao_app,
        [
            "assignments",
            "reveal",
            "7",
            "--reason",
            "maintenance",
            "--output-file",
            str(output),
            "--confirm",
        ],
    )
    assert result.exit_code == 0, result.output
    reveal = client.calls[1]
    assert reveal["path"] == "/api/plugins/openbao/assignments/7/reveal-credential/"
    assert reveal["payload"] == {
        "reason": "maintenance",
        "assignment_revision": "2026-12-01T00:00:00Z",
        "object_type": "dcim.device",
        "object_id": 1,
        "purpose": "management",
        "credential_uuid": "00000000-0000-0000-0000-000000000012",
        "credential_type": "username-password",
        "kv_version": 2,
    }
    assert "not-on-terminal" not in strip_terminal_control(result.output)


async def test_json_action_forwards_exact_transport_without_cache() -> None:
    transport = FakeClient()
    client = OpenBaoClient(transport)  # type: ignore[arg-type]
    await client.request_action(
        "cluster.auth-resource",
        method="POST",
        path_parameters={
            "id": 7,
            "mount_path": "userpass",
            "resource_key": "users",
            "name": "alice",
        },
        query={"list": "true"},
        payload={"policies": ["ops"]},
        headers={"If-Match": "etag"},
    )
    assert transport.calls == [
        {
            "kind": "json",
            "method": "POST",
            "path": "/api/plugins/openbao/clusters/7/auth-resources/userpass/users/alice/",
            "query": {"list": "true"},
            "payload": {"policies": ["ops"]},
            "headers": {"If-Match": "etag"},
        }
    ]


async def test_generated_key_uses_standard_credentials_create_payload() -> None:
    transport = FakeClient()
    client = OpenBaoClient(transport)  # type: ignore[arg-type]
    await client.request_resource(
        "credentials",
        "create",
        payload={"name": "router", "generate_ssh_key": True, "ssh_key_type": "ed25519"},
    )
    call = transport.calls[0]
    assert call["method"] == "POST"
    assert call["path"] == "/api/plugins/openbao/credentials/"
    assert call["payload"]["generate_ssh_key"] is True


async def test_binary_snapshot_helpers_are_bounded_and_exact(tmp_path: Path) -> None:
    transport = FakeClient()
    client = OpenBaoClient(transport)  # type: ignore[arg-type]
    source = tmp_path / "snapshot.snap"
    source.write_bytes(b"raft")
    source.chmod(0o600)
    assert await client.download_snapshot(3, max_bytes=99) == b"snapshot"
    await client.upload_snapshot(
        3,
        source,
        force=True,
        reason="recovery",
        confirmation="FORCE RESTORE SNAPSHOT primary",
        openbao_cluster_id="raft-cluster-a",
        configuration_index=17,
        max_bytes=99,
    )
    assert transport.calls[0]["path"] == "/api/plugins/openbao/clusters/3/raft/snapshot/"
    assert transport.calls[0]["max_response_bytes"] == 99
    assert transport.calls[1]["path"].endswith("/raft/snapshot/restore-force/")
    assert transport.calls[1]["max_request_bytes"] == 99
    assert transport.calls[1]["headers"]["X-OpenBao-Raft-Index"] == "17"


async def test_invalid_path_values_and_snapshot_metadata_fail_before_transport(
    tmp_path: Path,
) -> None:
    transport = FakeClient()
    client = OpenBaoClient(transport)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="Unsafe"):
        await client.request_action(
            "cluster.auth-method", path_parameters={"id": 1, "mount_path": "../root"}
        )
    source = tmp_path / "snapshot.snap"
    source.write_bytes(b"12345")
    source.chmod(0o600)
    with pytest.raises(ValueError, match="must start"):
        await client.upload_snapshot(
            1,
            source,
            reason="recovery",
            confirmation="FORCE RESTORE SNAPSHOT primary",
            openbao_cluster_id="raft-cluster-a",
            configuration_index=17,
        )
    assert transport.calls == []


def test_cli_write_confirmation_precedes_client_creation(monkeypatch: pytest.MonkeyPatch) -> None:
    created = False

    def forbidden_client() -> None:
        nonlocal created
        created = True
        raise AssertionError("client was created before confirmation")

    monkeypatch.setattr(openbao_cli, "_get_client", forbidden_client)
    result = CliRunner().invoke(
        openbao_cli.openbao_app,
        [
            "actions",
            "credential-rotate",
            "--id",
            "12",
            "--body-json",
            '{"secret_data":{"password":"new"}}',
        ],
    )
    assert result.exit_code != 0
    assert created is False


def test_material_get_confirmation_precedes_client_creation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        openbao_cli, "_get_client", lambda: pytest.fail("material GET created a client")
    )
    result = CliRunner().invoke(
        openbao_cli.openbao_app,
        ["actions", "credential-reveal", "--id", "12"],
    )
    assert result.exit_code != 0


def test_snapshot_download_rejects_body_json_before_client_creation(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(openbao_cli, "_get_client", lambda: pytest.fail("client created"))
    result = CliRunner().invoke(
        openbao_cli.openbao_app,
        [
            "snapshot",
            "download",
            "--id",
            "1",
            "--output-file",
            str(tmp_path / "snapshot.snap"),
            "--method",
            "POST",
            "--body-json",
            '{"reason":"maintenance"}',
            "--confirm",
        ],
        terminal_width=240,
    )
    assert result.exit_code != 0
    assert "--body-json" in strip_terminal_control(result.output)
    assert "forbidden" in strip_terminal_control(result.output)


def test_private_snapshot_write_is_exclusive_and_mode_0600(tmp_path: Path) -> None:
    output = tmp_path / "cluster.snap"
    openbao_cli._write_private_exclusive(output, b"snapshot")
    assert output.read_bytes() == b"snapshot"
    assert stat.S_IMODE(output.stat().st_mode) == 0o600
    with pytest.raises(Exception, match="already exists"):
        openbao_cli._write_private_exclusive(output, b"replacement")
    assert output.read_bytes() == b"snapshot"


def test_private_snapshot_write_removes_partial_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    output = tmp_path / "cluster.snap"

    def fail_sync(descriptor: int) -> None:
        raise RuntimeError(f"fsync failed for {descriptor}")

    monkeypatch.setattr(openbao_cli.os, "fsync", fail_sync)
    with pytest.raises(RuntimeError, match="fsync failed"):
        openbao_cli._write_private_exclusive(output, b"snapshot")
    assert not output.exists()


async def test_one_shot_transport_disables_redirects_preserves_auth_and_does_not_replay(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    session = _TransportSession(_TransportResponse(status=403, chunks=[b"invalid v2 token"]))
    client = NetBoxApiClient(
        Config(
            base_url="https://netbox.example.com",
            token_version="v2",
            token_key="key",
            token_secret="secret",
        )
    )
    client.persistent_headers = {"Authorization": "Bearer persistent"}
    monkeypatch.setattr(client, "_get_session", lambda: _async_value(session))
    response = await client.request_one_shot(
        "GET", "/api/plugins/openbao/credentials/", headers={"authorization": "Bearer call"}
    )
    assert response.status == 403
    assert len(session.calls) == 1
    assert session.calls[0]["allow_redirects"] is False
    assert session.calls[0]["headers"]["Authorization"] == "Bearer call"


async def test_material_response_is_never_cached_or_logged(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    client = NetBoxApiClient(
        Config(base_url="https://netbox.example.com", token_version="v1", token_secret="token")
    )
    secret = "never-cache-or-log-this-value"

    async def response(*args: object, **kwargs: object) -> ApiResponse:
        del args, kwargs
        return ApiResponse(
            status=200,
            text=json.dumps({"secret_data": {"password": secret}}),
            headers={},
        )

    monkeypatch.setattr(client, "_request_once", response)
    monkeypatch.setattr(client, "_get_session", lambda: _async_value(object()))
    with caplog.at_level("DEBUG"):
        result = await client.request(
            "GET",
            "/api/plugins/openbao/credentials/12/reveal/",
        )
        await client.request_one_shot(
            "POST",
            "/api/plugins/openbao/credentials/",
            payload={"secret_data": {"password": secret}},
        )
    assert secret in result.text
    assert not any(
        secret.encode() in path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()
    )
    assert secret not in caplog.text


async def test_one_shot_write_defensively_invalidates_after_transport_failure(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    client = NetBoxApiClient(Config(base_url="https://netbox.example.com"))
    invalidated: list[tuple[str, object]] = []

    async def failed_request(*args: object, **kwargs: object) -> ApiResponse:
        del args, kwargs
        raise RuntimeError("connection lost")

    async def invalidate(path: str, payload: object) -> None:
        invalidated.append((path, payload))

    monkeypatch.setattr(client, "_request_once", failed_request)
    monkeypatch.setattr(client, "_get_session", lambda: _async_value(object()))
    monkeypatch.setattr(client, "_safe_invalidate_related_cache", invalidate)
    payload = {"name": "router"}
    with pytest.raises(RuntimeError, match="connection lost"):
        await client.request_one_shot("POST", "/api/plugins/openbao/credentials/", payload=payload)
    assert invalidated == [("/api/plugins/openbao/credentials/", payload)]


async def test_binary_upload_streams_bounded_error_and_invalidates(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    source = tmp_path / "snapshot.snap"
    source.write_bytes(b"raft")
    source.chmod(0o600)
    session = _TransportSession(_TransportResponse(status=500, chunks=[b'{"detail":"failed"}']))
    client = NetBoxApiClient(Config(base_url="https://netbox.example.com"))
    invalidated: list[str] = []

    async def invalidate(path: str, payload: object) -> None:
        del payload
        invalidated.append(path)

    monkeypatch.setattr(client, "_get_session", lambda: _async_value(session))
    monkeypatch.setattr(client, "_safe_invalidate_related_cache", invalidate)
    with pytest.raises(RequestError):
        await client.request_binary_upload(
            "POST",
            "/api/plugins/openbao/clusters/1/raft/snapshot/restore/",
            source=source,
            max_request_bytes=4,
        )
    assert session.calls[0]["allow_redirects"] is False
    assert invalidated == ["/api/plugins/openbao/clusters/1/raft/snapshot/restore/"]


async def test_binary_upload_rejects_streamed_oversized_response(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    source = tmp_path / "snapshot.snap"
    source.write_bytes(b"raft")
    source.chmod(0o600)
    session = _TransportSession(_TransportResponse(chunks=[b"123", b"456"]))
    client = NetBoxApiClient(Config(base_url="https://netbox.example.com", max_response_bytes=5))
    monkeypatch.setattr(client, "_get_session", lambda: _async_value(session))
    with pytest.raises(ResponseSizeLimitError):
        await client.request_binary_upload(
            "POST",
            "/api/plugins/openbao/clusters/1/raft/snapshot/restore/",
            source=source,
            max_request_bytes=4,
        )


async def test_binary_upload_rejects_symlink_and_oversized_descriptor(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    source = tmp_path / "snapshot.snap"
    source.write_bytes(b"12345")
    source.chmod(0o600)
    link = tmp_path / "linked.snap"
    link.symlink_to(source)
    client = NetBoxApiClient(Config(base_url="https://netbox.example.com"))
    monkeypatch.setattr(
        client, "_get_session", lambda: pytest.fail("invalid source created a session")
    )
    with pytest.raises(ValueError, match="between 1 and 4"):
        await client.request_binary_upload(
            "POST",
            "/api/plugins/openbao/clusters/1/raft/snapshot/restore/",
            source=source,
            max_request_bytes=4,
        )
    with pytest.raises(ValueError, match="regular, readable"):
        await client.request_binary_upload(
            "POST",
            "/api/plugins/openbao/clusters/1/raft/snapshot/restore/",
            source=link,
            max_request_bytes=10,
        )


async def test_binary_upload_requires_owner_private_source(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    source = tmp_path / "snapshot.snap"
    source.write_bytes(b"raft")
    source.chmod(0o644)
    client = NetBoxApiClient(Config(base_url="https://netbox.example.com"))
    monkeypatch.setattr(
        client, "_get_session", lambda: pytest.fail("insecure source created a session")
    )
    with pytest.raises(ValueError, match="owner-private"):
        await client.request_binary_upload(
            "POST",
            "/api/plugins/openbao/clusters/1/raft/snapshot/restore/",
            source=source,
            max_request_bytes=4,
        )


def test_cli_never_registers_bulk_delete_and_every_delete_needs_identity() -> None:
    import typer.main

    command = typer.main.get_command(openbao_cli.openbao_app)
    for spec in openbao_resources():
        group = command.commands[spec.command]  # type: ignore[attr-defined]
        assert "bulk-delete" not in group.commands, spec.key
        if "delete" in spec.supported_actions:
            params = {param.name for param in group.commands["delete"].params}
            assert "confirm_identity" in params, spec.key


def test_resource_delete_rejects_plain_confirm() -> None:
    result = CliRunner().invoke(
        openbao_cli.openbao_app, ["type-schemas", "delete", "--id", "4", "--confirm"]
    )
    assert result.exit_code != 0
