# netbox-sdk — Project Guide — AGENTS.md Mirror

This file mirrors the sibling `CLAUDE.md` guidance for agents that read `AGENTS.md`. Treat `CLAUDE.md` as the source material; the content below preserves the current guide.

## Source

@CLAUDE.md

---

# netbox-sdk — Project Guide

## Workspace Context

This file lives at `/root/personal-context/nmulticloud-context/netbox-sdk/CLAUDE.md` inside the `personal-context` workspace.
Workspace guidance: `/root/personal-context/CLAUDE.md`.
Per-repo deep-dive: `/root/personal-context/claude-reference/netbox-sdk.md`.
Submodule layout and cross-repo links: `/root/personal-context/claude-reference/dependency-map.md`.

---

## Codebase Index

Current package version: `0.0.14rc1`; supported Python: `>=3.13,<3.15`.

The repository ships four public import surfaces: `netbox_sdk`, `netbox_cli`,
`netbox_tui`, and `netbox_mcp`. The base SDK owns schema/version resolution and
HTTP behavior; CLI, TUI, and MCP consume those contracts without duplicating
them. All four packages ship `py.typed`.

| Path | CLAUDE.md | What's there |
|---|---|---|
| `netbox_sdk/` | [→](netbox_sdk/CLAUDE.md) | Standalone SDK package: client, config, schema, services, cache, shared formatting/logging/output helpers |
| `netbox_tui/` | [→](netbox_tui/CLAUDE.md) | Textual TUI package: apps, chrome, widgets, navigation, state, TCSS, theme registry |
| `netbox_tui/themes/` | [→](netbox_tui/themes/CLAUDE.md) | JSON theme files auto-discovered by the TUI |
| `netbox_cli/` | [→](netbox_cli/CLAUDE.md) | Typer CLI package: root app, runtime, dynamic commands, demo/dev/docgen wiring |
| `netbox_mcp/` | [→](netbox_mcp/CLAUDE.md) | Optional schema-driven MCP package: validated tools, stdio/HTTP transports, auth, mutation gate |
| `netbox_cli/reference/` | [→](netbox_cli/reference/CLAUDE.md) | Bundled CLI-local OpenAPI reference copy (schema driving dynamic commands) |
| `netbox_sdk/reference/` | [→](netbox_sdk/reference/CLAUDE.md) | Bundled SDK OpenAPI assets for supported NetBox release lines |
| `tests/` | [→](tests/CLAUDE.md) | pytest suite |
| `docs/` | [→](docs/CLAUDE.md) | MkDocs sources |
| `.github/` | [→](.github/CLAUDE.md) | GitHub Actions workflows |
| `reference/` | [→](reference/CLAUDE.md) | Design, Textual, and prior-art client references |
| `reference/PYNETBOX.md` | n/a | Maintainer reference for `pynetbox` architecture and prior-art client behavior |

## Architecture In One Page

```
netbox_sdk/   standalone runtime-independent API layer
    ├── branching.py
    ├── config.py
    ├── client.py
    ├── decorators.py
    ├── exceptions.py
    ├── proxbox.py
    ├── plugins.py
    ├── rpc.py
    ├── openbao.py
    ├── proxbox_jobs.py
    ├── proxbox_sync.py
    ├── http_cache.py
    ├── http_ssl.py
    ├── telemetry.py
    ├── mock_main.py
    ├── schema.py
    ├── schema_resolution.py
    ├── services.py
    ├── plugin_discovery.py
    ├── plugin_bridge.py
    ├── formatting.py
    ├── logging_runtime.py
    ├── output_safety.py
    ├── trace_ascii.py
    ├── demo_auth.py
    ├── facade.py
    ├── typed_api.py
    ├── typed_runtime.py
    ├── versioning.py
    ├── mock/
    ├── models/
    ├── typed_versions/
    ├── django_models/
    └── reference/openapi/

netbox_tui/   optional Textual layer
    ├── app.py / dev_app.py / cli_tui.py / logs_app.py / django_model_app.py / graphql_app.py / proxbox_app.py
    ├── branch_screen.py / filter_overlay.py / login_modal.py / ssl_verify_support.py
    ├── chrome.py / widgets.py / navigation.py / nav_blueprint.py / panels.py / state.py
    ├── cli_completions.py / dev_rendering.py / lifecycle.py / logo_render.py
    ├── theme_registry.py
    ├── *.tcss
    └── themes/*.json

netbox_cli/   optional Typer layer
    ├── __init__.py   root app + entrypoint
    ├── branching.py  NetBox Branching commands
    ├── decorators.py reusable Typer decorator factories
    ├── runtime.py    config/index/client factories
    ├── dynamic.py    OpenAPI command registration/execution
    ├── proxbox.py    netbox-proxbox catalog, CRUD, TUI, and sync commands
    ├── rpc.py        netbox-rpc catalog, CRUD, custom actions, events, and bounded wait
    ├── openbao.py    netbox-openbao collections, actions, and bounded snapshot transport
    ├── proxbox_jobs.py  nbx proxbox jobs — bounded, filtered sync-job retrieval (read-only)
    ├── support.py    shared CLI rendering/error helpers
    ├── demo.py       demo profile command tree
    ├── dev.py        dev command tree
    ├── django_model.py
    ├── markdown_output.py
    └── docgen*/ docgen/

netbox_mcp/   optional Model Context Protocol layer
    ├── __init__.py   entrypoint + transport selection
    ├── app.py        explicit FastMCP tool registration
    ├── models.py     strict tool argument schemas
    └── service.py    SDK-backed dispatch + mutation gate
```

