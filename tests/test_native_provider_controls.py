"""Fresh-process native provider controls and selected-provider privacy contracts."""

import os
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.mark.parametrize(
    "mode",
    [
        "disabled-flags",
        "auto",
        "none",
        "empty",
        "absent",
        "trace-off",
        "logs-off",
        "metrics-off",
        "fallback",
        "caller",
        "global-caller",
        "client",
        "explicit-client",
        "callbacks",
    ],
)
def test_native_provider_controls(mode: str) -> None:
    """Exercise real application lifespan in an isolated process."""
    env = {key: value for key, value in os.environ.items() if not key.startswith("OTEL_")}
    env.pop("NETBOX_TOKEN", None)
    env.pop("NETBOX_URL", None)
    result = subprocess.run(
        [sys.executable, str(Path(__file__).with_name("native_provider_controls_probe.py")), mode],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert f"verified: {mode}" in result.stdout


@pytest.mark.parametrize("selection", ["explicit", "global", "raw"])
def test_empty_caller_loopback_export(selection: str) -> None:
    """Decode actual HTTP/WebSocket signal exports with manual caller ownership."""
    env = {key: value for key, value in os.environ.items() if not key.startswith("OTEL_")}
    env.pop("NETBOX_TOKEN", None)
    env.pop("NETBOX_URL", None)
    result = subprocess.run(
        [sys.executable, str(Path(__file__).with_name("native_empty_caller_probe.py")), selection],
        env=env,
        capture_output=True,
        text=True,
        timeout=90,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert f"verified: empty caller {selection}" in result.stdout
