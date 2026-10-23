"""Prevent concurrent Gitea jobs from pruning the offline wheel build cache."""

from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest
import yaml

WORKFLOW = Path(__file__).resolve().parents[1] / ".gitea/workflows/ci.yml"
CACHE = "${{ runner.temp }}/netbox-sdk-uv-${{ github.run_id }}-${{ github.run_attempt }}-${{ github.job }}"
pytestmark = pytest.mark.suite_sdk


def _workflow() -> dict[str, Any]:
    value = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    assert isinstance(value, dict)
    return value


def _assert_isolated_cache(job: dict[str, Any]) -> None:
    setup = next(
        step for step in job["steps"] if step.get("uses", "").startswith("astral-sh/setup-uv@")
    )
    assert setup["with"]["cache-local-path"] == CACHE
    assert setup["with"]["enable-cache"] is True
    assert setup["with"].get("prune-cache", True) is True


@pytest.mark.parametrize("name", ["static", "full-tests", "security", "docs-package"])
def test_every_job_owns_an_isolated_mutable_uv_cache(name: str) -> None:
    _assert_isolated_cache(_workflow()["jobs"][name])


@pytest.mark.parametrize(
    "cache",
    [
        "/home/runner/.cache/uv",
        "${{ runner.temp }}/uv",
        "${{ runner.temp }}/uv-${{ github.run_id }}",
        "${{ runner.temp }}/uv-${{ github.run_id }}-${{ github.job }}",
        "${{ runner.temp }}/uv-${{ github.run_attempt }}-${{ github.job }}",
        "${{ runner.temp }}/uv-${{ github.run_id }}-${{ github.run_attempt }}",
    ],
)
def test_policy_rejects_shared_or_incomplete_cache_identity(cache: str) -> None:
    job = deepcopy(_workflow()["jobs"]["full-tests"])
    setup = next(
        step for step in job["steps"] if step.get("uses", "").startswith("astral-sh/setup-uv@")
    )
    setup["with"]["cache-local-path"] = cache
    with pytest.raises(AssertionError):
        _assert_isolated_cache(job)


@pytest.mark.parametrize("setting", ["enable-cache", "prune-cache"])
def test_policy_rejects_disabling_cache_or_normal_pruning(setting: str) -> None:
    job = deepcopy(_workflow()["jobs"]["full-tests"])
    setup = next(
        step for step in job["steps"] if step.get("uses", "").startswith("astral-sh/setup-uv@")
    )
    setup["with"][setting] = False
    with pytest.raises(AssertionError):
        _assert_isolated_cache(job)


def test_complete_suite_preserves_timeout_priming_and_automatic_workers() -> None:
    job = _workflow()["jobs"]["full-tests"]
    suite = next(
        step for step in job["steps"] if step["name"] == "Run the complete offline mocked suite"
    )
    prime = next(
        step
        for step in job["steps"]
        if step["name"] == "Prime isolated offline wheel build dependencies"
    )
    assert job["timeout-minutes"] == 45
    assert "PYTEST_XDIST_AUTO_NUM_WORKERS" not in job.get("env", {})
    assert "PYTEST_XDIST_AUTO_NUM_WORKERS" not in suite.get("env", {})
    assert suite["run"] == "uv run --locked pytest -v --tb=short -p no:randomly"
    assert prime["run"] == (
        "uv run --isolated --no-project --with setuptools==83.0.0 --with wheel==0.46.2 "
        "python -c 'import setuptools, wheel'"
    )