Data flow:
1. `netbox_sdk` owns API behavior, the release-line registry, schema resolution,
   and shared data transformation.
2. `netbox_cli` imports `netbox_sdk` and lazy-loads `netbox_tui` where needed.
3. `netbox_tui` imports `netbox_sdk` directly and only reaches into `netbox_cli` for CLI app/runtime callbacks where required.
4. `netbox_mcp` imports only `netbox_sdk`; it shares introspection and request
   resolution contracts with the CLI without importing the CLI package.

## Contributor Workflow

Initial setup:

```bash
uv sync --dev --extra cli --extra tui --extra demo --extra mcp
uv run pre-commit install --hook-type pre-commit --hook-type pre-push
```

Day-to-day:

```bash
uv run pre-commit run --all-files
uv run pytest
uv run pytest -m suite_sdk
uv run pytest -m suite_cli
uv run pytest -m suite_tui
uv run pytest -m suite_mcp
```

### Refreshing the Django model-build archive

The weekly `.github/workflows/django-model-builds.yml` workflow is read-only. It
builds portable graphs for the latest three NetBox releases and retains them as
a 14-day artifact; it never updates `django_models_builds/` or GitHub `main`.
Archive updates must enter through a reviewed Gitea pull request.

Download a selected workflow artifact into `.tmp/`, then run the local refresh
command against that directory:

```bash
gh run download <run-id> --dir .tmp/django-model-builds/<run-id>
uv run --locked python scripts/refresh_django_model_builds.py \
  --artifact-dir .tmp/django-model-builds/<run-id>
```

The refresh command performs no downloads. It normalizes the artifact into
`django_models_builds/`, rejects any absolute recorded path that cannot be made
relative to the NetBox checkout root, regenerates the bundled catalog, and
prints the exact `git status` for review. To build from an existing
local NetBox checkout instead, use:

```bash
uv run --locked python scripts/refresh_django_model_builds.py \
  --netbox-checkout /path/to/netbox --tag v4.7.6
```

A local-tag build is accepted only when `HEAD` resolves to the requested tag
commit and `git status --porcelain --untracked-files=all` is empty. This prevents
modified tracked files or untracked files from being archived under an official
release name.

The bundled catalog retains every previously packaged exact patch build.
`catalog.load_build("v4.6.3")` loads that exact artifact, while release-line
matching for `4.6` selects the newest numeric patch available in that line. The
manifest records line defaults in `builds` and the complete packaged inventory
in `exact_builds`. `scripts/build_model_catalog.py` is additive by default;
`--prune` is reserved for an explicit compatibility decision to remove older
exact builds.

Review the resulting archive and catalog changes, then open a Gitea pull
request. The offline suite fails with an actionable message when the archive
does not contain the SDK's newest stable release line.

If you need a minimal install boundary check:

```bash
pip install -e .
pip install -e '.[cli]'
pip install -e '.[tui]'
pip install -e '.[mcp]'
pip install -e '.[all]'
```

## CLI Dynamic Command Surface

The CLI exposes NetBox API resources through `nbx <group> <resource> <action>`. Static command registration is network-free and defaults to the bundled NetBox 4.7 GA schema; command execution, discovery helpers, and TUI launch use `_get_runtime_index()` as a thin adapter over `netbox_sdk.schema_resolution` to honor `--netbox-version` / `NETBOX_SDK_NETBOX_VERSION` or detect the configured instance release line. Configured-profile detection and live-schema failures fail closed instead of substituting the default contract; client-free dry runs use their explicit/static registration index.

| Action | HTTP | Path | Notes |
|---|---|---|---|
| `list` | GET | list path | Supports `--all` for auto-pagination |
| `get` | GET | detail path | Requires `--id` |
| `create` | POST | list path | |
| `update` | PUT | detail path | Requires `--id` |
| `patch` | PATCH | detail path | Requires `--id` |
| `delete` | DELETE | detail path | Requires `--id` |
| `bulk-update` | PUT | list path | Array body; no `--id` |
| `bulk-patch` | PATCH | list path | Array body; no `--id` |
| `bulk-delete` | DELETE | list path | Array body; no `--id` |
| `filters` | — | local only | Prints available filter parameters from schema |

Every dynamic action that resolves to `POST`, `PUT`, `PATCH`, or `DELETE`
(including a raw HTTP-method action spelling), write-method `nbx call` and
`nbx dev http` requests, every mutating `nbx branching`/`nbx branch` verb,
and Proxbox CRUD/sync scheduling or TUI launch require `--confirm` or
`NETBOX_SDK_CONFIRM_WRITE=1`. Dry-run previews do not require confirmation;
the shared dev/Proxbox request workbench also presents a separate confirmation
dialog before every POST, PUT, PATCH, or DELETE dispatch.

**Auto-pagination** (`--all` / `--max-records`): When `--all` is passed for a `list` action, `list_all_pages` in `netbox_sdk/services.py` follows the `next` URL chain and returns a single synthesised response. It raises `PaginationError` on malformed result arrays, repeated page targets, or a page that supplies another link without adding records. `--max-records N` (default 10 000) remains the hard ceiling on accumulated records.

**Query/header forwarding**: `parse_key_value_pairs()` preserves repeated query keys as list values so filters like `tag=a&tag=b` survive through `aiohttp`. Dynamic commands, `nbx call`, and `nbx dev http` accept `-H` / `--header` in either `Header=Value` or `Header: Value` form for ETag/conditional request workflows.

