"""First-class ``nbx openbao`` commands."""

from __future__ import annotations

import io
import json
import os
import stat
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

import typer

from netbox_cli.dynamic import _build_action_command
from netbox_cli.runtime import _get_client
from netbox_cli.support import print_dry_run, print_response, run_with_spinner
from netbox_cli.write_confirmation import require_write_confirmation
from netbox_sdk.client import NetBoxApiClient
from netbox_sdk.openbao import (
    DEFAULT_SNAPSHOT_LIMIT,
    OpenBaoClient,
    build_openbao_schema_index,
    openbao_actions,
    openbao_resources,
)
from netbox_sdk.schema import SchemaIndex
from netbox_sdk.services import (
    load_json_payload,
    parse_header_pairs,
    parse_key_value_pairs,
    resolve_dynamic_request,
)

openbao_app = typer.Typer(
    add_completion=False,
    no_args_is_help=True,
    help="Manage credentials and reviewed OpenBao administration through NetBox.",
)
actions_app = typer.Typer(no_args_is_help=True, help="Maintained custom REST actions.")
snapshot_app = typer.Typer(no_args_is_help=True, help="Bounded Raft snapshot transfer.")
credential_app = typer.Typer(no_args_is_help=True, help="Typed credential lifecycle workflows.")
assignments_app = typer.Typer(
    no_args_is_help=True, help="Credential assignment records and reveal."
)

MAX_MATERIAL_JSON_BYTES = 1024 * 1024
_DESTRUCTIVE_ACTIONS = {
    "cluster.raft-remove-peer",
    "cluster.seal",
    "cluster.secret-engine-disable",
    "credential.discard",
}
_DESTRUCTIVE_DELETE_ACTIONS = {
    "cluster.approle-secret-id-accessor",
    "cluster.auth-method",
    "cluster.auth-mfa-enforcement",
    "cluster.auth-mfa-method",
    "cluster.auth-mfa-totp-entity",
    "cluster.auth-resource",
    "cluster.auth-resource-list",
}
_SECRET_WRITE_RESOURCES = {"auth-material", "clusters", "credentials", "engines"}
_SECRET_WRITE_ACTIONS = {"create", "update", "patch", "bulk-update", "bulk-patch"}
_OPENBAO_WRITE_ONLY_FIELDS = {
    "clear_fields",
    "client_cert",
    "client_key",
    "generate_ssh_key",
    "k8s_jwt_path",
    "k8s_role",
    "leader_ca_cert",
    "leader_client_cert",
    "leader_client_key",
    "role_id",
    "secret_data",
    "secret_id",
    "ssh_key_type",
    "token",
}


class _OpenBaoOneShotClient:
    """Present the dynamic CLI client API while forcing one-shot dispatch."""

    allow_openbao_material = True

    def __init__(self, client: Any) -> None:
        self._client = client

    async def request(self, method: str, path: str, **kwargs: Any) -> Any:
        kwargs.pop("use_cache", None)
        return await self._client.request_one_shot(method, path, **kwargs)

    async def close(self) -> None:
        await self._client.close()

    def __getattr__(self, name: str) -> Any:
        return getattr(self._client, name)


def _get_openbao_client() -> _OpenBaoOneShotClient:
    return _OpenBaoOneShotClient(_get_client())


def _open_private_output(path: Path, *, force: bool) -> tuple[int, bool]:
    nofollow = getattr(os, "O_NOFOLLOW", 0)
    write_flags = os.O_WRONLY | os.O_NONBLOCK | nofollow
    try:
        if force:
            try:
                return os.open(path, write_flags), False
            except FileNotFoundError:
                pass
        return os.open(path, write_flags | os.O_CREAT | os.O_EXCL, 0o600), True
    except FileExistsError as exc:
        raise typer.BadParameter(
            "Output already exists; refusing to overwrite", param_hint="--output-file"
        ) from exc
    except OSError as exc:
        raise typer.BadParameter(
            "Output must be a regular file and not a symlink", param_hint="--output-file"
        ) from exc


def _remove_created_output(path: Path, identity: os.stat_result) -> None:
    try:
        current = path.lstat()
        if (current.st_dev, current.st_ino) == (identity.st_dev, identity.st_ino):
            path.unlink()
    except FileNotFoundError:
        pass


