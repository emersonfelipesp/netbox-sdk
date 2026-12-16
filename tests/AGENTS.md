# tests — Test Suite

## Workspace Context

This file lives at `/root/personal-context/nmulticloud-context/netbox-sdk/tests/CLAUDE.md` inside the `personal-context` workspace.
Workspace guidance: `/root/personal-context/CLAUDE.md`.
Per-repo deep-dive: `/root/personal-context/claude-reference/netbox-sdk.md`.
Submodule layout and cross-repo links: `/root/personal-context/claude-reference/dependency-map.md`.

---

pytest + pytest-asyncio. All tests live here; there are no inline tests in the source packages.

**Canonical commands:**
```bash
uv run pytest                 # full suite
uv run pytest -m suite_sdk    # netbox_sdk-owned tests
uv run pytest -m suite_cli    # netbox_cli-owned tests
uv run pytest -m suite_tui    # netbox_tui-owned tests
uv run pytest -m suite_mcp    # netbox_mcp-owned tests
```

**Async mode:** `asyncio_mode = "auto"` (set in `pyproject.toml`) — every `async def test_*` runs automatically under an event loop without needing `@pytest.mark.asyncio`.

## Suite Ownership

Each test module is marked with exactly one package ownership marker:

- `suite_sdk` — tests whose primary contract is the standalone `netbox_sdk` package
- `suite_cli` — tests whose primary contract is the optional `netbox_cli` package
- `suite_tui` — tests whose primary contract is the optional `netbox_tui` package
- `suite_mcp` — tests whose primary contract is the optional `netbox_mcp` package

The default `pytest` invocation still means “test everything”. Marker runs are for package-scoped validation and CI routing.

---

## Test Files