**Guarded raw-call preview**: write-method `nbx call` requests accept a
client-free `--dry-run` that renders the normalized method, path, parsed query,
headers, and JSON body before the existing confirmation gate permits live
execution; credential-shaped fields, including compound API/private-key names,
are redacted recursively, while explicit empty JSON objects and arrays remain
distinct from an absent body. Read methods reject `--dry-run`, and `--dry-run`
cannot be combined with `--confirm`. Literal backslashes and percent-encoded
path separators fail before preview or dispatch.

**Bulk routing**: `bulk-update`, `bulk-patch`, and `bulk-delete` always target the list path, never the detail path. The `--id` option is silently ignored for bulk actions.

**Filter discovery**: `filters` is a synthetic local action that calls `SchemaIndex.filter_params()` and prints the available query parameters without making an HTTP request.

**Plugin auto-discovery** (`netbox_sdk/plugin_discovery.py`): when `dynamic.py` is asked to act on a `group/resource` pair that is absent from the bundled schema (`index.resource_paths(group, resource) is None`), it lazily calls `enrich_schema_index_with_runtime_resources(index, client)`. That function does a BFS walk starting at `GET /api/plugins/` and follows every URL found in API root responses, collecting collection and detail path pairs into the live `SchemaIndex`. Any installed NetBox plugin that exposes a `NetBoxRouter` root is therefore automatically reachable via `nbx plugins <plugin> <resource> <action>` — no CLI rebuild or SDK configuration required.

Plugin auto-discovery also runs unconditionally in `runtime.py::_get_enriched_index()`, which is used when the CLI needs a fully populated index without a prior resource-miss trigger.

**What a plugin needs to be auto-discovered:**
1. Register a `NetBoxRouter` with `APIRootView` in its `api/urls.py`.
2. Return a JSON dict of collection URLs from `GET /api/plugins/<plugin>/`.
3. Each collection URL must serve a paginated `{"count": …, "results": […]}` response.

Sub-namespaced endpoints (e.g. `endpoints/proxmox/`, `endpoints/pbs/`) are discovered through the same BFS as long as the plugin root links to the sub-namespace root, which `NetBoxRouter` includes automatically. `netbox-proxbox` satisfies all three requirements across all 29 of its ViewSets.

## Official Plugin and RPC Contract

`netbox_sdk.plugins` is the immutable registry of first-class integrations. It
contains exactly `netbox-openbao`, `netbox-rpc`, and `netbox-proxbox`. Do not add a plugin merely
because generic discovery can enumerate its standard REST resources: official
support means the repository maintains workflow semantics, dedicated SDK/CLI
surfaces, documentation, and fixed contract tests. Unknown plugins continue to
use runtime discovery when their standard REST API is sufficient.

## OpenBao Contract

`netbox_sdk.openbao` and `netbox_cli.openbao` are the maintained
`netbox-openbao` boundary pinned to plugin develop commit `43a9a42`. The fixed
inventory contains twelve router collections and every custom action. Keep the
independent route oracle exact and duplicate-free. Material request bodies may
come only from standard input, an owner-private bounded file, or a hidden
prompt; material responses default to an exclusive mode-`0600` file. Generic
raw CLI, dynamic CLI, and MCP paths must refuse material-response routes for all
methods and secret-bearing POST/PUT/PATCH routes, while ordinary GET records
remain available and cacheable. Typed secret writes require private file or
standard-input bodies and redact previews. Destructive OpenBao
operations require an exact typed identity; ordinary write confirmation is not
sufficient. HTTP `404` and `405` capability failures must identify the missing
action and must never fall back to another route or method.

`netbox_sdk.rpc` is the maintained `netbox-rpc` boundary. Its nine collection
specifications are the source of truth for list/detail methods and generated
CLI actions, including complete standard CRUD and bulk writes for both
`linux-service-allowlist` and `netbox-plugin-allowlist`. Custom endpoints that
OpenAPI discovery cannot infer are explicit
`RPCClient` methods: procedure availability, procedure command GET/POST, intent
run, execution cancel/approve/reject, execution events, and bounded execution
polling. Keep `tests/test_rpc_support.py` and `tests/test_rpc_cli.py` as fixed
oracles: every collection has an exact action set; the fixed route oracle must
fail when any collection is omitted; procedures, intents, and
every other mutable collection must exercise exact collection/detail CRUD and
bulk transports with fixed expectations; and every custom CLI command must
assert its exact HTTP method, path, query, and payload. Collection `create`
accepts both an object and an array and therefore owns bulk creation; do not add
a divergent `bulk-create` transport. Mutations must
confirm before constructing a client; dry-run output must remain client-free
and recursively redacted. Polling accepts only finite positive bounds and
treats `succeeded`, `failed`, `cancelled`, `rejected`, and `expired` as terminal;
`approved` remains nonterminal, and every state poll bypasses response caching.
Semantic paginated reads forward repeated query keys without permitting query
parameters on their POST forms. Update both bilingual RPC guides whenever this
contract changes.

## Proxbox Surface

`netbox_sdk.proxbox` owns the stable catalog for the dedicated Proxbox command
surface. It registers Proxbox plugin resources into a `SchemaIndex` without a
live schema probe, marks read-only plugin resources as read-only, and feeds the
generated `nbx proxbox <family> <resource> <action>` commands plus the
Proxbox-only TUI.