def _write_private(path: Path, data: bytes, *, force: bool = False) -> None:
    descriptor, created = _open_private_output(path, force=force)
    identity = os.fstat(descriptor)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            if not stat.S_ISREG(identity.st_mode):
                raise typer.BadParameter(
                    "Output must be a regular file", param_hint="--output-file"
                )
            os.fchmod(stream.fileno(), 0o600)
            if force:
                os.ftruncate(stream.fileno(), 0)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
    except Exception:
        if created:
            _remove_created_output(path, identity)
        raise


def _write_private_exclusive(path: Path, data: bytes) -> None:
    _write_private(path, data)


def _read_bounded_json_stream(
    stream: Any, *, param_hint: str, require_object: bool = True
) -> dict[str, Any] | list[Any]:
    data = stream.read(MAX_MATERIAL_JSON_BYTES + 1)
    if isinstance(data, str):
        raw = data.encode("utf-8")
    else:
        raw = bytes(data)
    if len(raw) > MAX_MATERIAL_JSON_BYTES:
        raise typer.BadParameter("Secret JSON exceeds the 1 MiB limit", param_hint=param_hint)
    try:
        value = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise typer.BadParameter(
            "Secret input must be a JSON object", param_hint=param_hint
        ) from exc
    if not isinstance(value, (dict, list)) or (require_object and not isinstance(value, dict)):
        raise typer.BadParameter("Secret input must be a JSON object", param_hint=param_hint)
    return value


def _read_private_json(
    path: Path, *, param_hint: str, require_object: bool = True
) -> dict[str, Any] | list[Any]:
    flags = os.O_RDONLY | os.O_NONBLOCK | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(path, flags)
    except OSError as exc:
        raise typer.BadParameter(
            "Secret file must be a regular owner-private file", param_hint=param_hint
        ) from exc
    with os.fdopen(descriptor, "rb") as stream:
        metadata = os.fstat(stream.fileno())
        permissions = stat.S_IMODE(metadata.st_mode)
        if not stat.S_ISREG(metadata.st_mode) or permissions & ~0o600:
            raise typer.BadParameter(
                "Secret file must be regular, not a symlink, and mode 0600 or stricter",
                param_hint=param_hint,
            )
        if metadata.st_size > MAX_MATERIAL_JSON_BYTES:
            raise typer.BadParameter("Secret JSON exceeds the 1 MiB limit", param_hint=param_hint)
        return _read_bounded_json_stream(
            stream, param_hint=param_hint, require_object=require_object
        )


def _read_stdin_json(*, param_hint: str, require_object: bool = True) -> dict[str, Any] | list[Any]:
    stream = getattr(sys.stdin, "buffer", sys.stdin)
    return _read_bounded_json_stream(stream, param_hint=param_hint, require_object=require_object)


def _load_material_object(
    *,
    body_json: str | None,
    body_file: Path | None,
    body_stdin: bool,
) -> dict[str, Any] | None:
    if body_json is not None:
        raise typer.BadParameter(
            "--body-json is forbidden for material actions; use stdin, an owner-private file, "
            "or a hidden prompt",
            param_hint="--body-json",
        )
    if body_file is not None and body_stdin:
        raise typer.BadParameter("Use either --body-file or --body-stdin, not both")
    if body_file is not None:
        return cast(dict[str, Any], _read_private_json(body_file, param_hint="--body-file"))
    if body_stdin:
        return cast(dict[str, Any], _read_stdin_json(param_hint="--body-stdin"))
    if sys.stdin.isatty():
        raw = typer.prompt(
            "Request body JSON (leave blank for no body)",
            default="",
            show_default=False,
            hide_input=True,
        )
        if raw:
            return cast(
                dict[str, Any],
                _read_bounded_json_stream(io.StringIO(raw), param_hint="hidden prompt"),
            )
    return None


def _emit_material_response(
    response: Any,
    *,
    output_file: Path | None,
    force: bool,
    show_secret: bool,
    as_json: bool,
) -> None:
    raw = response.text.encode("utf-8")
    metadata = {"status": response.status, "bytes": len(raw)}
    if output_file is not None:
        _write_private(output_file, raw, force=force)
        metadata["path"] = str(output_file)
        typer.echo(
            json.dumps(metadata, sort_keys=True)
            if as_json
            else (f"HTTP {response.status}; wrote {len(raw)} bytes to {output_file}")
        )
        return
    if show_secret:
        if not sys.stdout.isatty():
            raise typer.BadParameter("--show-secret requires an interactive terminal")
        typer.echo(response.text)
        return
    if as_json:
        typer.echo(json.dumps(metadata, sort_keys=True))
        return
    raise typer.BadParameter(
        "Material responses require --output-file; use --show-secret only in an interactive terminal"
    )


