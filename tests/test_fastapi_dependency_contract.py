"""The public floor and genuinely produced latest lock have separate roles."""

import tomllib
from pathlib import Path

import pytest

pytestmark = pytest.mark.suite_sdk
ROOT = Path(__file__).resolve().parents[1]


def test_public_fastapi_floor_and_latest_lock() -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())
    optional = project["project"]["optional-dependencies"]
    groups = [optional[name] for name in ("mock", "all", "dev")]
    groups.append(project["dependency-groups"]["dev"])
    for dependencies in groups:
        assert "fastapi[standard]>=0.142.2" in dependencies
    lock = tomllib.loads((ROOT / "uv.lock").read_text())
    fastapi = [row for row in lock["package"] if row["name"] == "fastapi"]
    assert len(fastapi) == 1
    assert fastapi[0]["version"] == "0.143.0"
    assert (
        "locked development verification targets FastAPI 0.143.0"
        in (ROOT / "MAINTAINERS.md").read_text()
    )