`netbox_sdk.client.NetBoxApiClient.stream_sse()` is the transport-only primitive
for long-running Server-Sent Event streams. It bypasses HTTP cache and token
retry logic, keeps the aiohttp response context open while yielding raw SSE
blocks, and is intentionally generic. It does **not** follow redirects
(`allow_redirects=False`) and raises `RequestError` on any `>=400`, any `3xx`, or
any success whose `Content-Type` is not `text/event-stream`, so a non-SSE body
(login/redirect/interstitial) can never be silently parsed as an empty stream.

`netbox_sdk.proxbox_sync.ProxboxSyncClient` owns the netbox-proxbox contract:
scheduling `POST /api/plugins/proxbox/sync/schedule/`, resolving Proxmox
endpoint names through `/api/plugins/proxbox/endpoints/proxmox/`, parsing SSE
blocks into `SseFrame`, streaming `/plugins/proxbox/jobs/{job_id}/stream/`, and
fetching `/api/core/jobs/{job_id}/` after the stream for authoritative status
and error log entries. `ProxboxSyncError` preserves a known scheduled `job_id`
when that authoritative fetch fails so automation can inspect the existing job
instead of blindly scheduling a duplicate.

`netbox_sdk.proxbox_jobs` owns the read side of the same contract. netbox-proxbox
has no job model: a sync is a core `core.Job` row whose `data` carries a
`proxbox_sync` block, and `/api/core/jobs/` cannot filter on `data`. The module
therefore mirrors the plugin's `is_proxbox_sync_job` predicate and runs a
**bounded** scan — server-side filters pushed down, Proxbox predicate and
parameter filters applied locally. Two rules are load-bearing and must not be
relaxed. `ProxboxJobFilters.server_query()` may emit only names in
`SERVER_PARAM_WHITELIST`, because NetBox *silently ignores* an unknown query
parameter: a misspelled filter does not fail, it returns every job in the
instance. And every listing carries `scanned` / `matched` / `truncated` /
`window`, so a scan that stopped at `--limit` or `--max-scan` can never be
mistaken for an exhaustive one. Three behaviours in that module are counter-intuitive on purpose and must not be
"optimised" back. `--errored` and `--user` are evaluated client-side: pushing the
failure statuses down would discard a run that finished `completed` while
recording a stage error — the row an operator is looking for — and the core
`user` filter is typed as an integer on NetBox 4.5 but as a username on 4.6+, so
only a local comparison is correct on every supported line. And a scope list
that cannot be parsed is `INVALID`, not empty: an unreadable endpoint list is
not "all endpoints", so a scoped query skips that row instead of matching it.

`netbox_cli.proxbox_jobs` owns the matching Rich
and Typer surface (`nbx proxbox jobs list|get|statuses`), including the default
30-day window and the scan footer; it is read-only and takes no `--confirm`.

`netbox_cli.proxbox` owns all Rich/Typer behavior for `nbx proxbox resources`,
`ops`, generated CRUD commands, the confirmation-gated Proxbox TUI launcher,
`sync`, and `sync-types`. Keep Rich rendering out of the SDK; final CLI sync results must
merge streamed errors with post-stream Job `error` and error-level `log_entries`
because server-side SSE throttling can drop granular errors. After a stream
failure, the fetched job status is authoritative: poll the same job within the
remaining timeout when necessary, keep terminal success successful, and report
the transport loss as a warning rather than a job error.

## Core Rules

- SDK code in `netbox_sdk/` must not import `netbox_cli` or `netbox_tui`.
- CLI code in `netbox_cli/` must lazy-import TUI entrypoints so `import netbox_cli` works without `textual`.
- TUI code in `netbox_tui/` may depend on `netbox_sdk` and `textual`, not on old `netbox_cli/ui` paths.
- MCP code in `netbox_mcp/` may depend on `netbox_sdk` and `mcp`, never on `netbox_cli` or `netbox_tui`.
- Use absolute imports only: `netbox_sdk.*`, `netbox_tui.*`, `netbox_cli.*`, `netbox_mcp.*`.
- Never use pynetbox or direct NetBox model access. Use `aiohttp` via `netbox_sdk.client`.
- Semantic plugin discovery and dispatch must use `NetBoxApiClient.request_bounded()` so contracts are current, uncached, non-redirecting, and body-bounded; never authorize a plugin tool from the ordinary stale-if-error cache.
- Every transport read is bounded. Ordinary `request()` bodies are capped by `Config.max_response_bytes` (default 64 MiB, env `NETBOX_MAX_RESPONSE_BYTES` for the default profile) and raise `ResponseSizeLimitError` past it; `request_bounded()` overrides the cap per call. `stream_sse()` caps a single pending event at `Config.max_sse_block_bytes` (default 1 MiB). `Config.timeout` rejects zero, negative, and non-finite values (they would disable the `aiohttp` deadline) and falls back to the default with a logged warning. `list_all_pages()` stops requesting once `max_records` is reached and reports `count == len(results)`. Never add a code path that reads `response.text()`/`read()` without a bound.
- Filesystem-cache invalidation failures (lock timeouts and other `OSError`s alike) are a per-path bypass state: reads must not trust or populate existing entries until a failed invalidation has been completed, and portable stale-lock reclamation must preserve exclusive ownership across racing reclaimers. A cache entry proven stale by a generation mismatch (the 304-concurrent-write race) must not be resurrected by a later stale-if-error fallback in the same request if the follow-up refetch itself fails. A corrupted per-path index recovers into the same per-path bypass state, not a trustable generation `0`: `_load_index_state_or_purge()` marks the path unavailable on corruption, and `_purge_all_entries()` publishes digest-keyed markers for every secondary corrupted index it discovers, so `load()`/`save()`/`refresh()`/`path_generation()` never let a stale captured `expected_generation=0` match a freshly reset index's `0`. On POSIX, `_locked_index()`'s `fcntl` branch polls `flock(LOCK_EX | LOCK_NB)` on the same bounded timeout `_portable_lock` uses (never a blocking `flock(LOCK_EX)`), retrying only `EAGAIN`/`EACCES`; `NetBoxApiClient` runs every synchronous cache-store operation through `asyncio.to_thread()` so the required wait-then-succeed locking semantics do not stall its event loop.
- Within the `netbox_sdk` package, the SDK API itself exposes three layers: raw `NetBoxApiClient`, async facade `api()`, and versioned typed client `typed_api()`. These are distinct from the repository's four public import packages.
- The synchronous `api()` facade performs no network access while it is being
  constructed. Without an explicit `schema=`, it starts with the newest stable
  bundled contract (currently 4.7), then detects and installs the connected
  release before the first schema-dependent request; detection failures
  propagate. Callers may use `await async_api(...)` for eager detection and
  runtime-resource discovery, or pass `build_schema_index(version="4.x")` to
  pin the contract. Strict-filter validation runs after deferred detection and
  must never imply that NetBox rejected a request prevented by the local schema.
