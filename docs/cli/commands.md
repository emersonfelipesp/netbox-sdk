# Commands

All top-level `nbx` commands. Run any command with `--help` for the full option list.

---

## `nbx init`

Interactive setup for the default profile. Prompts for NetBox URL, token key,
token secret, and timeout. Saves to `~/.config/netbox-sdk/config.json`.

Older `~/.config/netbox-cli/config.json` files are still read automatically if a
new NetBox SDK config has not been written yet.

```bash
nbx init
```

Any command that needs a connection will also trigger this prompt automatically if config is missing.

---

## `nbx config`

Display the current default profile configuration.

```bash
nbx config
nbx config --show-token   # reveal token key and secret
```

**Options**

| Flag | Description |
|------|-------------|
| `--show-token` | Include token key and secret in output (plaintext) |

---

## `nbx test`

Test connectivity to your configured NetBox instance (default profile). Also
checks whether a Django model graph build exists for the detected NetBox
version, which is used by `nbx dev django-model`.

```bash
nbx test
nbx test --fetch    # clone and build from GitHub if no matching build found
```

**Options**

| Flag | Description |
|------|-------------|
| `--fetch` / `-f` | If no matching Django model build exists for the detected version, clone it from GitHub and build it automatically |

---

## `nbx groups`

List all OpenAPI app groups available in the bundled schema.

```bash
nbx groups
```

Output is one group name per line: `circuits`, `core`, `dcim`, `extras`, `ipam`, `plugins`, `tenancy`, `users`, `virtualization`, `vpn`, `wireless`.

---

## `nbx resources GROUP`

List all resources within an app group.

```bash
nbx resources dcim
nbx resources ipam
```

---

## `nbx ops GROUP RESOURCE`

Show all HTTP operations (method, path, operation ID) for a specific resource.

```bash
nbx ops dcim devices
nbx ops ipam prefixes
```

Output is a Rich table with columns: **Method**, **Path**, **Operation ID**.

---

## `nbx call METHOD PATH`

Make an explicit HTTP request to any NetBox API path.

```bash
nbx call GET /api/status/
nbx call GET /api/dcim/sites/ --json
nbx call GET /api/dcim/sites/ --markdown
nbx call POST /api/ipam/ip-addresses/ --body-json '{"address":"192.0.2.1/24","status":"active"}' --dry-run
nbx call POST /api/ipam/ip-addresses/ --body-json '{"address":"192.0.2.1/24","status":"active"}' --confirm
nbx call PUT /api/dcim/devices/1/ --body-file ./device.json --confirm
```

**Options**

| Flag | Description |
|------|-------------|
| `-q` / `--query KEY=VALUE` | Query string parameter (repeatable) |
| `-H` / `--header KEY=VALUE` | Request header (repeatable) |
| `--body-json TEXT` | Inline JSON request body |
| `--body-file PATH` | Path to a JSON file to use as request body |
| `--json` | Output raw JSON instead of a Rich table |
| `--yaml` | Output as YAML |
| `--markdown` | Output API responses as table-first Markdown |
| `--dry-run` | Preview a `POST`, `PUT`, `PATCH`, or `DELETE` without constructing a client or sending it |
| `--confirm` | Confirm a `POST`, `PUT`, `PATCH`, or `DELETE` request |

`--json`, `--yaml`, and `--markdown` are mutually exclusive.
`--dry-run` shows the normalized method and path plus the parsed query, headers,
and JSON body locally. Credential-shaped query, header, and body fields are
redacted recursively, including delimiter, camel/acronym, and compact-uppercase
names such as `X-API-Key`, `clientAPIKey`, `XAPIKEY`, and `ssh_private_key`;
explicit empty objects and arrays remain visible as `{}` and `[]` rather than
being confused with an absent body. It is rejected for read methods and cannot
be combined with `--confirm`.
Write methods are refused unless `--confirm` is passed or
`NETBOX_SDK_CONFIRM_WRITE=1` is present in the `nbx` process environment.
Paths containing a literal backslash or percent-encoded path separator (`%2F`
or `%5C`, in any letter case) are rejected before cache access or network
dispatch; pass query values through `-q` instead of embedding them in `PATH`.

---

## `nbx rpc ...`

`netbox-rpc` is an officially supported plugin. `nbx rpc` exposes all nine
REST collections with their exact mutation policy and every custom workflow
action:

