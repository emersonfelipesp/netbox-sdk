#!/usr/bin/env python3
"""Compare a live NetBox ``/api/status/`` report to the exact CI matrix pin."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def allowed_live_status_versions(expected: str) -> frozenset[str]:
    """Return the sole status string accepted for a matrix pin."""

    pin = expected.removeprefix("v")
    parts = pin.split(".")
    if (
        len(parts) < 2
        or not all(part.isdigit() for part in parts[:2])
        or (int(parts[0]), int(parts[1])) < (4, 7)
    ):
        return frozenset()
    return frozenset({"4.8.0" if pin == "4.8.0-beta1" else pin})


def live_status_matches(expected: str, reported: str, full_version: str | None = None) -> bool:
    """Return whether ``reported`` exactly matches the normalized pin."""

    if reported not in allowed_live_status_versions(expected):
        return False
    if expected.removeprefix("v") == "4.8.0-beta1":
        # The pinned Docker build exposes the prerelease designation only here.
        return full_version == "4.8.0-beta1-Docker-5.1.2"
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expected", required=True)
    parser.add_argument("--status-file", type=Path, required=True)
    args = parser.parse_args(argv)
    status = json.loads(args.status_file.read_text(encoding="utf-8"))
    reported = status.get("netbox-version")
    expected = args.expected.removeprefix("v")
    print(f"NetBox API status: {reported} (expected {expected})")
    if not live_status_matches(args.expected, str(reported), status.get("netbox-full-version")):
        print(
            f"Live job expected NetBox {expected}; /api/status/ reported {reported!r}",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
