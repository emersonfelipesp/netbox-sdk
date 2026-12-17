@AGENTS.md

## Latest FastAPI development verification

The public mock dependency floor remains `fastapi[standard]>=0.142.2` in all four declarations. The locked development verification targets FastAPI 0.143.0 through a genuinely generated complete UV lock. Public consumer installations retain the minimum version constraint; an unconstrained downstream installation is not pinned to the development lock. Never edit the lock by hand or describe an unrun suite as passing.

The normal full suite includes the real mock factory's normal and exceptional excluded nested-request context restoration checks. Native export remains opt-in, with no collector endpoint or service identity injected by the Apache-2.0 SDK. Existing operator settings, client/server provider separation, privacy and lifespan ownership remain authoritative. CPython 3.14 remain separate qualification obligations.


Native server resources retain the package version and use OpenTelemetry's
operator service-name resolution. They do not inject an application service
identity; absent operator configuration retains the SDK's `unknown_service`
resource default. Standalone outbound client resource identity is a separate
existing SDK contract. An explicit telemetry dictionary takes precedence over
the automatic environment flag, and SDK disable sets all four signal and
automatic flags to false in a caller-independent copy.

## Supported read-only status module

The official SDK-only status CLI is
`python -I -B -m netbox_sdk.readonly_status [--profile NAME]`. Preserve its strict
existing-profile, single-request, and zero-write boundary. The detailed source
and artifact qualification requirements are recorded in the corresponding
section of `AGENTS.md` and in `docs/cli/commands.md`.

## CI cache ownership

Each setup-uv job must use a distinct supported `cache-local-path` that includes
the run ID, run attempt and job identity. Concurrent jobs must not prune another
job's mutable cache after its offline build tools are primed. Keep normal action
cache pruning, automatic test workers and the exact offline wheel test unchanged.

## HTTP cache markers

Keep timeout markers in the private `markers/` directory. Preserve the one-time migration and snapshot cleanup in `netbox_sdk/http_cache.py`. Stop all workers before upgrading a shared cache. Run `tests/test_api_cache.py` to check marker visibility and directory access.
