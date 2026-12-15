# Maintainer guide

## Contributor Workflow

```bash
uv sync --dev --extra cli --extra tui --extra demo --extra mcp
uv run pre-commit install --hook-type pre-commit --hook-type pre-push
uv run pre-commit run --all-files
uv run ty check netbox_sdk netbox_cli netbox_tui netbox_mcp tests
uv run pytest
```

Gitea pull requests targeting `main` also run a secret-free quality gate on the
isolated `ci-untrusted-python312` runner. It covers workflow policy, both type
checkers, pre-commit, the complete offline mocked suite, SDK/CLI/TUI/MCP security
regressions, strict MkDocs, and wheel/sdist metadata plus an installed-wheel
smoke. GitHub retains the Python 3.13–3.14 and live-NetBox matrices. Do not merge
on queued or missing Gitea evidence; `runner_id: 0` means no eligible runner has
accepted the job.

## IDE Support

Open the repository in VS Code. When prompted, install the recommended
extensions (`ms-python.vscode-pylance`, `ms-python.python`,
`charliermarsh.ruff`). Pylance picks up types from all four packages
automatically — each ships a `py.typed` PEP 561 marker.

Type checking uses two gates: `ty` (Astral, fast, pre-commit + CI) and
`pyright` (Pylance-compatible, pre-commit). Both run at `typeCheckingMode =
"basic"`. To run them manually:

```bash
uv run ty check netbox_sdk netbox_cli netbox_tui netbox_mcp tests
uv run pyright netbox_sdk netbox_cli netbox_tui netbox_mcp
```

## Release Process

Prepare release changes on `develop`. After CI passes, fast-forward `main` to the reviewed commit. Configure the private source URL in the `RELEASE_SOURCE_URL` repository secret. Only the verification steps use it. The public mirror fallback must pass the same immutable tag checks.

Release candidates use an annotated RC tag on the canonical source repository,
while final and post releases are authorized for public PyPI only through a
GitHub Release. The repository-owned private workflow publishes immutable
candidate, final, and post versions to an
access-controlled package registry; GitHub Actions remains the only authority
that publishes to TestPyPI or the default PyPI index:

The private Gitea workflow pins the maintained Node 20 backports
`actions/upload-artifact` v3.2.2-node20 and
`actions/download-artifact` v3.1.0-node20 by full commit SHA. The installed Gitea
Actions runtime does not implement the artifact service required by v4+, so
upgrading those actions requires an explicit runner-compatibility proof.
`.gitea/workflows/artifact-v3-compatibility.yml` exercises the exact pinned
upload/download pair across separate isolated untrusted jobs on every pull
request; that check must pass before any release tag is created. PR code must
never target the credential-bearing `mirror-host` label.
Trusted jobs fetch public canonical source anonymously at exact refs. Every
private publisher downloads the pinned uv 0.11.28 archive directly, verifies
its reviewed SHA-256 before extraction, and uses only that absolute executable
with empty per-run managed-Python and cache directories. Before both install and
sync it clears inherited `UV_*` state, disables discovered uv configuration,
and passes the managed-Python, install, and cache choices explicitly. The
package-write credential comes from the repository `PACKAGE_WRITE_TOKEN` secret
and is introduced only in the final sealed publish step; the upstream Gitea
Actions job token is not a supported package-registry credential.
All private release builds use disposable `ci-untrusted-python312` jobs. Trusted sealing
requires `release-builder`, and credentialed publication requires
`release-publisher`; neither trusted lane may execute pull-request workloads. The built-in job token stays package-read-only throughout; package write
authority exists only in the repository secret mapped into the final publish
step. Neither release nor PR code may target persistent `mirror-host`.

```bash
# Static, operator-reviewed release oracle: do not derive this tag from event input.
nms git api GET /repos/emersonfelipesp/netbox-sdk/tag_protections \
  --output /tmp/netbox-sdk-tag-protections.json
python -m scripts.gitea_release validate-tag-protection \
  --policy-file .gitea/release-tag-policy.json \
  --evidence-file /tmp/netbox-sdk-tag-protections.json
```

The evidence command and validator are a mandatory preflight before creating
any release tag. The repository contract requires one server-side protection
for every `v*` tag, with only `emersonfelipesp` allowlisted and no teams. This
is external repository state: the tag-triggered workflow cannot and does not
self-verify the protection that authorized its own trigger.

### Release-candidate procedure

A direct annotated tag push to GitHub belongs only to a release candidate. The
last candidate for this release was **`0.0.15rc1`**. RC publication is
direct-tag/TestPyPI-only. These commands document the validated candidate.
Do not repeat them or reuse this tag.

```bash
git tag -a v0.0.15rc1 -m "Release v0.0.15rc1"
git push gitea v0.0.15rc1
```

Do not create a GitHub Release for this RC because that event authorizes
publication to the default PyPI index.

The private workflow accepts only canonical `vX.Y.ZrcN`, `vX.Y.Z`, and
`vX.Y.Z.postN` tag pushes. Every tag must point at the exact canonical-`main`
commit, and final and post tags must also be annotated, so an older commit that
still declares the version cannot publish a stale tree; alpha, beta,
development, local, noncanonical,
and leading-zero versions fail before any build.