```bash
nbx rpc procedures available --target-type dcim.device --json
nbx rpc procedures commands --id 6 --json
nbx rpc intents run --id 2 --assigned-object-type dcim.device --assigned-object-id 42 --params-json '{"service_slug":"nginx"}' --confirm
nbx rpc netbox-plugin-allowlist list --json
nbx rpc executions create --body-json '{"procedure_id":6,"assigned_object_type":"dcim.device","assigned_object_id":42,"params":{}}' --confirm
nbx rpc executions wait --id 100 --timeout 300 --interval 2 --json
nbx rpc executions events --id 100 --json
nbx rpc executions approve --id 100 --reason reviewed --confirm
nbx rpc executions reject --id 100 --reason unsafe --confirm
nbx rpc executions cancel --id 100 --confirm
```

Settings support only list/get/patch; executions support list/get/create plus
workflow actions; execution events are read-only. Other RPC collections expose
standard CRUD plus collection `bulk-update`, `bulk-patch`, and `bulk-delete`.
Every custom POST and bulk write requires the shared confirmation before client
construction. Waiting is bounded and stops on `succeeded`, `failed`,
`cancelled`, `rejected`, or `expired`; `approved` is not terminal. The server
remains authoritative for permissions, JSON Schema admission, target
restrictions, and approval policy.

---

## `nbx proxbox resources`

List the dedicated `netbox-proxbox` catalog as a Rich-colored table or JSON.
The catalog includes command paths, categories, supported actions, API paths,
and read-only status.

```bash
nbx proxbox resources
nbx proxbox resources --json
```

---

## `nbx proxbox ops RESOURCE`

Show HTTP operations for one Proxbox resource. `RESOURCE` can be a catalog key
such as `firewall/rules`, a command path such as
`operations/deletion-requests`, or the plugin resource name.

```bash
nbx proxbox ops firewall/rules
nbx proxbox ops operations/deletion-requests --json
```

---

## `nbx proxbox <family> <resource> ACTION`

Run catalog-backed Proxbox CRUD commands. Writable model resources expose
`list`, `get`, `create`, `update`, `patch`, and `delete`; read-only resources
only register read actions. Write actions support `--dry-run` previews.

```bash
nbx proxbox endpoints proxmox list -q name=pve-prod
nbx proxbox endpoints proxmox create --body-json '{"name":"pve-prod"}' --confirm
nbx proxbox firewall rules patch --id 7 --body-json '{"enabled":false}' --confirm
nbx proxbox operations deletion-requests get --id 12
nbx proxbox firewall rules patch --id 7 --dry-run --body-json '{"enabled":false}'
```

See [Proxbox](proxbox.md) for the resource families and full workflow examples.

---

## `nbx proxbox tui`

Launch the Proxbox-focused Textual request workbench. It uses the same request
editor and response panes as `nbx dev tui`, but starts from the stable Proxbox
catalog and disables live plugin discovery.

```bash
nbx proxbox tui --confirm
nbx proxbox tui --theme dracula --confirm
nbx proxbox tui --theme
```

Launching requires `--confirm` or `NETBOX_SDK_CONFIRM_WRITE=1`. Every POST,
PUT, PATCH, or DELETE inside the workbench then requires a separate confirmation
dialog for that exact request.

---

## `nbx proxbox sync [ENDPOINT]`

Trigger a synchronization job through the `netbox-proxbox` plugin and stream
Server-Sent Events until the job reports completion. `ENDPOINT` is optional; it
can be a Proxmox endpoint primary key or exact endpoint name. Omit it to sync
all configured Proxmox endpoints.

```bash
nbx proxbox sync --confirm
nbx proxbox sync pve-prod -t virtual-machines -t storage --confirm
nbx proxbox sync 12 -t all --job-name nightly-proxbox-sync --confirm
nbx proxbox sync --json --confirm
```

The live view shows the scheduled job, per-phase progress bars, recent stream
events, and an authoritative final summary. After the stream ends, the CLI
fetches `/api/core/jobs/{job_id}/` and merges job errors and error-level log
entries with streamed errors so throttled server-side SSE messages are not lost.
If the SSE stream times out, disconnects, or fails protocol validation after
scheduling, the CLI fetches that job and, when it is still non-terminal, polls
the same `job_id` within the remaining `--timeout` budget. A terminal-success
job remains successful and reports the stream loss as a warning; a failed job
still reports its authoritative errors, while an unconfirmed running job is
identified explicitly so automation does not schedule an unsafe duplicate. If
the authoritative fetch fails, JSON errors retain the known `job_id`; inspect
that existing job before retrying or rescheduling.

**Options**

