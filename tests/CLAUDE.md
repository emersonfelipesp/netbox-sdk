@AGENTS.md

## Latest FastAPI development verification

The public mock dependency floor remains `fastapi[standard]>=0.142.2` in all four declarations. The locked development verification targets FastAPI 0.143.0. The complete generated UV lock resolves FastAPI 0.143.0. Never edit the lock by hand or describe an unrun suite as passing.

The normal full suite includes the real mock factory's normal and exceptional excluded nested-request context restoration checks. Native export remains opt-in, with no collector endpoint or service identity injected by the Apache-2.0 SDK. Existing operator settings, client/server provider separation, privacy and lifespan ownership remain authoritative. CPython 3.13 and 3.14 remain separate qualification obligations.

The read-only status source and fresh installed-artifact qualification suites
are documented in `AGENTS.md` under "Read-only status qualification". A skipped
artifact test does not satisfy the installed no-write qualification gate.

## Catalog build test isolation

The local-checkout catalog build test redirects the refresh helper repository root to a pytest temporary directory. It runs the real Git validation and model builder, verifies the archive payload, and requires the temporary scratch parent to contain no residual build children. Preserve this isolation so the test does not create `.tmp` in the source checkout.