- OpenTelemetry request tracing is opt-in and lives in `netbox_sdk.telemetry`; keep
  all `opentelemetry.*` imports lazy/guarded so base `import netbox_sdk` works
  without the `otel` extra.
- `netbox_sdk.versioning` is the single release-line registry, and
  `netbox_sdk.schema_resolution` is the single bundled/live resolution policy
  used by SDK, CLI, TUI, and MCP. Bundled typed and OpenAPI support currently
  targets stable NetBox release lines `4.7`, `4.6`, `4.5`, `4.4`, and `4.3`; the
  default is 4.7. `4.7` is bundled from the official upstream `v4.7.6`
  release and registered with `status="stable"`. Live CI exercises `v4.7.6`, `v4.7.0`,
  `v4.6.6`, `v4.6.3`, `v4.6.2`, and `v4.5.10`. The **bundled release-line matrix**
  still
  runs one CI job per registered line against the bundled schema.
- Never hardcode colors in TCSS. Use theme variables and JSON theme definitions.
- Consult [`reference/PYNETBOX.md`](reference/PYNETBOX.md) when evaluating prior-art NetBox client patterns or interoperability expectations.

## TUI Design Rules

- Consult `reference/design/NETBOX-DARK-PATTERNS.md` first, then `reference/design/TOAD-DESIGN-GUIDE.md`.
- Theme changes must propagate through nested Textual internals, not only parent widgets.
- Keep visual state in TCSS classes, not Python conditionals.

## Continuous Integration

`.gitea/workflows/ci.yml` is the secret-free Gitea-first review gate. It runs
the complete locked offline environment on the isolated
`ci-untrusted-python312` label: workflow policy, ty, Pyright, all-files
pre-commit, the full mocked suite, SDK/CLI/TUI/MCP security regressions, strict
documentation, lifecycle/package evidence, distribution metadata, and an
installed-wheel smoke check. Pull-request jobs have read-only repository
permissions and must never receive credentials, publish, deploy, push, or
contact a live NetBox service.

Each setup-uv job must use a distinct supported `cache-local-path` that includes
the run ID, run attempt and job identity. Concurrent jobs must not prune another
job's mutable cache after its offline build tools are primed. Keep normal action
cache pruning, automatic test workers and the exact offline wheel test unchanged.

Checkout depth follows what each job reads. The `static` job reads only the
working tree, so it keeps the checkout action's single-commit default; a step
that needs history (`git describe`, a merge-base diff, a tag lookup) must
restore `fetch-depth: 0` for that job. `full-tests` keeps `fetch-depth: 0`
because the provenance tests resolve the published tag and the recorded source
commit. `tests/test_docs_alignment.py` pins both rules.

The Gitea workflow supplements rather than replaces GitHub's Python 3.13–3.14
and live-NetBox matrices. A workflow file alone is not a merge gate: require an
eligible runner, terminal successful contexts, protected-branch requirements,
and a PR branch current with its base. Gitea evaluates `refs/pull/<N>/head`, not
a synthetic merge commit; a queued job with `runner_id: 0` is missing evidence,
not a pass.