| Flag | Description |
|------|-------------|
| `-t` / `--type TEXT` | Proxbox sync type slug. Repeat for multiple types. Defaults to `all` |
| `--job-name TEXT` | Optional NetBox job name |
| `--timeout FLOAT` | Maximum seconds for the SSE stream and any recovery polling (default: `7200`) |
| `--json` | Skip the live UI and emit `{job_id,status,ok,errors,warnings,summary}` JSON |
| `--confirm` | Confirm scheduling the live synchronization job |

Valid sync types are: `virtual-machines`, `storage`, `vm-disks`, `vm-backups`,
`vm-snapshots`, `devices`, `network-interfaces`, `vm-interfaces`,
`ip-addresses`, `sdn`, `backup-routines`, `replications`, `task-history`, and
`all`. The `all` type cannot be combined with any other type.

---

## `nbx proxbox sync-types`

Print the sync type slugs accepted by `nbx proxbox sync`.

```bash
nbx proxbox sync-types
```

---

## `nbx graphql QUERY`

Execute a GraphQL query against the NetBox API.

```bash
# Simple query
nbx graphql "{ sites { name } }"

# Query with variables
nbx graphql "query($id: Int!) { device(id: $id) { name } }" --variables '{"id": 1}'

# Query with key=value variables
nbx graphql "query($name: String!) { devices(name: $name) { id } }" --variables name=sw01

# Multiple variables (repeat -v / --variables)
nbx graphql "query($a: Int!, $b: Int!) { __typename }" -v a=1 -v b=2

# Output as JSON
nbx graphql "{ sites { name } }" --json
```

**Options**

| Flag | Description |
|------|-------------|
| `--variables` / `-v TEXT` | GraphQL variables: one JSON object, or repeat for multiple `key=value` pairs |
| `--json` | Output raw JSON instead of formatted table |
| `--yaml` | Output as YAML |

See [GraphQL](graphql.md) for focused examples and guidance.

---

## `nbx graphql tui`

Launch the dedicated interactive GraphQL explorer and query runner.

```bash
nbx graphql tui
nbx graphql tui --theme dracula
nbx graphql tui --theme

nbx demo graphql tui
nbx demo graphql tui --theme dracula
```

This TUI loads GraphQL schema introspection from the current NetBox instance,
lets you browse root fields and their arguments, inserts query/filter/pagination
skeletons into an editor, and executes arbitrary GraphQL queries with optional
JSON variables.

**Options**

| Flag | Description |
|------|-------------|
| `--theme` | List themes (no argument) or launch with a specific theme name |

See [GraphQL](graphql.md) and [GraphQL TUI](../tui/graphql.md) for the full workflow.

---

## `nbx tui`

Launch the main interactive Textual browser.

```bash
nbx tui
nbx tui --theme dracula
nbx tui --theme          # list available themes
```

**Options**

| Flag | Description |
|------|-------------|
| `--theme` | List themes (no argument) or launch with a specific theme name |

See [TUI Guide](../tui/index.md) for the main browser workflow.

---

## `nbx logs`

Print recent structured application logs from the shared log file.

```bash
nbx logs
nbx logs --limit 500     # load up to 500 entries (default: 200)
nbx logs --source
```

**Options**

| Flag | Default | Description |
|------|---------|-------------|
| `--limit` | `200` | Maximum number of log entries to load |
| `--source` | off | Include module/function/line details |

New installs write logs under `~/.config/netbox-sdk/logs/netbox-sdk.log`, with
compatibility reads from older `netbox-cli` log files when present.

For the full-screen Textual log viewer, use `nbx tui logs`.

---

## `nbx dev tui`

Launch the developer request workbench TUI against your default profile.

```bash
nbx dev tui
nbx dev tui --theme dracula
nbx dev tui --theme          # list available themes
```

This view is designed for API exploration and request crafting rather than the standard browse/results workflow.
When you launch the same view through `nbx demo dev tui`, the CLI automatically refreshes expired demo v1 tokens if demo credentials were saved during `nbx demo init`.

**Options**

| Flag | Description |
|------|-------------|
| `--theme` | List themes (no argument) or launch with a specific theme name |

---

## `nbx dev http`

Developer-oriented HTTP helpers for exploring arbitrary API paths and operations.

```bash
nbx dev http paths
nbx dev http ops --path /api/dcim/devices/
nbx dev http get --path /api/status/
nbx dev http patch --path /api/dcim/devices/ --id 7 --body-json '{"status":"active"}' --confirm
```

`post`, `put`, `patch`, and `delete` require `--confirm` or
`NETBOX_SDK_CONFIRM_WRITE=1`; `get`, `paths`, and `ops` do not.