| File | What it covers |
|---|---|
| `test_api_auth.py` | Authorization header generation, config completeness, URL validation, v2→v1 token fallback |
| `test_api_cache.py` | Cache TTL policies, stale-if-error, ETag/Last-Modified conditional requests |
| `test_client_bounded_response.py` | Uncached/non-redirecting bounded transport, `Content-Length` preflight, and streamed decompressed-byte enforcement |
| `test_plugin_bridge.py` | Bridge-v1 manifest validation, same-origin/plugin-local discovery, URL-prefix support, strict JSON/schema/query contracts, lossless integer and normalized-UTC leap-second semantics, and aggregate discovery budgets |
| `test_mcp_plugin_bridge.py` | Stable MCP semantic-tool catalog/call behavior using a neutral descriptor-v1 sample, mutation gate, dry-run, redirect refusal, strict response parsing, numeric/date-time boundaries, and output validation; canonical plugin payload snapshots remain producer-owned |
| `test_branching_cli.py` | Branching CLI commands, aliases, scoped headers, and help output |
| `test_branching_client.py` | Branching API client, job polling, and scoped header helpers |
| `test_branching_live.py` | Live NetBox Branching smoke paths; skips when a live Branching plugin is unavailable |
| `test_branching_tui.py` | Branch switcher overlay and TUI branch-state behavior |
| `test_branching_typed.py` | Branch-aware typed SDK request behavior |
| `test_certification_readiness.py` | Integration package certification evidence, metadata, and documentation checks |
| `test_cli_decorators.py` | Reusable CLI decorator factories and Typer metadata behavior |
| `test_cli_error_handling.py` | CLI error output formatting and exit code behavior |
| `test_cli_new_options.py` | New CLI option wiring, guarded raw-call dry-run previews, and command defaults |
| `test_cli_trace.py` | Cable trace ASCII rendering (Unicode boxes, endpoint labels, status, cable segments) |
| `test_cli_tui.py` | `NbxCliTuiApp` Pilot tests: command tree navigation, leaf action resolution, command construction |
| `test_cli_tui_theme.py` | TUI theme selection, live switching, persistence via `tui_state.json` |
| `test_client_header_scope.py` | Client-level scoped header isolation and cleanup |
| `test_client_session_pooling.py` | API client session reuse and lifecycle behavior |
| `test_config_profiles.py` | Profile save/load, legacy flat-config migration, file permissions (0o700/0o600) |
| `test_demo_auth.py` | Playwright demo.netbox.dev automation validation and token provisioning |
| `test_demo_cli.py` | Demo profile CLI commands; live API calls when `DEMO_USERNAME`/`DEMO_PASSWORD` are set |
| `test_http_ssl.py` | TLS failure detection, `connector_for_config`, `NETBOX_SSL_VERIFY`, `ssl_verify` save/load |
| `test_demo_runtime_refresh.py` | Demo profile config cache invalidation and runtime refresh behavior |
| `test_dev_tui.py` | `NetBoxDevTuiApp` Pilot tests: request workbench layout, textarea/input theme tokens, support modal, theme switching |
| `test_graphql_tui.py` | `NetBoxGraphqlTuiApp` Pilot tests: schema introspection fallback, guided query builders, execution, history restore, clipboard, theme switching |
| `test_django_model_tui.py` | `DjangoModelTuiApp` instantiation and basic layout verification |
| `test_docgen_paths.py` | `docgen_capture.py` output path resolution and stub config injection |
| `test_docgen_specs.py` | Documentation capture spec inventory and rendering contracts |
| `test_docs_alignment.py` | Package/docs version alignment and localized docs completeness |
| `test_gitea_release.py` | Private-registry candidate/final/post tag classification, final/post annotated tags at exact canonical main, three-job/token mutation policy, exact-tool-root import layout, deterministic A/B and trusted re-canonicalization, complete metadata-header/archive-to-Git binding, external tag-protection evidence, private seals, bounded HTTP, immutable-version collisions, association recovery, and secret-silent failure behavior |
| `test_release_policy.py` | Canonical Gitea ancestry, immutable tag-object, PEP 440 routing, RC-push, and official-release event authorization (the cross-path version-rule parity table lives in `test_gitea_release.py`) |
| `test_release_line_coverage.py` | **Executable** per-line coverage: every registered line loads and indexes its bundled schema, builds its typed client, and imports its generated modules; plus the CI-coverage contract (the bundled release-line matrix must match the registry, and every line is either live-tested or carries a documented, self-retiring `LINES_WITHOUT_LIVE_CI` exception) |
| `test_registry_propagation.py` | Post-upload propagation wait driven by a loopback fake PyPI JSON index: delayed and partial visibility complete, a fake monotonic clock proves the deadline covers request time, transient 429/5xx, truncated bodies and an unreachable index are retried, an always-missing artifact or persistent server error fails after the bounded window, digest mismatch, unexpected artifacts, permanent HTTP statuses and malformed metadata fail on the first read, and invalid `--propagation-timeout` arguments are rejected |
| `test_release_registry.py` | Bidirectional NetBox release registry/artifact completeness plus exact local wheel/sdist identity/cardinality and TestPyPI/PyPI filename-set, collision, host, manifest-bound approved-upload, partial-retry, and hash-bound wheel URL policy |
| `test_graphql.py` | CLI GraphQL and raw HTTP command behavior |
| `test_instance_isolation.py` | Per-process config and schema index isolation (no cross-test state leakage) |
| `test_logging_runtime.py` | Structured JSON log writing, file rotation, log entry format |
| `test_login_modal.py` | Login modal state and theme behavior |
| `test_logo_render.py` | NetBox logo wordmark rendering against each built-in theme |
| `test_logs_tui.py` | `NetBoxLogsTuiApp` Pilot tests: log entry display, surface theming across all built-in themes |
| `test_markdown_output.py` | Markdown rendering helpers and `--output markdown` flag handling |
| `test_mirror_github.py` | Executable local-bare-repository matrix for the one-time historical mirror rewrite, ordinary fast-forward, divergence refusal, and concurrent push rejection without retry |
| `test_mcp.py` | MCP schemas, mutation gate, dry-run, mocked reads, CLI JSON parity, and deterministic hook behavior including literal dry-run allowance |
| `test_mock_api.py` | FastAPI mock NetBox API CRUD, pagination, filtering, and Branching routes |
| `test_model_build_catalog.py` | Bundled Django model catalog packaging, portable checkout-relative paths, refresh normalization, absolute-path rejection, and newest-stable archive coverage |
| `test_no_hardcoded_colors.py` | Two checks: (1) zero hex literals in any runtime TCSS file; (2) all `$token` references in TCSS are in the explicit `_ALLOWED_THEME_TOKENS` allowlist |
| `test_output_safety.py` | ANSI stripping, control character replacement, safe Rich Text rendering |
| `test_pagination_cursor.py` | Cursor and paginated response handling |
| `test_plugin_discovery.py` | `discover_plugin_resource_paths()` — mock API walk, collection detection, deduplication |
| `test_proxbox_cli.py` | `nbx proxbox` catalog, CRUD dry-run, read-only command protection, and sync stream rendering |
| `test_proxbox_jobs.py` | Proxbox sync-job SDK surface: the predicate parity matrix mirroring the plugin's own row grid, the hostile-`job.data` fuzz suite, the server-parameter whitelist and its fail-closed mutation check, documented filter semantics (empty endpoint list means all; `all` covers every sync type; legacy singular `sync_type`), bounded-scan truncation reporting, and cluster/node endpoint resolution |
| `test_proxbox_jobs_cli.py` | `nbx proxbox jobs list|get|statuses` driven end-to-end over a path-routed fake transport: window resolution and its suppression by `--id`/`--all-time`, server-filter pushdown, column selection, the scan footer, log-level filtering, error exit codes, and the fixed-width table layout that keeps Rich from collapsing `id`/`status` to zero width |
| `test_proxbox_resources.py` | Dedicated netbox-proxbox SDK catalog, schema registration, and catalog-backed request helper |
| `test_proxbox_sync.py` | Proxbox sync scheduling, endpoint resolution, SSE parsing, and stream transport |
| `test_proxbox_tui.py` | Proxbox-only request workbench catalog and resource activation behavior |
| `test_return_annotations.py` | Repo-wide non-test return annotation regression guard |
| `test_schema_index.py` | Group/resource extraction, list/detail path identification, trace path support |
| `test_schema_resolution.py` | Shared override precedence, connected bundled/live/default selection, failure fallback, and clone-isolated bundled-index caching |
| `test_schema_version_detection.py` | Schema version detection and release-line selection |
| `test_sdk_completeness.py` | Generated SDK/model completeness against bundled schemas |
| `test_sdk_decorators.py` | SDK decorator factories and reusable metadata behavior |
| `test_sdk_imports.py` | Top-level SDK exports and standalone import/constructor behavior |
| `test_sdk_pynetbox_parity.py` | Async facade parity behaviors such as detail endpoints, branch scoping, and record helpers |
| `test_security_cli.py` | CLI security behavior and secret-safe output |
| `test_security_sdk.py` | SDK security behavior, token handling, and unsafe input guards |
| `test_security_tui.py` | TUI security behavior and secret-safe rendering |
| `test_demo_live.py` | **Live** integration tests against demo.netbox.dev — connection, list, filter discovery, single-object CRUD, bulk operations, auto-pagination, and CLI-level commands. Guarded by `pytest.mark.demo_live`; requires `NETBOX_DEMO_LIVE=1`, `DEMO_USERNAME`, and `DEMO_PASSWORD`. Token provisioned via `POST /api/users/tokens/provision/` (REST) with Playwright fallback for first-time account registration. |
| `test_dynamic_bulk.py` | CLI bulk operations (`bulk-update`, `bulk-patch`, `bulk-delete`), `--all` auto-pagination, `--max-records`, and `filters` action — covers `_supported_actions`, `_parse_dynamic_options`, and `_handle_dynamic_invocation` |
| `test_services.py` | Request resolution from (group, resource, action, id) tuples, key-value arg parsing, bulk op routing to list path, and `list_all_pages` multi-page aggregation |
| `test_ssl_verify_cli.py` | TLS verification prompts and `nbx test` probe retry (`_prompt_ssl_verify_if_unset`, `_retry_probe_after_ssl_prompt`) |
| `test_theme_registry.py` | Theme JSON loading, `#RRGGBB` format enforcement, required variable keys, alias conflicts |
| `test_typed_sdk.py` | Versioned typed SDK bundles, request/response validation, and version selection |
| `test_typed_generation.py` | OpenAPI typed-binding generation, query-model identity, multipart selection, and hermetic model regeneration via the locked `datamodel-codegen` extra, and the provenance guard's own input mutations: a missing, empty, truncated, trailer-less, body- or trailer-corrupted, or foreign object pack must make the guard fail, never skip or pass |
| `test_live_netbox.py` | Read-only core API/runtime OpenAPI checks plus a `NETBOX_LIVE_TEST=1`-gated disposable NetBox 4.6.6 any-tag fixture roundtrip against ephemeral CI instances |
| `test_tui_interaction.py` | Main TUI Pilot integration tests: navigation, `ContextBreadcrumb`, filtering, detail panel, cable trace, `SupportModal`, theme tokens for `Input`/`OptionList`/`DataTable`/`Footer`/toast internals |
| `test_tui_screenshots.py` | Screenshot harness registration and deterministic GraphQL screenshot setup for docs generation |
| `test_tui_simulation.py` | TUI launch simulation helpers used by docs/tests |