`.gitea/workflows/publish-package.yml` is the private package-registry release
path. It accepts only canonical `vX.Y.ZrcN`, `vX.Y.Z`, and `vX.Y.Z.postN` tag
pushes; manual dispatch is forbidden. Every tag must point at the exact
explicitly fetched canonical `main` commit, and final and post tags must also
be annotated; ancestry alone would let an older commit that still declares the
version publish a stale tree. Every accepted
release builds twice without
credentials on a disposable `ci-untrusted-python312` job, canonicalizes archive
metadata from the validated commit epoch, and must produce byte-identical
wheel/sdist pairs. A separate disposable, credential-free job on `release-builder`
clones canonical source into `$SOURCE_ROOT` rather than checking out
`github.workspace`, performs all Git/archive/metadata parsing, independently
canonicalizes private copies, requires byte equality with the untouched incoming
artifacts, and emits a private exact seal. Every `python -m scripts.gitea_release`
invocation in that job must `cd "$SOURCE_ROOT"` before the first import because
the Gitea host workspace is not a source tree. A third disposable job on `release-publisher` anonymously fetches the exact tag and binds its helper at
`${{ github.sha }}`, rejects any verify-job source-SHA mismatch, changes to that
exact tool root, independently rebuilds twice with locked tools, compares both
deterministic distributions with the sealed pair, recomputes the trusted
seal-manifest SHA-256 carried through job outputs, and only then re-hashes the two files,
and performs bounded registry/Twine operations. Its built-in token remains
package-read-only; only its final step receives the repository-scoped
`PACKAGE_WRITE_TOKEN` secret. The publish helper is given the public HTTPS origin
`https://git.nmulti.cloud`; the Gitea runner's `github.server_url` is an internal
HTTP address and is not a credential-free HTTPS origin. GitHub Actions remains the sole TestPyPI and PyPI
publisher. Private-registry versions are immutable: any version observed before
upload is a terminal collision, including an already exact version. The
post-upload read must match the sealed package version, filenames, sizes, and
SHA-256 digests. There is no historical-import or backfill path; the unpublished
`0.0.13` final is superseded by `0.0.14`.

## Verification Before Done

- Run `uv run pre-commit run --all-files`.
- Run `uv run pyright netbox_sdk netbox_cli netbox_tui netbox_mcp` alongside
  `ty check`. Both gates must pass. All four packages ship `py.typed` PEP 561
  markers.
- Run the package-specific marker suite for the package(s) you changed.
- Run `uv run pytest` when shared files or release/main validation paths are involved.
- For packaging changes, verify extras and import boundaries.

## Release Process

### Merging `main` into version branches (e.g. `v0.0.7.post1`)

When updating a release or topic branch from `main`, **`main` has priority on merge conflicts**: resolve by keeping the `main` side. With `git merge origin/main` checked out on the release branch, that is **`git checkout --theirs -- <path>`** (then review and `git add`). Re-port any branch-only work onto the post-merge tree if still needed.