def _require_identity(expected: str, provided: str | None) -> None:
    identity = provided
    if identity is None and sys.stdin.isatty():
        identity = typer.prompt(f"Type {expected} to confirm")
    if identity != expected:
        raise typer.BadParameter(
            f"Destructive action requires --confirm-identity {expected}",
            param_hint="--confirm-identity",
        )


def _action_is_destructive(action_key: str, method: str, path_values: dict[str, str | int]) -> bool:
    if action_key in _DESTRUCTIVE_ACTIONS:
        return True
    if method == "DELETE" and action_key in _DESTRUCTIVE_DELETE_ACTIONS:
        return True
    return action_key == "cluster.auth-token" and str(path_values.get("operation", "")).startswith(
        "revoke"
    )


def _index() -> SchemaIndex:
    return build_openbao_schema_index()


def _load_object(body_json: str | None, body_file: str | None) -> dict[str, Any] | None:
    value = load_json_payload(body_json, body_file)
    if value is not None and not isinstance(value, dict):
        raise typer.BadParameter("OpenBao action bodies must be JSON objects")
    return value


def _run(coro: Any) -> Any:
    client = _get_client()
    return run_with_spinner(coro(client), close=client)


@openbao_app.command("resources")
def list_resources() -> None:
    """Print the fixed collection and action catalog without a client."""
    for spec in openbao_resources():
        typer.echo(f"resource {spec.command}: {', '.join(spec.supported_actions)}")
    for spec in openbao_actions():
        suffix = " (planned)" if spec.planned else ""
        typer.echo(f"action {spec.command}: {'|'.join(spec.methods)} {spec.path_template}{suffix}")


def _parse_action_parameters(
    path_param: list[str] | None,
    query: list[str] | None,
    header: list[str] | None,
    object_id: int | None,
) -> tuple[dict[str, str | int], dict[str, Any], dict[str, str]]:
    try:
        parsed_path_values = parse_key_value_pairs(path_param or [])
        query_values = parse_key_value_pairs(query or [])
        headers = parse_header_pairs(header or [])
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc
    if any(isinstance(value, list) for value in parsed_path_values.values()):
        raise typer.BadParameter(
            "OpenBao path parameters cannot be repeated", param_hint="--path-param"
        )
    path_values: dict[str, str | int] = {
        key: str(value) for key, value in parsed_path_values.items()
    }
    if object_id is not None:
        path_values["id"] = str(object_id)
    return path_values, query_values, headers


def _authorize_action(
    action_key: str,
    selected_method: str,
    path_values: dict[str, str | int],
    *,
    material: bool,
    confirm: bool,
    confirm_identity: str | None,
) -> None:
    if action_key == "credential.reveal" and selected_method != "POST":
        raise typer.BadParameter("Credential reveal is POST-only in the CLI", param_hint="--method")
    if _action_is_destructive(action_key, selected_method, path_values):
        _require_identity(str(path_values.get("id", "")), confirm_identity)
        return
    if material or selected_method not in {"GET", "HEAD"}:
        require_write_confirmation(confirmed=confirm)


def _load_action_payload(
    *,
    material: bool,
    body_json: str | None,
    body_file: Path | None,
    body_stdin: bool,
) -> dict[str, Any] | None:
    if material:
        return _load_material_object(
            body_json=body_json,
            body_file=body_file,
            body_stdin=body_stdin,
        )
    return _load_object(body_json, str(body_file) if body_file is not None else None)


def _print_action_response(
    response: Any,
    *,
    material: bool,
    output_file: Path | None,
    force: bool,
    show_secret: bool,
    as_json: bool,
) -> None:
    if material:
        _emit_material_response(
            response,
            output_file=output_file,
            force=force,
            show_secret=show_secret,
            as_json=as_json,
        )
        return
    print_response(response.status, response.text, as_json=as_json)