### Final-release procedure

Use this procedure only after the RC is validated and a separate final-version
tree has been prepared and reviewed. Confirm that the intended final tag is absent,
then publish through the GitHub Release event with the title pattern
`netbox-sdk vX.Y.Z`. `--target` is ignored when the tag already exists, so any
failed query or nonempty result must stop release creation. The generic
procedure is:

```bash
git ls-remote origin refs/tags/vX.Y.Z > /tmp/netbox-sdk-vX.Y.Z-tag-refs && \
test ! -s /tmp/netbox-sdk-vX.Y.Z-tag-refs && \
gh release create vX.Y.Z \
  --title "netbox-sdk vX.Y.Z" \
  --target <canonical-main-sha>
```

#### Final-release procedure for the current tree

The current source candidate is the final **`0.0.15`** tree, prepared after
`0.0.15rc1` was validated. Do not authorize this final with a direct tag push
to GitHub. The public final is created by the GitHub Release event.

```bash
git ls-remote origin refs/tags/v0.0.15 > /tmp/netbox-sdk-v0.0.15-tag-refs && \
test ! -s /tmp/netbox-sdk-v0.0.15-tag-refs && \
gh release create v0.0.15 \
  --title "netbox-sdk v0.0.15" \
  --target <canonical-main-sha>
```

The missing historical private-registry publication for final `0.0.13` is not
backfilled. It is superseded by `0.0.14`; the private workflow has no import,
replay, or historical-upload path.

When cutting a source candidate, bump **`pyproject.toml`** and
**`netbox_sdk.__version__`**, then keep the candidate surfaces in sync:
**`docs/snippets/package-version.txt`**, **`mkdocs.yml`** →
**`extra.package_version`**, **`metadata.json`**, and **`llms.txt`**. Keep
normal-index install examples aligned separately with
**`docs/snippets/published-package-version.txt`** and update that value only
after a PEP 440 final or post-release package is verifiably available on PyPI.
Release candidates (`X.Y.ZrcN`) remain source/TestPyPI-only. Alpha, beta,
development, and local versions, and release-candidate post versions such as
`0.0.13rc1.post1`, are not released at all; a broken candidate advances to the
next unused `rcN`. Versions must use canonical PEP 440 spelling (`rc1`, not
`c1`, `RC1` or `rc01`).
**`uv lock`** must reflect the source candidate.
**`scripts/release_policy.py`** and **`tests/test_docs_alignment.py`** guard both
version contracts and registry routing.

The published `v0.0.10` annotated tag object is immutable at
`e104bdd554ac2becf7abd38b238d8fb5509651f4` and must peel to
`3bcc86481f60f0f2d6fb1913c42d1561f5d5b77e`. Preserve its unique history with
a merge with exactly two parents and the published commit as its second parent,
then use a merge-commit (or fast-forward the already-created merge commit) when
integrating the reviewed Gitea PR. Squash, rebase, and octopus merge methods are
forbidden. Verify the exact object and commit, then confirm the release commit
is already an ancestor of explicitly fetched canonical Gitea `main` before
creating any candidate tag or publishing any registry artifact. The release
workflow also fetches Gitea's `v0.0.10` ref into an isolated validation ref and
requires its annotated tag-object SHA and peeled commit to match exactly.

All credentialed publishing workflows pin every action to a reviewed full
commit SHA. Every private-publisher stage also requires the complete pinned uv
identity, including the Linux x86-64 target triple; a shortened, suffixed,
wrong-version, or wrong-platform rendering fails before candidate processing.
The private-registry workflow sends candidates, finals, and post releases through
the same path. It builds twice in independent,
credential-free source worktrees, derives canonical archive metadata from the
validated source-commit timestamp, and requires both wheel/sdist pairs to be
byte-identical. A separate credential-free job binds the archives and complete
distribution metadata to the exact canonical Git source, then emits only a
private, read-only seal and its two exact files. The package-write job fetches
the exact canonical tag anonymously, binds its helper to the immutable event
SHA, rejects any upstream source-SHA mismatch, and independently rebuilds both
distributions twice using locked tools. It compares the deterministic byte pairs
with the sealed artifacts and recomputes the carried seal-manifest digest before
exposing the credential only in the final step. That step parses only the small seal,
re-hashes the two regular files, and accepts only an absent remote version. Any
pre-existing version, including an already exact artifact set, fails closed;
the workflow never overwrites or deletes registry data. After upload, it reads
the registry again and requires the package version, filenames, sizes, and
SHA-256 digests to match the sealed artifacts. The public package workflow uses the `publish` dependency group from
`uv.lock` for build and Twine execution, validates exactly one correctly named
wheel plus one sdist, and captures that closed set before any network-installed
smoke dependency can run. Smoke testing consumes a downstream artifact copy.
Immediately before a final PyPI upload, the workflow re-fetches canonical
Gitea, reruns the ancestry/tag policy, matches TestPyPI's exact filename and
SHA-256 set, then compares PyPI's current exact filename/hash set and copies
only verified-missing production files into a fresh directory. Twine receives
only that approved directory after its filename/digest manifest is revalidated
in the upload step, so a partial PyPI upload can resume without
`--skip-existing`. A bounded post-upload check then requires PyPI to expose the
exact wheel/sdist pair and hashes. Every post-upload read waits for index
propagation through `--propagation-timeout`, re-reading only while required
artifacts are not visible yet or the request fails transiently (connection
error, timeout, truncated response, HTTP 429 or 5xx) until a monotonic
deadline that also covers request time; digest mismatches and other failures stay
immediate, and a state still unobservable after the window fails the job. If a
job fails only because an artifact is not yet visible, re-run the failed jobs
of the same run instead of minting a new version. Publisher jobs install only the audited,
locked `publish` dependency group. Metadata generation runs without credentials
and records an authoritative content identity. A dedicated credential-free
workflow validates the committed metadata. Automatic public source promotion is held until package-first verification
is complete. The Gitea mirror workflow is dispatch-only and its job has an
unconditional literal-false condition, with no credentials, installation, or
push operations. Manual dispatch cannot enable it. Actionlint permits only
its exact constant-false diagnostic in that file; other diagnostics and other
workflows remain enforced.