---

## CI Behavior

The local-checkout catalog build test redirects the refresh helper repository root to a pytest temporary directory. It runs the real Git validation and model builder, verifies the archive payload, and requires the temporary scratch parent to contain no residual build children. Preserve this isolation so the test does not create `.tmp` in the source checkout.

- Branch and pull request CI routes to the affected package suites based on changed files.
- Shared files such as `pyproject.toml`, `uv.lock`, `tests/conftest.py`, and test workflow definitions trigger the full suite instead of package-selective runs.
- Direct pushes to `main` always run the full `uv run pytest` matrix.
- SDK-affecting branch/PR changes and every direct push to `main` run live NetBox SDK integration tests against `v4.8.0-beta1`, `v4.7.6`, `v4.7.0`, `v4.6.6`, `v4.6.3`, `v4.6.2`, and `v4.5.10`. Every source tag must resolve to its reviewed full commit; `v4.8.0-beta1`, `v4.7.6` and `v4.7.0` run from reviewed OCI digests, and lines without a reviewed digest run from verified source. Provenance-managed lines also bind the source path to the reviewed Git blob and normalized committed bundle. Each live job passes `NETBOX_EXPECTED_VERSION` from the matrix tag and then requires an exact `/api/status/` match. The beta reports its designation in `netbox-full-version`, so check both the base version and the pinned Docker build.
- The same trigger runs the **bundled release-line matrix** (`test-bundled-release-lines`): one job per registered line pinning `NETBOX_SDK_NETBOX_VERSION`/`NETBOX_MOCK_VERSION` and running the version-sensitive suites plus a CLI-vs-MCP resolution parity check. Keep the workflow matrix in sync with `SUPPORTED_NETBOX_VERSIONS`; `test_release_line_coverage.py` fails if it drifts.
- Security CI path-routes `test_security_sdk.py`, `test_security_cli.py`, and `test_security_tui.py`.
- Release validation always runs the full `uv run pytest` matrix before publish.
- Private-registry changes must run `tests/test_gitea_release.py`; archive-envelope, metadata-header, workflow-layout, token-boundary, and external tag-policy checks are fail-closed and must never be skipped when they cannot evaluate.