Use `nbx dev http --help` and the subcommand helps for the full option matrix.

---

## `nbx cli tui`

Launch the guided command-builder TUI.

```bash
nbx cli tui
nbx demo cli tui
```

This is useful when you want to explore the command tree visually and execute an
assembled `nbx` command without leaving the terminal.

---

## `nbx dev django-model`

Contributor-oriented helpers for parsing, caching, fetching, and browsing
NetBox's internal Django models.

```bash
nbx dev django-model build
nbx dev django-model fetch --auto
nbx dev django-model tui
```

---

## `nbx docs generate-capture`

Generate the docs-safe command-capture artifacts used by the MkDocs reference pages.
Docgen only targets the demo profile and should never run against production.

```bash
nbx docs generate-capture
```

**Options**

| Flag | Default | Description |
|------|---------|-------------|
| `-o` / `--output` | `docs/generated/nbx-command-capture.md` | Markdown output path |
| `--raw-dir` | `docs/generated/raw/` | Directory for per-command JSON files |
| `--markdown` | on | Append `--markdown` to compatible captures |
| `-j` / `--concurrency` | `4` | Parallel capture worker count |

See [Documentation Generation](../developer/docgen.md) for the full guide.

---

## `nbx docs generate-tui-simulation`

Generate fixture-backed SVG screenshots of the main NetBox TUI browser in
multiple themes and states. The output is used by the website and docs pages
that embed interactive-style TUI previews.

```bash
nbx docs generate-tui-simulation
```

**Options**

| Flag | Default | Description |
|------|---------|-------------|
| `-o` / `--output` | `docs/generated/tui-simulation/main-browser.json` | Manifest JSON destination |
| `--assets-dir` | Parent directory of `--output` | SVG destination directory |

The command writes one manifest JSON file and one SVG file per
`(theme × state)` combination to `docs/generated/tui-simulation/`. The themes
and states rendered are defined in `netbox_cli/tui_simulation.py`. Unlike
`generate-capture`, this command uses fixture data and does not require a live
NetBox instance or demo credentials.

See [Documentation Generation](../developer/docgen.md) for the full pipeline.

## Read-only status module

The SDK ships a dedicated noninteractive CLI surface that avoids the ordinary
`nbx` logging, configuration repair, and discovery initialization:

```bash
python -I -B -m netbox_sdk.readonly_status
python -I -B -m netbox_sdk.readonly_status --profile monitoring
```

Keep both interpreter flags: `-I` isolates Python startup and `-B` prevents
bytecode cache writes. The operation reads only the selected existing profile
from `$XDG_CONFIG_HOME/netbox-sdk/config.json`, or the normal user configuration
location when XDG_CONFIG_HOME is absent. It never falls back to the legacy
configuration directory, another profile, environment credentials, or interactive
login. It does not create or change profiles, caches, logging directories, model
builds, or schemas. Ordinary `nbx` commands retain their existing behavior.

This strict path requires Linux no-follow and no-atime file support. The profile
must belong to the current user, be a private single-link regular file with mode
0400 or 0600, and have a private owner-readable/searchable parent directory
(mode 0500 or 0700). Symbolic links, unsafe ancestors, mixed flat/nested profile
documents, malformed objects, duplicate keys, and nonfinite JSON refuse. A legacy
flat document selects only `default`; nested documents select the exact named
profile. Provision profiles separately through the normal configuration workflow.
The read-only operation never repairs permissions or missing configuration.

The selected profile must already have complete token credentials, an explicit
HTTPS origin, and `ssl_verify: true`. URL, token, and TLS environment overrides
are ignored. The operation makes only GET `/api/status/`, using the SDK transport
with a ten-second deadline, a 64-KiB body limit, identity encoding, verified TLS,
and no redirects, transport reconnect replay, token fallback, or authentication
refresh. Optional telemetry does not run on this path.
Ambiguous repeated Content-Type, Content-Encoding, or Content-Length response
fields refuse before the raw headers are converted to a dictionary.

Successful output is one compact JSON object with `schema`, `ok`, `http_status`,
`tls_verified`, `profile_sha256`, `netbox_version`, `python_version`, and `plugins`.
Missing optional Python/plugin metadata is null. Only bounded version strings
and plugin identifiers are returned; other upstream fields are omitted. These
observations do not certify runtime compatibility or authorize a deployment.
Failures return only `schema`, `ok: false`, and a closed `error` code with exit
status 1. Raw profile, credential, path, origin, upstream body, and exception
contents are never included. `--help` is local and performs no request.