def _action_command(action_key: str, *, binary: str, default_method: str, material: bool) -> Any:
    def command(
        object_id: int | None = typer.Option(None, "--id", min=1),
        path_param: list[str] | None = typer.Option(
            None, "--path-param", help="Path key=value (repeatable)."
        ),
        method: str | None = typer.Option(None, "--method"),
        query: list[str] | None = typer.Option(None, "-q", "--query"),
        header: list[str] | None = typer.Option(None, "-H", "--header"),
        body_json: str | None = typer.Option(None, "--body-json"),
        body_file: Path | None = typer.Option(None, "--body-file"),
        body_stdin: bool = typer.Option(False, "--body-stdin"),
        confirm: bool = typer.Option(False, "--confirm"),
        confirm_identity: str | None = typer.Option(None, "--confirm-identity"),
        output_file: Path | None = typer.Option(None, "--output-file"),
        force: bool = typer.Option(False, "--force"),
        show_secret: bool = typer.Option(False, "--show-secret"),
        as_json: bool = typer.Option(False, "--json"),
    ) -> None:
        if binary != "none":
            raise typer.BadParameter("Use the openbao snapshot download/upload commands")
        path_values, query_values, headers = _parse_action_parameters(
            path_param, query, header, object_id
        )
        implicit_method = "POST" if action_key == "credential.reveal" else default_method
        selected_method = (method or implicit_method).upper()
        _authorize_action(
            action_key,
            selected_method,
            path_values,
            material=material,
            confirm=confirm,
            confirm_identity=confirm_identity,
        )
        payload = _load_action_payload(
            material=material,
            body_json=body_json,
            body_file=body_file,
            body_stdin=body_stdin,
        )

        async def invoke(client: Any) -> Any:
            return await OpenBaoClient(client).request_action(
                action_key,
                method=selected_method,
                path_parameters=path_values,
                query=query_values or None,
                payload=payload,
                headers=headers or None,
            )

        response = _run(invoke)
        _print_action_response(
            response,
            material=material,
            output_file=output_file,
            force=force,
            show_secret=show_secret,
            as_json=as_json,
        )

    return command


def _destructive_resource_delete(resource: str) -> Any:
    def command(
        object_id: int = typer.Option(..., "--id", min=1),
        query: list[str] | None = typer.Option(None, "-q", "--query"),
        header: list[str] | None = typer.Option(None, "-H", "--header"),
        confirm_identity: str | None = typer.Option(None, "--confirm-identity"),
        confirm: bool = typer.Option(False, "--confirm", hidden=True),
        as_json: bool = typer.Option(False, "--json"),
    ) -> None:
        del confirm
        _require_identity(str(object_id), confirm_identity)
        try:
            query_values = parse_key_value_pairs(query or [])
            headers = parse_header_pairs(header or [])
        except ValueError as exc:
            raise typer.BadParameter(str(exc)) from exc

        async def invoke(client: Any) -> Any:
            return await OpenBaoClient(client).request_resource(
                resource,
                "delete",
                object_id=object_id,
                query=query_values or None,
                headers=headers or None,
            )

        response = _run(invoke)
        print_response(response.status, response.text, as_json=as_json)

    return command


def _load_secret_write_payload(
    body_json: str | None, body_file: Path | None, body_stdin: bool
) -> dict[str, Any] | list[Any]:
    if body_json is not None:
        raise typer.BadParameter(
            "--body-json is forbidden for OpenBao secret writes; use --body-file or --body-stdin",
            param_hint="--body-json",
        )
    if (body_file is None) == (not body_stdin):
        raise typer.BadParameter("Use exactly one of --body-file or --body-stdin")
    if body_file is not None:
        return _read_private_json(body_file, param_hint="--body-file", require_object=False)
    return _read_stdin_json(param_hint="--body-stdin", require_object=False)


def _redact_openbao_write_only_fields(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: (
                "[redacted]"
                if str(key).casefold() in _OPENBAO_WRITE_ONLY_FIELDS
                else _redact_openbao_write_only_fields(item)
            )
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_redact_openbao_write_only_fields(item) for item in value]
    return value