- Use the Git tag as `vX.Y.Z` (including post-releases such as `v0.0.7.post1` when applicable).
- Use the GitHub release title as `netbox-sdk vX.Y.Z`.
- Do not mix bare tags and package-prefixed titles across releases.
- Example: tag `v0.0.7.post1`, title `netbox-sdk v0.0.7.post1`.
- The release workflow validates against **canonical Gitea main and the immutable `v0.0.10` tag**, falling back to the **GitHub mirror** when canonical Gitea is unreachable. That fallback exists because `git.nmulti.cloud` sits behind a source-IP allowlist (`geo $nms_allowed`, default-deny) and GitHub-hosted runners are public-IP, so the canonical fetch returns 403 there. The immutable tag check is **unaffected**: `IMMUTABLE_TAG_OBJECT`/`IMMUTABLE_TAG_COMMIT` are pinned content-addressed SHAs verified whichever source served the fetch, so a tampered mirror still fails. What the fallback does relax is *main-ancestry* provenance, which then rests on the mirror rather than on canonical Gitea — accepted deliberately so public releases can ship without opening the allowlist.
- When bumping the source candidate, update **`docs/snippets/package-version.txt`**, **`mkdocs.yml`** → **`extra.package_version`**, **`metadata.json`** → **`release`**, **`llms.txt`** → **Current project version**, and the release-tag examples in **`README.md`**, then run **`uv lock`**. Keep normal-index pins (`pip-pinned-*.txt`, `uv-pinned-cli.txt`, and the README pinned install) aligned separately with **`docs/snippets/published-package-version.txt`**; advance that final-release value only after the package is verified on the default PyPI index. **`tests/test_docs_alignment.py`** guards both contracts.
- Generate **`metadata.json`** with `scripts/build_metadata.py`. The authoritative provenance field is `source.content_id`: a SHA-256 digest over the UTF-8 bytes of the sorted `git ls-tree -r --full-tree` lines for the candidate tree, with only the root `metadata.json` entry removed. Excluding `metadata.json` prevents the digest from containing itself; nested files named `metadata.json` remain covered, while empty subtrees do not appear in recursive `ls-tree` output and therefore do not affect the identity. Generation stages the current checkout in a temporary index and object database, so it does not modify the real index and the digest matches the eventual committed tree when all generated files are committed together. The exact schema rejects missing and unknown fields, pins `source.repo` to the trusted canonical repository identity, derives `python` and `netbox` from the same project sources used by generation, and requires `generated_at` to be a valid RFC 3339 UTC timestamp. `source.version` must match `project.version`. `source.commit` remains a full informational SHA and may identify the reviewed topic or canonical-main squash SHA; during generation and verification, an available object must be a commit with the same project version and content identity as the exact candidate tree, but an unavailable object does not invalidate the content identity. Content equality authenticates the tree, not the repository origin; an external trusted fetch or equivalent canonical-source binding must authenticate the origin. `scripts/build_metadata.py --verify` validates committed metadata against `HEAD`.
- The immutable `v0.0.10` annotated tag object must remain **`e104bdd554ac2becf7abd38b238d8fb5509651f4`** and peel to commit **`3bcc86481f60f0f2d6fb1913c42d1561f5d5b77e`**. If it is on a divergent lineage, integrate that exact commit through a reviewed merge with exactly two parents and the published commit as the second parent. The final Gitea integration must preserve that merge commit (merge-commit or fast-forward of the already-two-parent commit); squash, rebase, and octopus merges are forbidden. Before any release, fetch Gitea's tag into an isolated validation ref, verify the exact tag object and commit are present there, and require the release commit to be an ancestor of explicitly fetched canonical Gitea `main`. Never move the tag, discard its unique commits, force-push a default branch, or rebase published history.
- Credentialed release workflows must pin every action to a reviewed full commit SHA. Build and publish with only the `publish` dependency group locked in `uv.lock`; validate and capture exactly one correctly identified wheel plus one sdist before any network-installed smoke dependency runs; smoke only a downstream artifact copy; and upload only fresh directories populated by the artifact validator. Immediately re-fetch/revalidate canonical Gitea plus the exact TestPyPI filename/hash set, then stage only verified-missing PyPI files so partial uploads resume without `--skip-existing`; revalidate the approved filename/digest manifest in the Twine step and require a bounded final exact-set/hash check on PyPI. The serialized mirror confirms the latest canonical tip and pushes that exact commit to GitHub without generating metadata or creating a mirror-only commit. Canonical fetch and GitHub push credentials remain confined to separate steps. The GitHub push step runs the bounded `scripts/mirror_github.py` helper from that exact detached canonical commit. The one-time GitHub rewrite is authorized only when the observed tip equals the reviewed historical mirror-only commit `d0b46101d3d91d6755b6a419e9095577b66a443d`, using a force-with-lease fixed to that SHA. Every other update requires the observed GitHub tip to be an ancestor of the canonical commit and uses an exact force-with-lease fixed to the tip inspected by that ancestry check. A rejected push aborts without refreshing the observed tip or retrying, so concurrent rewinds and other concurrent writes are never overwritten. The read-only metadata workflow uses the shared `scripts/build_metadata.py --verify` implementation, and regular GitHub workflows no longer skip metadata changes.
- The private-registry publisher builds twice from independent source worktrees, canonicalizes wheel/sdist archive metadata from the validated source-commit epoch, and requires byte equality. All Git/archive/core-metadata/README validation happens in a separate credential-free job that clones into `$SOURCE_ROOT` (no `actions/checkout`) and emits only a private exact seal; that job must `cd "$SOURCE_ROOT"` before the first `python -m scripts.gitea_release` because `github.workspace` is not a source tree. Trusted jobs fetch the public canonical source anonymously at exact refs, and the package-write job binds its trusted helper to the immutable event SHA before exposing the repository `PACKAGE_WRITE_TOKEN` secret only to the final timeout-bounded seal-rehash/registry/Twine step, with `--server-url https://git.nmulti.cloud` rather than `${{ github.server_url }}` (the runner origin is internal HTTP). It accepts only an absent version or the exact two-file set with matching bytes and repository association. Partial, extra, mismatched, redirected, oversized, timed-out, or wrongly associated states fail closed; ambiguous upload/link responses recover only after an independent exact-state GET.
- Private Gitea artifact handoffs pin the maintained Node 20 backports `actions/upload-artifact` v3.2.2-node20 and `actions/download-artifact` v3.1.0-node20 by full SHA. This Gitea Actions runtime rejects v4+ because its artifact service is not implemented; `.gitea/workflows/artifact-v3-compatibility.yml` must pass across separate isolated untrusted jobs on the release PR before a candidate tag, and the major must not advance without a new explicit compatibility run. PR-triggered code must never target the credential-bearing `mirror-host` label.
- Private publishers must download the pinned uv archive directly, verify the reviewed SHA-256 before extraction, use only the resulting absolute executable, clear inherited `UV_*` state before install and sync, disable discovered uv configuration, and explicitly select new per-run managed-Python and cache roots; only the final sealed publish step may receive the repository `PACKAGE_WRITE_TOKEN` credential. The Gitea Actions job token is not a package-registry credential.
- Private candidate builds use `ci-untrusted-python312`; trusted sealing requires `release-builder` and credentialed publication requires `release-publisher`. PR workloads must never run on either trusted release lane. Keep the built-in job token package-read-only; package-write authority comes only from `PACKAGE_WRITE_TOKEN` in the final publish step. Never schedule release or PR code on the persistent `mirror-host` label.
- Every private-publisher stage requires the exact complete pinned uv identity, including `x86_64-unknown-linux-gnu`; shortened, suffixed, wrong-version, or wrong-platform output fails before candidate processing.
- Before creating any release tag, capture `GET /repos/emersonfelipesp/netbox-sdk/tag_protections` with `nms git api --output`, then run `python -m scripts.gitea_release validate-tag-protection --policy-file .gitea/release-tag-policy.json --evidence-file <file>`. The server must expose exactly the repository-owned `v*` rule with only `emersonfelipesp` allowlisted and no teams. This external authorization is not self-verified by the tag-triggered workflow.
- Treat a partial private-registry version as terminal and immutable: never delete, overwrite, or retry that version; fix the cause and advance to the next unused `rcN` through the complete release preflight.
- Direct Git tag pushes are authorized only for exact `v*rc*` candidates and publish to TestPyPI. Final and post-release PyPI publication is authorized only by a published GitHub Release whose tag exactly matches the project version; never create a GitHub Release for an RC or directly push a final/post tag as the publishing trigger.
- A final GitHub Release must bind `--target` to the reviewed canonical-main SHA after `git ls-remote` shows the tag is absent. `--target` is ignored when the tag already exists. `scripts/release_policy.py` requires a `release` event tag commit to equal that freshly fetched main SHA, not merely be an ancestor.
- `scripts/release_policy.py` is the single PEP 440 authority for registry routing. `classify_release_version()` is the one rule every release path uses: the GitHub tag-push and release-event authorization, the private-registry candidate tag check, PyPI routing, and the release documentation contract in `tests/test_gitea_release.py`. It accepts exactly three forms: final, post (`X.Y.Z.postN`), and release candidate (`X.Y.ZrcN`). Final and post-release versions may reach the default PyPI index; release candidates remain TestPyPI and private-registry only. Alpha, beta, development, and local versions, and release-candidate post versions such as `0.0.13rc1.post1`, are unpublishable everywhere: a broken candidate advances to the next unused `rcN`. Versions must also use canonical PEP 440 spelling; `0.0.13c1`, `0.0.13RC1`, `0.0.13rc01` and similar spellings are rejected because the workflows match the literal `v*rc*` tag text. `test_release_paths_share_one_version_rule` drives every path with one fixed verdict table, and `test_every_release_path_delegates_to_the_shared_rule` proves that each path consults the rule rather than a copy.
- Automatic GitHub mirroring is unconditionally held. Follow the README package-first procedure to verify canonical package artifacts and exact source before separate gated promotion. Manual dispatch cannot bypass the hold; do not restore automatic promotion without a separately reviewed package-verification guard.