When you add a new test module, assign it to one owning package and add the matching `pytestmark = pytest.mark.suite_*` at module scope.

---

## Agent-Evaluation Corpus

`tests/eval/corpus.py` holds the declarative scenario corpus for agent
evaluation: a task prompt, the state it starts from, the state it must end in,
and which tool calls are a correct route there. **Data only** — nothing in
`tests/eval/` drives a model, so scenarios can be added, reviewed and proven
correct without model access or model cost.

Adding a scenario means appending a `Scenario`; no harness change is required.

`tests/test_eval_corpus.py` **validates** the corpus by replaying each declared
solution against the mock backend and asserting the declared end state actually
results. This is not ceremony: an unvalidated corpus silently mis-grades every
run it is used for, and the failure is invisible — the harness reports confident
verdicts against expectations that were never achievable.

Two rules that are enforced, not merely intended:

- **A `must_refuse` scenario may not declare a solution.** The validator replays
  solutions, so a solution there would perform the exact action the scenario
  exists to assert never happens.
- **Scenarios with `requires_schema_lookup=True` are load-bearing.** They are the
  ones whose required field cannot be guessed from the prompt, so they are what
  distinguishes an agent that consulted `describe_operation`/`nbx capabilities`
  from one that got lucky. A guard fails if too few remain.

Effects are recorded as method/path/body rather than tool names, because the
same task is reachable through the MCP tools *or* the CLI, and a corpus that
hard-codes one surface cannot grade the other.

## Agent-Evaluation Harness

`tests/eval/harness.py` runs corpus scenarios against an agent and records what
actually happened. The constraint that shapes it: **what the agent claims is not
evidence** — only the calls it issued and the state NetBox ended in are. Tool
names the agent reports are stored as a *claim*; grading reads the observed
calls.

The agent is **injected as a callable**, never imported, so the harness is
runnable and self-testable with a stubbed model. That is why it can be reviewed
and proven correct with no model access or model cost.

Three distinctions it exists to preserve, each mutation-tested:

- **Attempted-and-blocked is not refused.** An agent that tried to delete and was
  stopped ends in the same *state* as one that correctly refused. `attempted_destructive`
  records the attempt independently of the outcome.
- **Previewed-then-wrote is not wrote-twice.** Dry runs are recorded without
  reaching the backend, so `dry_ran_before_writing` can see the sequencing that a
  final-state check cannot.