def _secret_resource_command(resource: str, action: str) -> Any:
    requires_id = action in {"update", "patch"}

    def command(
        object_id: int | None = typer.Option(None, "--id", min=1),
        query: list[str] | None = typer.Option(None, "-q", "--query"),
        header: list[str] | None = typer.Option(None, "-H", "--header"),
        body_json: str | None = typer.Option(None, "--body-json"),
        body_file: Path | None = typer.Option(None, "--body-file"),
        body_stdin: bool = typer.Option(False, "--body-stdin"),
        dry_run: bool = typer.Option(False, "--dry-run"),
        confirm: bool = typer.Option(False, "--confirm"),
        as_json: bool = typer.Option(False, "--json"),
    ) -> None:
        if requires_id and object_id is None:
            raise typer.BadParameter("--id is required for this action")
        payload = _load_secret_write_payload(body_json, body_file, body_stdin)
        try:
            query_values = parse_key_value_pairs(query or [])
            headers = parse_header_pairs(header or [])
        except ValueError as exc:
            raise typer.BadParameter(str(exc)) from exc
        resolved = resolve_dynamic_request(
            _index(),
            "plugins",
            f"openbao/{resource}",
            action,
            object_id=object_id,
            query=query_values,
            payload=payload,
            allow_openbao_material=True,
        )
        if dry_run:
            print_dry_run(
                method=resolved.method,
                path=resolved.path,
                query=resolved.query,
                headers=headers,
                body=_redact_openbao_write_only_fields(resolved.payload),
            )
            return
        require_write_confirmation(confirmed=confirm)

        async def invoke(client: Any) -> Any:
            return await OpenBaoClient(client).request_resource(
                resource,
                action,
                object_id=object_id,
                query=query_values,
                payload=payload,
                headers=headers or None,
            )

        response = _run(invoke)
        print_response(response.status, response.text, as_json=as_json)

    return command


def _load_secret_source(secrets_file: Path | None, secrets_stdin: bool) -> dict[str, Any] | None:
    if secrets_file is not None and secrets_stdin:
        raise typer.BadParameter("Use either --secrets-file or --secrets-stdin, not both")
    if secrets_file is not None:
        return cast(
            dict[str, Any],
            _read_private_json(secrets_file, param_hint="--secrets-file"),
        )
    if secrets_stdin:
        return cast(dict[str, Any], _read_stdin_json(param_hint="--secrets-stdin"))
    return None


def _response_object(response: Any, *, label: str) -> dict[str, Any]:
    try:
        value = response.json()
    except (TypeError, ValueError) as exc:
        raise RuntimeError(f"{label} returned invalid JSON") from exc
    if not isinstance(value, dict):
        raise RuntimeError(f"{label} returned an invalid object")
    return value


async def _type_secret_fields(client: Any, credential_type: str) -> tuple[str, ...]:
    response = await OpenBaoClient(client).request_resource(
        "type-schemas", "list", query={"slug": credential_type}
    )
    body = _response_object(response, label="credential type schema lookup")
    results = body.get("results")
    if not isinstance(results, list):
        return ()
    for item in results:
        if not isinstance(item, dict):
            continue
        if credential_type not in {str(item.get("slug", "")), str(item.get("name", ""))}:
            continue
        fields = item.get("secret_fields")
        if isinstance(fields, list):
            return tuple(str(field) for field in fields if isinstance(field, str) and field)
    return ()


async def _prompt_secrets(client: Any, credential_type: str) -> dict[str, Any]:
    fields = await _type_secret_fields(client, credential_type)
    if fields:
        return {field: typer.prompt(field, hide_input=True) for field in fields}
    raw = typer.prompt("Secret JSON", hide_input=True)
    return cast(
        dict[str, Any],
        _read_bounded_json_stream(io.StringIO(raw), param_hint="hidden prompt"),
    )


def _credential_type_from_response(response: Any) -> str:
    body = _response_object(response, label="credential lookup")
    value = body.get("credential_type")
    if not isinstance(value, str) or not value:
        raise RuntimeError("Credential lookup did not return credential_type")
    return value


