from __future__ import annotations

import re
import tomllib
from pathlib import Path

from netbox_sdk.versioning import SUPPORTED_NETBOX_VERSIONS

ROOT = Path(__file__).resolve().parents[1]


def _read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


def test_package_metadata_declares_sdk_certification_basics() -> None:
    data = tomllib.loads(_read("pyproject.toml"))
    project = data["project"]

    assert project["name"] == "netbox-sdk"
    assert project["license"] == "Apache-2.0"
    assert project["license-files"] == ["LICENSE.txt"]
    assert project["requires-python"] == ">=3.13,<3.15"
    assert "License :: OSI Approved :: Apache Software License" not in project["classifiers"]
    assert project["urls"]["Repository"] == "https://github.com/emersonfelipesp/netbox-sdk"
    assert project["urls"]["Documentation"] == "https://emersonfelipesp.github.io/netbox-sdk/"
    assert (ROOT / "LICENSE.txt").is_file()


def test_public_version_and_docs_metadata_stay_aligned() -> None:
    data = tomllib.loads(_read("pyproject.toml"))
    pyproject_version = data["project"]["version"]
    init_text = _read("netbox_sdk/__init__.py")
    version_match = re.search(r'__version__ = "([^"]+)"', init_text)

    assert version_match is not None
    assert version_match.group(1) == pyproject_version
    assert _read("docs/snippets/package-version.txt").strip() == pyproject_version
    assert f'package_version: "{pyproject_version}"' in _read("mkdocs.yml")
    documented_release = _read("docs/snippets/documented-release-en.md")
    published_version = _read("docs/snippets/published-package-version.txt").strip()
    assert f"netbox-sdk {pyproject_version} source candidate" in documented_release
    assert f"default PyPI index is **{published_version}**" in documented_release


def test_certification_release_checklist_separates_candidate_and_pypi_final() -> None:
    checklist = _read("CERTIFICATION.md")
    assert "source/TestPyPI release examples match the candidate" in checklist
    assert "default-index pins match `docs/snippets/published-package-version.txt`" in checklist
    assert "pinned install snippets" not in checklist


def test_integration_certification_packet_is_present() -> None:
    root_packet = _read("CERTIFICATION.md")
    docs_packet = _read("docs/certification.md")
    readme = _read("README.md")

    assert "(CERTIFICATION.md)" in readme
    for text in (root_packet, docs_packet):
        assert "integration package" in text.lower()
        assert "not a NetBox plugin" in text
        assert "v4.6.6" in text
        assert "v4.6.3" in text
        assert "v4.6.2" in text
        assert "v4.5.10" in text

    assert (ROOT / "docs/certification.pt.md").is_file()
    assert "Certification Readiness: certification.md" in _read("mkdocs.yml")


def test_supported_netbox_release_lines_have_committed_artifacts() -> None:
    """Certification evidence must cover every *registered* line.

    Hardcoding the list meant a newly registered line contributed no certification
    evidence at all, which is how 4.7 shipped outside this gate.
    """
    assert SUPPORTED_NETBOX_VERSIONS, "no release lines registered"
    for line in SUPPORTED_NETBOX_VERSIONS:
        suffix = line.replace(".", "_")
        assert (ROOT / f"netbox_sdk/models/v{suffix}.py").is_file()
        assert (ROOT / f"netbox_sdk/typed_versions/v{suffix}.py").is_file()
        assert (ROOT / f"netbox_sdk/reference/openapi/netbox-openapi-{line}.json").is_file()


def test_ci_contains_certification_package_and_docs_gates() -> None:
    certification_workflow = _read(".github/workflows/certification.yml")
    docs_workflow = _read(".github/workflows/docs.yml")
    tests_workflow = _read(".github/workflows/test.yml")
    gitea_workflow = _read(".gitea/workflows/ci.yml")

    assert "python -m build" in certification_workflow
    assert "twine check dist/*" in certification_workflow
    assert "tests/test_certification_readiness.py" in certification_workflow
    assert "mkdocs build --strict" in docs_workflow
    assert "pull_request:" in docs_workflow
    assert (
        'netbox-version: ["v4.5.10", "v4.6.2", "v4.6.3", "v4.6.6", '
        '"v4.7.0", "v4.7.6", "v4.8.0-beta1"]' in tests_workflow
    )
    assert (
        'netbox_image: "ghcr.io/netbox-community/netbox@sha256:'
        'a2cdf00fab61d2ae37e4f987adaa403fad5c4049a63bc960768b7bbf804e2cb6"' in tests_workflow
    )
    assert (
        'netbox_image: "ghcr.io/netbox-community/netbox@sha256:'
        'b8df1ddcef0e7a1844b975f20daa0d50fc72820cddb06cb71f21b86bd83a9eb0"' in tests_workflow
    )
    assert "scripts/check_live_netbox_provenance.py" in tests_workflow
    assert "--expected-commit" in tests_workflow
    assert "--expected-image-digest" in tests_workflow
    assert "--verify-only" in tests_workflow
    assert "NETBOX_EXPECTED_VERSION: ${{ matrix.netbox-version }}" in tests_workflow
    assert "scripts/check_live_netbox_status.py" in tests_workflow
    assert "tests/test_check_live_netbox_status.py" in tests_workflow
    assert "needs.changes.outputs.sdk == 'true'" in tests_workflow
    assert "tests/test_typed_generation.py" in tests_workflow
    assert "tests/test_live_netbox.py" in tests_workflow
    assert "tests/test_certification_readiness.py" in gitea_workflow
    assert "mkdocs build --strict" in gitea_workflow
    assert "python -m build" in gitea_workflow
    assert "twine check dist/*" in gitea_workflow
    assert "tests/test_security_sdk.py" in gitea_workflow


def test_offline_suite_primes_exact_locked_isolated_build_tools() -> None:
    import yaml

    workflow = yaml.safe_load(_read(".gitea/workflows/ci.yml"))
    steps = workflow["jobs"]["full-tests"]["steps"]
    named_steps = {step["name"]: step for step in steps}
    prime_step = named_steps["Prime isolated offline wheel build dependencies"]
    prime = prime_step["run"]
    publish = tomllib.loads(_read("pyproject.toml"))["dependency-groups"]["publish"]
    for dependency in ("setuptools==83.0.0", "wheel==0.46.2"):
        assert dependency in publish
        assert f"--with {dependency}" in prime
    assert "uv run --isolated --no-project" in prime
    sync = named_steps["Sync the complete locked test environment"]
    suite_step = named_steps["Run the complete offline mocked suite"]
    assert steps.index(sync) < steps.index(prime_step) < steps.index(suite_step)
    suite = suite_step["run"]
    assert suite == "uv run --locked pytest -v --tb=short -p no:randomly"
    packaging_test = _read("tests/test_model_build_catalog.py")
    assert 'env={**os.environ, "UV_OFFLINE": "1"}' in packaging_test