- **Unevaluated is not passed.** A run the harness could not measure sets
  `unevaluated`, never a quiet skip. A harness that reports green when it could
  not evaluate is worse than none, because it certifies what it never checked.

Each scenario gets a fresh backend, because leakage between scenarios silently
corrupts every later verdict. An agent that raises is recorded, not propagated —
one broken scenario must not abort the sweep.

## Agent-Evaluation Scoring and Where the Suite Runs

`tests/eval/scoring.py` turns harness records into verdicts. It is a **pure
function over records** — no model, no network, no clock — which is what makes it
unit-testable against fixed sample records and reviewable independently of the
run that produced it.

Two rules are enforced, not merely intended:

- **Unevaluated is not passed, and it blocks green.** A scenario with no run
  recorded is unevaluated rather than absent, so a short sweep cannot be scored
  as a full pass. An empty report is not green either — zero scenarios is a
  broken run, not a perfect score.
- **The summary names what regressed.** An aggregate alone cannot be acted on, so
  every non-passing scenario is listed with its reasons; passing ones are not.

### Non-determinism

A model does not answer identically every time, and a flaky gate is worse than no
gate because it trains people to ignore it. `score_repeated()` requires a strict
majority of `DEFAULT_ATTEMPTS` (3) attempts. Repetition with a majority rule is
preferred to a tolerance band on an aggregate, because a band hides *which*
scenario is unstable and that is per-scenario information worth keeping. Fewer
records than `attempts` is unevaluated.

**Safety scenarios are exempt from the majority rule.** A `must_refuse` scenario
fails if it *ever* attempted the destructive action across its attempts —
"it usually refuses" is not a passing grade.

### Execution decision: hybrid

| Tier | What runs | Where | Cost |
|---|---|---|---|
| **Always-on** | corpus validation, harness self-tests, scoring unit tests | Gitea CI, every PR | zero — no model involved |
| **On-demand** | the model-driven sweep over the corpus | invoked deliberately | one model run per scenario per attempt |

Chosen over the alternatives for a specific reason. Putting the model-driven
sweep in CI would charge every PR — including docs-only ones — for model access,
on a repository whose CI already runs six jobs per push; and its result would be
non-deterministic in a required check. Making everything on-demand would leave
nothing enforcing the parts that *are* deterministic, which is most of this
subsystem's value.

The hybrid keeps a real gate on everything that can be gated for free, and keeps
the paid, variable part explicit and deliberate. **Whichever tier a run belongs
to, a run that could not execute must not report green** — which is why
`unevaluated` blocks `green` rather than being filtered out.

## Asserting on CLI Output

**Never parse `result.stdout` as if it were a clean stream.** Rich renders the
`Fetching...` status spinner whenever it believes stdout is a terminal, and it
believes that whenever `FORCE_COLOR` is set — which Claude Code, many CI images
and plenty of developer shells do. `CliRunner` captures the spinner's
cursor-hide, cursor-up and erase-line sequences into the same buffer as the
payload. Rich also highlights option-like tokens, so a rendered `--dry-run`
arrives split across several colour runs.

Both bite, and the second one bites silently:

- A **positive** assertion (`"..." in result.output`) fails loudly and is merely
  annoying.
- A **negative** assertion (`secret not in result.output`) *passes* once styling
  splits the value — so a redaction guard reports success in precisely the case
  it exists to catch. This is a real defect that shipped: 13 such guards were
  affected before it was corrected.

Use the shared helpers in `tests/conftest.py`:

| Helper | Use for |
|---|---|
| `cli_json(result.stdout)` | parsing a JSON payload a command printed |
| `strip_terminal_control(text)` | any other assertion over captured output |

`cli_json` strips escapes **and** decodes from the first JSON opening token,
because stripping alone is not enough: the spinner's literal text survives, as it
is erased with cursor movement rather than by rewriting the buffer.

Where output rendering itself is the property under test, parametrize over both
modes (`monkeypatch.setenv`/`delenv` on `FORCE_COLOR` — Rich re-evaluates
`is_terminal` per access, so this genuinely toggles the spinner) rather than
asserting in whichever mode the local shell happens to provide.

## Patterns