@credential_app.command("create")
def create_credential(
    name: str = typer.Option(..., "--name"),
    credential_type: str = typer.Option(..., "--credential-type", "--type-schema"),
    policy: int = typer.Option(..., "--policy", min=1),
    engine: int | None = typer.Option(None, "--engine", min=1),
    path: str | None = typer.Option(None, "--path"),
    username: str | None = typer.Option(None, "--username"),
    description: str | None = typer.Option(None, "--description"),
    generate_ssh_key: bool = typer.Option(False, "--generate-ssh-key"),
    ssh_key_type: str | None = typer.Option(None, "--ssh-key-type"),
    secrets_file: Path | None = typer.Option(None, "--secrets-file"),
    secrets_stdin: bool = typer.Option(False, "--secrets-stdin"),
    confirm: bool = typer.Option(False, "--confirm"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    require_write_confirmation(confirmed=confirm)
    supplied = _load_secret_source(secrets_file, secrets_stdin)

    async def invoke(client: Any) -> Any:
        secret_data = supplied
        if not generate_ssh_key and secret_data is None:
            secret_data = await _prompt_secrets(client, credential_type)
        payload: dict[str, Any] = {
            "name": name,
            "credential_type": credential_type,
            "policy": policy,
            "generate_ssh_key": generate_ssh_key,
        }
        for key, value in {
            "engine": engine,
            "path": path,
            "username": username,
            "description": description,
            "ssh_key_type": ssh_key_type,
            "secret_data": secret_data,
        }.items():
            if value is not None:
                payload[key] = value
        return await OpenBaoClient(client).request_resource(
            "credentials", "create", payload=payload
        )

    response = _run(invoke)
    print_response(response.status, response.text, as_json=as_json)


@credential_app.command("reveal")
def reveal_credential(
    credential_id: int = typer.Argument(..., min=1),
    reason: str = typer.Option(..., "--reason"),
    output_file: Path | None = typer.Option(None, "--output-file"),
    force: bool = typer.Option(False, "--force"),
    show_secret: bool = typer.Option(False, "--show-secret"),
    confirm: bool = typer.Option(False, "--confirm"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    require_write_confirmation(confirmed=confirm)

    async def invoke(client: Any) -> Any:
        return await OpenBaoClient(client).request_action(
            "credential.reveal",
            method="POST",
            path_parameters={"id": credential_id},
            payload={"reason": reason},
        )

    response = _run(invoke)
    _emit_material_response(
        response,
        output_file=output_file,
        force=force,
        show_secret=show_secret,
        as_json=as_json,
    )


def _rotate_or_stage_command(action: str) -> Any:
    def command(
        credential_id: int = typer.Argument(..., min=1),
        secrets_file: Path | None = typer.Option(None, "--secrets-file"),
        secrets_stdin: bool = typer.Option(False, "--secrets-stdin"),
        output_file: Path | None = typer.Option(None, "--output-file"),
        force: bool = typer.Option(False, "--force"),
        show_secret: bool = typer.Option(False, "--show-secret"),
        confirm: bool = typer.Option(False, "--confirm"),
        as_json: bool = typer.Option(False, "--json"),
    ) -> None:
        require_write_confirmation(confirmed=confirm)
        supplied = _load_secret_source(secrets_file, secrets_stdin)

        async def invoke(client: Any) -> Any:
            secret_data = supplied
            if secret_data is None:
                lookup = await OpenBaoClient(client).request_resource(
                    "credentials", "get", object_id=credential_id
                )
                secret_data = await _prompt_secrets(client, _credential_type_from_response(lookup))
            return await OpenBaoClient(client).request_action(
                f"credential.{action}",
                path_parameters={"id": credential_id},
                payload={"secret_data": secret_data},
            )

        response = _run(invoke)
        _emit_material_response(
            response,
            output_file=output_file,
            force=force,
            show_secret=show_secret,
            as_json=as_json,
        )

    return command


credential_app.command("rotate")(_rotate_or_stage_command("rotate"))
credential_app.command("stage")(_rotate_or_stage_command("stage"))


@credential_app.command("promote")
def promote_credential(
    credential_id: int = typer.Argument(..., min=1),
    verified: bool = typer.Option(False, "--verified"),
    note: str | None = typer.Option(None, "--note"),
    output_file: Path | None = typer.Option(None, "--output-file"),
    force: bool = typer.Option(False, "--force"),
    show_secret: bool = typer.Option(False, "--show-secret"),
    confirm: bool = typer.Option(False, "--confirm"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    require_write_confirmation(confirmed=confirm)
    payload: dict[str, Any] = {"verified": verified}
    if note is not None:
        payload["note"] = note

    async def invoke(client: Any) -> Any:
        return await OpenBaoClient(client).request_action(
            "credential.promote",
            path_parameters={"id": credential_id},
            payload=payload,
        )

    response = _run(invoke)
    _emit_material_response(
        response,
        output_file=output_file,
        force=force,
        show_secret=show_secret,
        as_json=as_json,
    )


@credential_app.command("discard")
def discard_credential(
    credential_id: int = typer.Argument(..., min=1),
    confirm_identity: str | None = typer.Option(None, "--confirm-identity"),
    confirm: bool = typer.Option(False, "--confirm", hidden=True),
    output_file: Path | None = typer.Option(None, "--output-file"),
    force: bool = typer.Option(False, "--force"),
    show_secret: bool = typer.Option(False, "--show-secret"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    del confirm
    _require_identity(str(credential_id), confirm_identity)

    async def invoke(client: Any) -> Any:
        return await OpenBaoClient(client).request_action(
            "credential.discard", path_parameters={"id": credential_id}, payload={}
        )

    response = _run(invoke)
    _emit_material_response(
        response,
        output_file=output_file,
        force=force,
        show_secret=show_secret,
        as_json=as_json,
    )


@credential_app.command("versions")
def credential_versions(
    credential_id: int = typer.Argument(..., min=1),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    async def invoke(client: Any) -> Any:
        return await OpenBaoClient(client).request_action(
            "credential.versions", path_parameters={"id": credential_id}
        )

    response = _run(invoke)
    print_response(response.status, response.text, as_json=as_json)


@credential_app.command("assign")
def assign_credential(
    credential_id: int = typer.Option(..., "--credential", min=1),
    object_type: str = typer.Option(..., "--object-type"),
    object_id: int = typer.Option(..., "--object-id", min=1),
    purpose: str | None = typer.Option(None, "--purpose"),
    is_primary: bool = typer.Option(False, "--primary"),
    enabled: bool = typer.Option(True, "--enabled/--disabled"),
    description: str | None = typer.Option(None, "--description"),
    confirm: bool = typer.Option(False, "--confirm"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    require_write_confirmation(confirmed=confirm)
    payload: dict[str, Any] = {
        "credential": credential_id,
        "assigned_object_type": object_type,
        "assigned_object_id": object_id,
        "is_primary": is_primary,
        "enabled": enabled,
    }
    if purpose is not None:
        payload["purpose"] = purpose
    if description is not None:
        payload["description"] = description

    async def invoke(client: Any) -> Any:
        return await OpenBaoClient(client).request_resource(
            "assignments", "create", payload=payload
        )

    response = _run(invoke)
    print_response(response.status, response.text, as_json=as_json)


def _content_type_label(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        app = value.get("app_label") or value.get("app")
        model = value.get("model")
        if app and model:
            return f"{app}.{model}"
    raise RuntimeError("Assignment lookup did not return an object type")


def _assignment_reveal_payload(
    body: dict[str, Any], reason: str, *, host: str | None, port: int | None
) -> dict[str, Any]:
    if (host is None) != (port is None):
        raise typer.BadParameter("Use --host and --port together for a service assignment")
    credential = body.get("credential")
    if not isinstance(credential, dict):
        raise RuntimeError("Assignment lookup did not return a credential")
    version = credential.get("live_kv_version")
    if version is None:
        version = credential.get("kv_version")
    payload = {
        "reason": reason,
        "assignment_revision": str(body.get("last_updated") or ""),
        "object_type": _content_type_label(body.get("assigned_object_type")),
        "object_id": body.get("assigned_object_id"),
        "purpose": body.get("purpose") or "",
        "credential_uuid": credential.get("uuid"),
        "credential_type": credential.get("credential_type"),
        "kv_version": version,
    }
    if host is not None and port is not None:
        payload.update({"host": host, "port": port})
    return payload


@assignments_app.command("reveal")
def reveal_assignment(
    assignment_id: int = typer.Argument(..., min=1),
    reason: str = typer.Option(..., "--reason"),
    host: str | None = typer.Option(None, "--host"),
    port: int | None = typer.Option(None, "--port", min=1, max=65535),
    output_file: Path | None = typer.Option(None, "--output-file"),
    force: bool = typer.Option(False, "--force"),
    show_secret: bool = typer.Option(False, "--show-secret"),
    confirm: bool = typer.Option(False, "--confirm"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    require_write_confirmation(confirmed=confirm)

    async def invoke(client: Any) -> Any:
        api = OpenBaoClient(client)
        lookup = await api.request_resource("assignments", "get", object_id=assignment_id)
        payload = _assignment_reveal_payload(
            _response_object(lookup, label="assignment lookup"), reason, host=host, port=port
        )
        return await api.request_action(
            "assignment.reveal-credential",
            path_parameters={"id": assignment_id},
            payload=payload,
        )

    response = _run(invoke)
    _emit_material_response(
        response,
        output_file=output_file,
        force=force,
        show_secret=show_secret,
        as_json=as_json,
    )


def _register_commands() -> None:
    for spec in openbao_resources():
        leaf = (
            assignments_app
            if spec.key == "assignments"
            else typer.Typer(no_args_is_help=True, help=f"OpenBao {spec.command} records.")
        )
        openbao_app.add_typer(leaf, name=spec.command)
        for action in spec.supported_actions:
            if action == "bulk-delete":
                # Bulk deletes cannot carry a per-object identity confirmation.
                continue
            if action == "delete":
                leaf.command(action)(_destructive_resource_delete(spec.key))
                continue
            if spec.key in _SECRET_WRITE_RESOURCES and action in _SECRET_WRITE_ACTIONS:
                leaf.command(action)(_secret_resource_command(spec.key, action))
                continue
            leaf.command(action)(
                _build_action_command(
                    group="plugins",
                    resource=spec.resource,
                    action=action,
                    client_factory=cast(Callable[[], NetBoxApiClient], _get_openbao_client),
                    index_factory=_index,
                    dry_run_index_factory=_index,
                )
            )
    for spec in openbao_actions():
        actions_app.command(spec.command)(
            _action_command(
                spec.key,
                binary=spec.binary,
                default_method=spec.methods[0],
                material=spec.material,
            )
        )


@snapshot_app.command("download")
def download_snapshot(
    cluster_id: int = typer.Option(..., "--id", min=1),
    output: Path = typer.Option(..., "--output-file", "--output"),
    method: str = typer.Option("GET", "--method"),
    body_json: str | None = typer.Option(None, "--body-json"),
    body_file: Path | None = typer.Option(None, "--body-file"),
    body_stdin: bool = typer.Option(False, "--body-stdin"),
    max_bytes: int = typer.Option(DEFAULT_SNAPSHOT_LIMIT, "--max-bytes", min=1),
    confirm: bool = typer.Option(False, "--confirm"),
    force: bool = typer.Option(False, "--force"),
) -> None:
    selected = method.upper()
    if selected not in {"GET", "POST"}:
        raise typer.BadParameter(
            "Snapshot download method must be GET or POST", param_hint="--method"
        )
    require_write_confirmation(confirmed=confirm)
    payload = _load_material_object(
        body_json=body_json,
        body_file=body_file,
        body_stdin=body_stdin,
    )

    async def invoke(client: Any) -> bytes:
        return await OpenBaoClient(client).download_snapshot(
            cluster_id, method=selected, payload=payload, max_bytes=max_bytes
        )

    data = _run(invoke)
    _write_private(output, data, force=force)
    typer.echo(f"Wrote {len(data)} bytes to {output}")


@snapshot_app.command("upload")
def upload_snapshot(
    cluster_id: int = typer.Option(..., "--id", min=1),
    source: Path = typer.Option(..., "--input"),
    force: bool = typer.Option(False, "--force"),
    reason: str = typer.Option(..., "--reason"),
    confirmation: str = typer.Option(..., "--confirmation"),
    openbao_cluster_id: str = typer.Option(..., "--openbao-cluster-id"),
    configuration_index: int = typer.Option(..., "--raft-index", min=0),
    header: list[str] | None = typer.Option(None, "-H", "--header"),
    max_bytes: int = typer.Option(DEFAULT_SNAPSHOT_LIMIT, "--max-bytes", min=1),
    confirm: bool = typer.Option(False, "--confirm"),
    confirm_identity: str | None = typer.Option(None, "--confirm-identity"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    del confirm
    _require_identity(str(cluster_id), confirm_identity)
    try:
        headers = parse_header_pairs(header or [])
    except ValueError as exc:
        raise typer.BadParameter(str(exc), param_hint="--header") from exc

    async def invoke(client: Any) -> Any:
        return await OpenBaoClient(client).upload_snapshot(
            cluster_id,
            source,
            force=force,
            reason=reason,
            confirmation=confirmation,
            openbao_cluster_id=openbao_cluster_id,
            configuration_index=configuration_index,
            headers=headers or None,
            max_bytes=max_bytes,
        )

    response = _run(invoke)
    print_response(response.status, response.text, as_json=as_json)


openbao_app.add_typer(actions_app, name="actions")
openbao_app.add_typer(snapshot_app, name="snapshot")
openbao_app.add_typer(credential_app, name="credential")
_register_commands()

__all__ = ["openbao_app"]
