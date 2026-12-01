# OpenBao CLI

`nbx openbao` exposes the maintained `netbox-openbao` contract without direct
OpenBao access. `nbx openbao resources` prints the client-free catalog.
Collections use the normal `list`, `get`, `create`, `update`, `patch`, `delete`,
`bulk-update`, and `bulk-patch` commands allowed by the server contract.
`bulk-delete` is not offered, because a bulk delete cannot carry a per-object
identity confirmation; every `delete` requires `--confirm-identity`.

```bash
nbx openbao credentials list -q policy_id=4
chmod 600 credential-secrets.json
nbx openbao credential create --name router --credential-type ssh-keypair \
  --policy 4 --secrets-file credential-secrets.json --confirm
nbx openbao credential reveal 12 --reason "maintenance" \
  --output-file credential-12.json --confirm
nbx openbao credential rotate 12 --secrets-stdin --output-file rotate-result.json --confirm < rotation.json
nbx openbao credential stage 12 --secrets-file rotation.json --output-file stage-result.json --confirm
nbx openbao credential promote 12 --verified --output-file promote-result.json --confirm
nbx openbao credential discard 12 --confirm-identity 12 --output-file discard-result.json
nbx openbao credential versions 12 --json
nbx openbao credential assign --credential 12 --object-type dcim.device \
  --object-id 1 --purpose management --confirm
nbx openbao assignments reveal 7 --reason "approved maintenance" \
  --output-file assignment-7.json --confirm
nbx openbao actions credential-rotate --id 12 \
  --body-file rotation.json --confirm --json
nbx openbao actions cluster-auth-resource --id 3 \
  --path-param mount_path=userpass --path-param resource_key=users \
  --path-param name=alice --method GET
```

Every non-destructive mutation and every material-bearing read requires
`--confirm` before a client is created. Destructive actions require
`--confirm-identity` with the exact object ID or name; `--confirm` and `--yes`
do not satisfy that gate. Repeated
`--query`, `--header`, and `--path-param` options preserve the endpoint's
transport shape. Material action bodies accept only `--body-stdin`, an
owner-private `--body-file`, or a hidden prompt. `--body-json` is rejected.
Owner-private files must be regular files, must not be symlinks, must have mode
`0600` or stricter, and are limited to 1 MiB.

Material responses require `--output-file` by default. The destination is
created without following symlinks and with mode `0600`; an existing file is
refused unless `--force` is supplied. `--show-secret` works only on an
interactive terminal. `--json` without an output file emits redacted status and
byte-count metadata, never the response body. Generic `nbx call`, dynamic
plugin commands, and MCP tools refuse secret-returning actions for every method
and refuse POST/PUT/PATCH requests that can carry write-only fields. Ordinary
collection/detail GET requests remain available. Typed writes for credentials,
auth material, engines, and clusters reject `--body-json`, require
`--body-file` or `--body-stdin`, and redact dry-run previews.

## Agent operation

Agents must never place secret values on the command line. Use standard input,
an owner-private mode-`0600` JSON file, or an interactive hidden prompt. Reveal
operations require a reason and should write to a dedicated mode-`0600` output
file. Agents must not use `--show-secret`, because their stdout is not an
interactive operator terminal.

Snapshot files use dedicated bounded commands:

```bash
nbx openbao snapshot download --id 3 --output-file cluster.snap --max-bytes 536870912 --confirm
nbx openbao snapshot upload --id 3 --input cluster.snap \
  --reason "disaster recovery" --confirmation "RESTORE SNAPSHOT primary" \
  --openbao-cluster-id raft-cluster-a --raft-index 17 --confirm-identity 3
nbx openbao snapshot upload --id 3 --input cluster.snap --force \
  --reason "approved forced recovery" --confirmation "FORCE RESTORE SNAPSHOT primary" \
  --openbao-cluster-id raft-cluster-a --raft-index 17 --confirm-identity 3
```

Download creates the destination atomically with mode `0600` and refuses to
overwrite an existing path unless `--force` is supplied. Upload opens the source without following symlinks,
validates the opened descriptor and its byte bound, and sends the four required
OpenBao restore headers from typed options. Neither operation retries
automatically. A failed mutation may have committed, so inspect authoritative
plugin state before retrying.