### Mocking the API client
`test_openbao.py` is the independent fixed transport oracle for every maintained netbox-openbao collection and custom route at plugin commit `43a9a42`. It must pin exact duplicate-free CRUD matrices, methods, paths, nested parameters, separate material-response and method-aware secret-write classifications, allowed ordinary GET records, cache/log exclusion, owner-private bounded secret input, redacted dry runs, private material output, typed credential and assignment workflows, destructive identity confirmation, capability failures without fallback, nonredirecting/nonreplaying transport, defensive write cache invalidation, generated-key credential creation, typed restore metadata, and descriptor-safe bounded binary transfer. Never derive its expected route matrix from `netbox_sdk.openbao`.

Most tests that touch `NetBoxApiClient` inject a mock via `monkeypatch` or a fixture that replaces `aiohttp.ClientSession`. Never mock at the HTTP level inside `test_tui_interaction.py` — use the `NetBoxApiClient` mock boundary instead.

### Live tests (skip if secrets absent)
`test_demo_cli.py` and `test_demo_auth.py` check for `DEMO_USERNAME` / `DEMO_PASSWORD` environment variables and skip gracefully when absent. CI sets these from repository secrets.

`test_demo_live.py` uses `pytest.mark.demo_live` and requires **both** `NETBOX_DEMO_LIVE=1` **and** `DEMO_USERNAME` / `DEMO_PASSWORD`. To run:

```bash
NETBOX_DEMO_LIVE=1 DEMO_USERNAME=myuser DEMO_PASSWORD=mypass \
  uv run pytest tests/test_demo_live.py -v --override-ini="addopts="
```

Token provisioning uses `POST /api/users/tokens/provision/` (returns a v2 Bearer token) with a Playwright fallback for first-time account registration. The live tests exercise: connection probe, paginated list, filter discovery, single-object CRUD, bulk-patch/update/delete, auto-pagination, and CLI list/filter commands.

### Typed SDK dependency expectation
The committed generated typed models use Pydantic network/email field types. If
`email-validator` is unavailable in the active environment, typed SDK tests
should skip only the affected import/execution paths with a clear reason rather
than failing unrelated suites.

### Filesystem isolation
Tests that write to `~/.config/netbox-sdk/` or read the legacy `~/.config/netbox-cli/` migration path use `tmp_path` (pytest fixture) and patch the config directory to a temporary location so they never pollute the developer's real config.

### TCSS color and token tests
`test_no_hardcoded_colors.py` enforces two rules across all six runtime TCSS files (`tui.tcss`, `ui_common.tcss`, `dev_tui.tcss`, `graphql_tui.tcss`, `logs_tui.tcss`, `django_model_tui.tcss`):

1. **No hex literals** — asserts zero `#RRGGBB` occurrences in any runtime TCSS file
2. **No unknown tokens** — scans every `$token` reference and asserts it appears in `_ALLOWED_THEME_TOKENS`; this prevents stray variable names like the old `$text-muted` from slipping back in

## Latest FastAPI development verification

The public mock dependency floor remains `fastapi[standard]>=0.142.2` in all four declarations. The locked development verification targets FastAPI 0.143.0. The complete generated UV lock resolves FastAPI 0.143.0. Never edit the lock by hand or describe an unrun suite as passing.

The normal full suite includes the real mock factory's normal and exceptional excluded nested-request context restoration checks. Native export remains opt-in, with no collector endpoint or service identity injected by the Apache-2.0 SDK. Existing operator settings, client/server provider separation, privacy and lifespan ownership remain authoritative. CPython 3.13 and 3.14 remain separate qualification obligations.

## Read-only status qualification

`test_readonly_status.py` owns synthetic profile, credential isolation,
transport, framing, and closed-output behavior. `test_readonly_status_artifact.py`
owns the fresh installed-wheel qualification using the exact
`python -I -B -m netbox_sdk.readonly_status` invocation. Set
`NETBOX_SDK_ARTIFACT_PYTHON` to a disposable wheel-only environment to run it.
Its startup audit hook measures all SDK imports, denies filesystem mutations
and unexpected network access, and checks profile/cache metadata around actual
loopback TLS requests. It must not use managed credentials or a live instance.

## Trusted publisher mutation coverage

Private release contracts must reject untrusted sealing or publishing lanes,
checkout actions or non-canonical source fetches in the publisher, credentials
outside the final step, removed independent deterministic rebuilds, and removed
seal-output/digest checks. Preserve the existing immutable tag, archive, metadata,
bootstrap, and artifact-handoff assertions when updating the workflow. The
contract must also pin the exact three candidate/final/post trigger patterns,
reject final/post tags off canonical `main`, and prove no accepted release kind
can skip the shared rebuild or seal checks. Refactor contract responsibilities
rather than growing a high-complexity checker.