## Native mock server telemetry

The optional mock server uses FastAPI[standard]>=0.142.2 native HTTP traces,
request-duration metrics, validation/error logs, and WebSocket traces/logs. Server
export is opt-in through `FASTAPI_OTEL_AUTO_CONFIGURE=true` or explicit
`telemetry={"auto_configure": True}`, together with `OTEL_EXPORTER_OTLP_ENDPOINT`
or signal-specific endpoints;
there is no application collector default. Explicit empty values, SDK disable,
sampling, exporter disable, signal endpoints, headers, resources, and protocol
settings remain authoritative. Automatic native export supports HTTP/protobuf.
`NETBOX_OTEL_ENABLED` controls outbound client tracing only; client request metrics
retain their endpoint-based activation.

Library-owned native server tracer/meter providers are separate from SDK-owned
global client providers, preventing duplicate exporters in either startup order
while preserving cross-provider trace context. Existing caller global providers
and explicit providers passed to `create_mock_app(telemetry=...)` remain
caller-owned. Native lifespan flushes its exporter components without shutting
down client or caller providers. For already-configured caller exporters, select
`auto_configure=False` and retain caller responsibility for flushing/shutdown.

Native privacy processors apply only to the `fastapi` scope: concrete paths/query
values are redacted and exception message/stacktrace omitted, preserving route
templates, exception types, and static log bodies. Install caller log exporters
after `native_server_configuration()` so filtering precedes exporter snapshots.
Existing caller exporters are preserved and require caller-owned sanitization.
Never capture credentials, auth headers, cookies, or request/response bodies.
Standalone SDK imports and mock schema/state helpers remain usable without FastAPI
or OpenTelemetry; server imports belong only to the optional mock surface.

Outbound client failures retain a type-only exception event and an ERROR status
without an exception message, stacktrace, or status description. The original
exception still propagates to the caller.

Implicit native server providers are allocated only when their native signal is
enabled, automatic configuration is enabled, and the standard environment selects
an exporter and endpoint. Empty signal endpoints fall back to the generic endpoint
as FastAPI specifies. An ineligible implicit SDK client provider uses a no-op server
provider to preserve client/server export isolation. Explicit caller providers retain
manual telemetry with `auto_configure=False`; selected real caller providers receive
scoped privacy processors even without an environment endpoint. Privacy callbacks
are inert while `OTEL_SDK_DISABLED` is true, including after provider construction.

## Latest FastAPI development verification

The public mock dependency floor remains `fastapi[standard]>=0.142.2` in all four declarations. The locked development verification targets FastAPI 0.143.0 through a genuinely generated complete UV lock. Public consumer installations retain the minimum version constraint; an unconstrained downstream installation is not pinned to the development lock. Never edit the lock by hand or describe an unrun suite as passing.

The normal full suite includes the real mock factory's normal and exceptional excluded nested-request context restoration checks. Native export remains opt-in, with no collector endpoint or service identity injected by the Apache-2.0 SDK. Existing operator settings, client/server provider separation, privacy and lifespan ownership remain authoritative. CPython 3.13 and 3.14 remain separate qualification obligations.


Native server resources retain the package version and use OpenTelemetry's
operator service-name resolution. They do not inject an application service
identity; absent operator configuration retains the SDK's `unknown_service`
resource default. Standalone outbound client resource identity is a separate
existing SDK contract. An explicit telemetry dictionary takes precedence over
the automatic environment flag, and SDK disable sets all four signal and
automatic flags to false in a caller-independent copy.

## Supported read-only status module

`python -I -B -m netbox_sdk.readonly_status [--profile NAME]` is the official
SDK-only status CLI. It deliberately bypasses ordinary CLI initialization,
which can configure file logging and repair configuration directories. Keep
this fixed operation separate from ordinary CLI defaults. It must read only
one existing safe profile and make one bounded, TLS-verified status request,
without refresh, environment credential fallback, redirects, retries, cache
initialization, telemetry, or filesystem mutation. The profile reader is
Linux-specific and refuses platforms without its no-follow/no-atime primitives.

The installed-artifact qualification test must run explicitly with
`NETBOX_SDK_ARTIFACT_PYTHON` pointing to a fresh wheel-only environment. It uses a
synthetic loopback TLS server and a startup audit hook to measure the complete
fresh import closure before the module's main function. A skipped artifact
qualification is not evidence that the no-write contract passed.