Before promoting a selected source commit, the release operator must verify
its successful canonical Gitea package publication, repository linkage, version,
source ancestry, exact wheel and source-distribution filenames, sizes, and
SHA256 values against retained build evidence. Use the approved gated Git
workflow to promote the selected verified commit, preserving metadata content
identity. Observe GitHub validation before separate candidate or final release
publication. Do not indiscriminately mirror tags or replay historical release
candidates. Existing immutable tag and release-event policies remain binding.
The standalone mirror helper remains available with its existing ancestry and
concurrency refusal contracts; the held workflow does not invoke it.
Regular GitHub validation workflows run when metadata changes, and the
dedicated read-only workflow calls the same content-identity verifier.

Private-registry versions are immutable. Any pre-existing remote version is a
terminal collision for that version, whether partial, mismatched, or already
exact: never delete files, overwrite them, or retry the same version. Diagnose
and fix the release source or workflow, choose a new valid version (`rcN`, final,
or post as appropriate), repeat the external release-tag protection preflight,
and publish only the new tag.

Release metadata uses `source.content_id` as its authoritative provenance. The
value is the SHA-256 digest of the UTF-8 bytes of sorted
`git ls-tree -r --full-tree` lines for the candidate tree, excluding the
`metadata.json` entry so the digest does not contain itself. The generator uses
a temporary index and object database to stage the current checkout without
changing the real index. Empty subtrees do not appear in recursive `ls-tree`
output and therefore do not affect the identity. Content equality authenticates
the tree, not the repository origin; release workflows must bind the commit to a
trusted canonical fetch separately. The exact metadata schema pins
`source.repo`, derives `python` and `netbox` from the same project sources as
generation, and requires `generated_at` in RFC 3339 UTC form. Commit the
candidate changes, run
`python scripts/build_metadata.py`, stage `metadata.json`, and amend that same
commit rather than creating a mirror-side or metadata-only follow-up. The
digest remains stable across the amendment because `metadata.json` is excluded.
`source.version` must match `project.version`; `source.commit` is informational.
If that commit object remains available, its version and tree outside
`metadata.json` must match the exact candidate tree during generation as well as
verification. Run `python scripts/build_metadata.py --verify` in a clean
checkout to validate the committed content identity against `HEAD`.

## Native mock server telemetry

The optional mock server uses FastAPI[standard]>=0.142.2 native HTTP traces,
request-duration metrics, validation/error logs, and WebSocket traces/logs. Server
export is opt-in through `OTEL_EXPORTER_OTLP_ENDPOINT` or signal-specific endpoints;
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

The public mock dependency floor remains `fastapi[standard]>=0.142.2` in all four declarations. The locked development verification targets FastAPI 0.143.0. The complete generated UV lock resolves FastAPI 0.143.0. Never edit the lock by hand or describe an unrun suite as passing.

The normal full suite includes the real mock factory's normal and exceptional excluded nested-request context restoration checks. Native export remains opt-in, with no collector endpoint or service identity injected by the Apache-2.0 SDK. Existing operator settings, client/server provider separation, privacy and lifespan ownership remain authoritative. CPython 3.13 and 3.14 remain separate qualification obligations.


The public mock application does not set a collector endpoint, service name, or
`FASTAPI_OTEL_AUTO_CONFIGURE`. Native automatic configuration is opt-in through
`FASTAPI_OTEL_AUTO_CONFIGURE=true` (case insensitive) or an explicit
`telemetry={"auto_configure": True}` dictionary. Explicit dictionary values take
precedence over the environment. `OTEL_SDK_DISABLED=true` sets automatic
configuration, tracing, metrics, and logs to false in a copy of the caller
configuration. The caller retains provider ownership. The maintained lock
qualifies FastAPI 0.143.0; the public minimum remains 0.142.2, so unconstrained
consumer installations are not pinned to this development version.
