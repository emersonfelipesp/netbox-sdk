"""Compare local distributions with a Python package registry before upload.

The local directory must contain exactly one wheel and one source distribution
for the requested package and version. Existing filenames are accepted only
when their published SHA-256 digest matches the local artifact. Approved files
are copied into a fresh upload directory so Twine never consumes an unchecked
``dist/*`` glob or needs ``--skip-existing``. TestPyPI's published wheel URL is
exposed for an exact post-upload installation smoke test. PyPI uses the same
closed-set/hash checks so a partial production upload can resume safely.

A registry's JSON API can lag an accepted upload by minutes. Post-upload
verification may therefore pass ``--propagation-timeout``: until that
monotonic deadline, which covers request time as well as pauses, the read is
repeated with a bounded exponential backoff while, and only while, required
artifacts are not visible yet or the request fails transiently (connection
error, timeout, truncated response, HTTP 429 or 5xx). A digest mismatch, an unexpected artifact,
malformed metadata or any other HTTP status still fails on the first read, and
a state that is still unobservable when the window closes fails the run.
"""

from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import math
import os
import re
import shutil
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from packaging.utils import (
    InvalidSdistFilename,
    InvalidWheelFilename,
    canonicalize_name,
    parse_sdist_filename,
    parse_wheel_filename,
)
from packaging.version import InvalidVersion, Version

TESTPYPI_JSON_BASE = "https://test.pypi.org/pypi"
TESTPYPI_FILE_HOST = "test-files.pythonhosted.org"
PYPI_JSON_BASE = "https://pypi.org/pypi"
PYPI_FILE_HOST = "files.pythonhosted.org"
REGISTRIES = {
    "testpypi": ("TestPyPI", TESTPYPI_JSON_BASE, TESTPYPI_FILE_HOST),
    "pypi": ("PyPI", PYPI_JSON_BASE, PYPI_FILE_HOST),
}
PROPAGATION_INITIAL_DELAY_SECONDS = 5.0
PROPAGATION_MAX_DELAY_SECONDS = 60.0
PROPAGATION_MAX_TIMEOUT_SECONDS = 1800.0
REQUEST_TIMEOUT_SECONDS = 30.0
MIN_REQUEST_TIMEOUT_SECONDS = 5.0
# Module-level indirection so tests can substitute a fake clock for the CLI.
_sleep = time.sleep
_monotonic = time.monotonic


TRANSIENT_HTTP_STATUSES = frozenset({429, 500, 502, 503, 504})


class ArtifactsNotYetPublished(RuntimeError):
    """Required artifacts are absent from the registry's current metadata."""


class RegistryTemporarilyUnavailable(RuntimeError):
    """The metadata request failed in transport or with a retryable server status."""


RETRYABLE_VERIFICATION_ERRORS = (ArtifactsNotYetPublished, RegistryTemporarilyUnavailable)


@dataclass(frozen=True)
class PublishedArtifact:
    sha256: str
    url: str


def artifact_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def upload_manifest_path(upload_dir: Path) -> Path:
    """Return the manifest path adjacent to, but outside, the upload directory."""
    return Path(f"{upload_dir}.manifest.json")


def _validated_artifact_url(
    value: object,
    *,
    registry_name: str = "TestPyPI",
    file_host: str = TESTPYPI_FILE_HOST,
) -> str:
    url = str(value)
    parsed = urllib.parse.urlsplit(url)
    if "\r" in url or "\n" in url:
        raise RuntimeError(f"{registry_name} returned an artifact URL containing a line break")
    if parsed.scheme != "https" or parsed.netloc != file_host or parsed.query or parsed.fragment:
        raise RuntimeError(f"{registry_name} returned an unexpected artifact URL: {url!r}")
    return url


def _hash_bound_artifact_url(
    artifact: PublishedArtifact,
    *,
    registry_name: str,
    file_host: str,
) -> str:
    url = _validated_artifact_url(
        artifact.url,
        registry_name=registry_name,
        file_host=file_host,
    )
    return f"{url}#sha256={artifact.sha256}"


def published_artifacts(
    payload: dict[str, Any],
    *,
    registry_name: str = "TestPyPI",
    file_host: str = TESTPYPI_FILE_HOST,
) -> dict[str, PublishedArtifact]:
    artifacts: dict[str, PublishedArtifact] = {}
    urls = payload.get("urls")
    if not isinstance(urls, list):
        raise RuntimeError(f"{registry_name} release metadata does not contain an artifact list")
    for row in urls:
        if not isinstance(row, dict):
            raise RuntimeError(f"{registry_name} returned a malformed artifact entry")
        filename = str(row.get("filename", ""))
        digests = row.get("digests")
        sha256 = str(digests.get("sha256", "")) if isinstance(digests, dict) else ""
        if not filename or re.fullmatch(r"[0-9a-fA-F]{64}", sha256) is None:
            raise RuntimeError(f"{registry_name} returned incomplete artifact provenance")
        artifact = PublishedArtifact(
            sha256=sha256.lower(),
            url=_validated_artifact_url(
                row.get("url", ""),
                registry_name=registry_name,
                file_host=file_host,
            ),
        )
        previous = artifacts.setdefault(filename, artifact)
        if previous != artifact:
            raise RuntimeError(f"{registry_name} returned conflicting records for {filename}")
    return artifacts


def fetch_published_artifacts(
    package: str,
    version: str,
    *,
    registry: str = "testpypi",
    request_timeout: float = REQUEST_TIMEOUT_SECONDS,
) -> dict[str, PublishedArtifact]:
    registry_name, json_base, file_host = REGISTRIES[registry]
    package_path = urllib.parse.quote(package, safe="")
    version_path = urllib.parse.quote(version, safe="")
    request = urllib.request.Request(
        f"{json_base}/{package_path}/{version_path}/json",
        headers={"User-Agent": "netbox-sdk-release-verifier/1"},
    )
    try:
        with urllib.request.urlopen(request, timeout=request_timeout) as response:
            payload = json.load(response)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return {}
        message = f"{registry_name} metadata request failed with HTTP {exc.code}"
        if exc.code in TRANSIENT_HTTP_STATUSES:
            raise RegistryTemporarilyUnavailable(message) from exc
        raise RuntimeError(message) from exc
    except (OSError, http.client.HTTPException) as exc:
        # OSError covers refused and reset connections and socket timeouts;
        # HTTPException covers responses cut short, such as IncompleteRead.
        raise RegistryTemporarilyUnavailable(f"{registry_name} metadata request failed") from exc
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"{registry_name} returned unparseable release metadata") from exc
    if not isinstance(payload, dict):
        raise RuntimeError(f"{registry_name} returned malformed release metadata")
    return published_artifacts(
        payload,
        registry_name=registry_name,
        file_host=file_host,
    )


def validate_local_artifacts(
    dist_dir: Path,
    *,
    package: str,
    version: str,
) -> tuple[Path, Path]:
    """Return the exact wheel/sdist pair after validating its identity."""
    if not dist_dir.is_dir():
        raise RuntimeError(f"Distribution directory does not exist: {dist_dir}")
    try:
        expected_version = Version(version)
    except InvalidVersion as exc:
        raise RuntimeError(f"Invalid expected package version: {version!r}") from exc
    expected_package = canonicalize_name(package)

    entries = sorted(dist_dir.iterdir())
    invalid_entries = [
        path.name
        for path in entries
        if path.is_symlink()
        or not path.is_file()
        or not (path.name.endswith(".whl") or path.name.endswith(".tar.gz"))
    ]
    if invalid_entries:
        names = ", ".join(invalid_entries)
        raise RuntimeError(f"Distribution directory contains unexpected entries: {names}")

    wheels = [path for path in entries if path.name.endswith(".whl")]
    sdists = [path for path in entries if path.name.endswith(".tar.gz")]
    if len(wheels) != 1 or len(sdists) != 1 or len(entries) != 2:
        raise RuntimeError(
            "Distribution directory must contain exactly one wheel and one source distribution; "
            f"found wheels={len(wheels)}, sdists={len(sdists)}, total={len(entries)}"
        )

    wheel = wheels[0]
    sdist = sdists[0]
    try:
        wheel_package, wheel_version, _, _ = parse_wheel_filename(wheel.name)
    except InvalidWheelFilename as exc:
        raise RuntimeError(f"Invalid wheel filename: {wheel.name}") from exc
    try:
        sdist_package, sdist_version = parse_sdist_filename(sdist.name)
    except InvalidSdistFilename as exc:
        raise RuntimeError(f"Invalid source distribution filename: {sdist.name}") from exc

    identities = (
        ("wheel", canonicalize_name(str(wheel_package)), wheel_version),
        ("source distribution", canonicalize_name(str(sdist_package)), sdist_version),
    )
    for artifact_type, artifact_package, artifact_version in identities:
        if artifact_package != expected_package or artifact_version != expected_version:
            raise RuntimeError(
                f"Local {artifact_type} identity mismatch: "
                f"got {artifact_package}=={artifact_version}, "
                f"expected {expected_package}=={expected_version}"
            )
    return wheel, sdist


def prepare_upload(
    dist_dir: Path,
    upload_dir: Path,
    published: dict[str, PublishedArtifact],
    *,
    package: str,
    version: str,
    require_published: bool = False,
    registry_name: str = "TestPyPI",
    file_host: str = TESTPYPI_FILE_HOST,
) -> tuple[list[Path], str | None]:
    artifacts = sorted(validate_local_artifacts(dist_dir, package=package, version=version))
    local_names = {artifact.name for artifact in artifacts}
    unexpected = sorted(set(published) - local_names)
    if unexpected:
        names = ", ".join(unexpected)
        raise RuntimeError(f"{registry_name} exposed unexpected artifact(s): {names}")
    missing: list[Path] = []
    wheel_url: str | None = None
    for artifact in artifacts:
        local_sha256 = artifact_sha256(artifact)
        remote = published.get(artifact.name)
        if remote is None:
            missing.append(artifact)
            continue
        _validated_artifact_url(
            remote.url,
            registry_name=registry_name,
            file_host=file_host,
        )
        if remote.sha256 != local_sha256:
            raise RuntimeError(
                f"Published {registry_name} artifact hash mismatch for {artifact.name}: "
                f"local={local_sha256}, published={remote.sha256}"
            )
        if artifact.name.endswith(".whl"):
            wheel_url = _hash_bound_artifact_url(
                remote,
                registry_name=registry_name,
                file_host=file_host,
            )

    if require_published and missing:
        names = ", ".join(path.name for path in missing)
        raise ArtifactsNotYetPublished(f"{registry_name} is missing uploaded artifact(s): {names}")
    if require_published and wheel_url is None:
        raise RuntimeError(f"{registry_name} did not expose the uploaded wheel")
    if upload_dir.exists():
        raise RuntimeError(f"Upload directory must not already exist: {upload_dir}")
    manifest_path = upload_manifest_path(upload_dir)
    if manifest_path.exists():
        raise RuntimeError(f"Upload manifest must not already exist: {manifest_path}")
    upload_dir.mkdir(parents=True)
    manifest_artifacts: dict[str, str] = {}
    for artifact in missing:
        expected_sha256 = artifact_sha256(artifact)
        destination = upload_dir / artifact.name
        shutil.copy2(artifact, destination)
        copied_sha256 = artifact_sha256(destination)
        if copied_sha256 != expected_sha256:
            raise RuntimeError(f"Copied upload artifact hash mismatch for {artifact.name}")
        manifest_artifacts[artifact.name] = expected_sha256
    manifest = {
        "package": canonicalize_name(package),
        "version": str(Version(version)),
        "artifacts": manifest_artifacts,
    }
    manifest_path.write_text(json.dumps(manifest, sort_keys=True) + "\n", encoding="utf-8")
    return missing, wheel_url


def propagation_delay(retry: int) -> float:
    """Return the doubling, capped pause before retry number ``retry`` (from 1)."""
    return min(
        PROPAGATION_INITIAL_DELAY_SECONDS * 2 ** (retry - 1),
        PROPAGATION_MAX_DELAY_SECONDS,
    )


def verify_published_with_propagation_wait(
    dist_dir: Path,
    upload_dir: Path,
    *,
    package: str,
    version: str,
    registry: str,
    timeout: float,
    fetch: Callable[..., dict[str, PublishedArtifact]] = fetch_published_artifacts,
    sleep: Callable[[float], None] | None = None,
    clock: Callable[[], float] | None = None,
) -> tuple[list[Path], str | None]:
    """Require the published set, re-reading only while it is not observable yet.

    Only absent artifacts and transient transport failures (connection errors,
    timeouts, truncated responses, HTTP 429 and 5xx) are retried. A digest
    mismatch, an unexpected artifact, malformed metadata and any other HTTP
    status propagate from the read that observed them.

    ``timeout`` is a monotonic deadline that covers requests as well as pauses:
    each pause is cut to the time left, each request's socket timeout is cut to
    the time left (never below ``MIN_REQUEST_TIMEOUT_SECONDS``), and the
    deadline is checked before every retry, so no read starts once it has
    passed, even if a pause overran. The last retryable error is then raised
    with the read count, so an exhausted wait never passes. A zero window
    performs exactly one read.

    The deadline bounds when reads start, not the verdict of a read already in
    flight: a read that started before the deadline may complete up to its
    socket timeout later (at most ``MIN_REQUEST_TIMEOUT_SECONDS`` past the
    deadline per socket operation), and its result is judged on its content.
    A complete set whose digests match is accepted; rejecting it only because
    it arrived late would report a correct publication as failed, which is
    the failure this wait exists to remove.
    """
    pause = _sleep if sleep is None else sleep
    now = _monotonic if clock is None else clock
    registry_name, _, file_host = REGISTRIES[registry]
    deadline = now() + timeout
    last_error: ArtifactsNotYetPublished | RegistryTemporarilyUnavailable | None = None
    read = 0
    while True:
        remaining = deadline - now()
        if last_error is not None and remaining <= 0:
            raise type(last_error)(
                f"{last_error} (still failing after {read} read(s) "
                f"within a {timeout:g}s propagation window)"
            ) from last_error
        read += 1
        request_timeout = max(MIN_REQUEST_TIMEOUT_SECONDS, min(REQUEST_TIMEOUT_SECONDS, remaining))
        try:
            published = fetch(package, version, registry=registry, request_timeout=request_timeout)
            return prepare_upload(
                dist_dir,
                upload_dir,
                published,
                package=package,
                version=version,
                require_published=True,
                registry_name=registry_name,
                file_host=file_host,
            )
        except RETRYABLE_VERIFICATION_ERRORS as exc:
            last_error = exc
        remaining = deadline - now()
        if remaining > 0:
            delay = min(propagation_delay(read), remaining)
            print(
                f"{last_error}; read {read}, {remaining:.0f}s left, retrying in {delay:g}s",
                file=sys.stderr,
                flush=True,
            )
            pause(delay)


def _propagation_timeout(value: str) -> float:
    try:
        seconds = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be a number of seconds") from exc
    if not math.isfinite(seconds) or not 0 <= seconds <= PROPAGATION_MAX_TIMEOUT_SECONDS:
        raise argparse.ArgumentTypeError(
            f"must be between 0 and {PROPAGATION_MAX_TIMEOUT_SECONDS:g} seconds"
        )
    return seconds


def validate_approved_upload(
    dist_dir: Path,
    upload_dir: Path,
    *,
    package: str,
    version: str,
) -> list[Path]:
    """Revalidate a manifest-bound staging directory immediately before upload."""
    artifacts = sorted(validate_local_artifacts(dist_dir, package=package, version=version))
    sources = {artifact.name: artifact for artifact in artifacts}
    manifest_path = upload_manifest_path(upload_dir)
    if manifest_path.is_symlink() or not manifest_path.is_file():
        raise RuntimeError(f"Approved upload manifest is missing or unsafe: {manifest_path}")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError("Approved upload manifest is unreadable") from exc
    if not isinstance(manifest, dict):
        raise RuntimeError("Approved upload manifest is malformed")
    expected_identity = (canonicalize_name(package), str(Version(version)))
    if (manifest.get("package"), manifest.get("version")) != expected_identity:
        raise RuntimeError("Approved upload manifest package/version mismatch")
    manifest_artifacts = manifest.get("artifacts")
    if not isinstance(manifest_artifacts, dict) or any(
        not isinstance(name, str)
        or not isinstance(digest, str)
        or re.fullmatch(r"[0-9a-f]{64}", digest) is None
        for name, digest in manifest_artifacts.items()
    ):
        raise RuntimeError("Approved upload manifest artifact set is malformed")
    if upload_dir.is_symlink() or not upload_dir.is_dir():
        raise RuntimeError(f"Approved upload directory is missing or unsafe: {upload_dir}")
    entries = sorted(upload_dir.iterdir())
    entry_names = {entry.name for entry in entries}
    if entry_names != set(manifest_artifacts):
        raise RuntimeError("Approved upload directory does not match its manifest")
    for entry in entries:
        if entry.is_symlink() or not entry.is_file() or entry.name not in sources:
            raise RuntimeError(f"Approved upload artifact is unsafe: {entry.name}")
        expected_sha256 = manifest_artifacts[entry.name]
        if artifact_sha256(sources[entry.name]) != expected_sha256:
            raise RuntimeError(f"Source artifact changed after approval: {entry.name}")
        if artifact_sha256(entry) != expected_sha256:
            raise RuntimeError(f"Approved upload artifact hash mismatch: {entry.name}")
    return entries


def _write_actions_outputs(*, upload_required: bool, wheel_url: str | None) -> None:
    output_path = os.environ.get("GITHUB_OUTPUT")
    if not output_path:
        return
    with Path(output_path).open("a", encoding="utf-8") as stream:
        stream.write(f"upload_required={'true' if upload_required else 'false'}\n")
        stream.write(f"wheel_url={wheel_url or ''}\n")


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser()
    parser.add_argument("--package", required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--dist-dir", type=Path, required=True)
    parser.add_argument("--upload-dir", type=Path)
    parser.add_argument("--require-published", action="store_true")
    parser.add_argument(
        "--propagation-timeout",
        type=_propagation_timeout,
        default=0.0,
        help="with --require-published, re-read for up to this many seconds while "
        "the required artifact set is not observable yet",
    )
    parser.add_argument("--registry", choices=sorted(REGISTRIES), default="testpypi")
    parser.add_argument("--validate-only", action="store_true")
    parser.add_argument("--verify-upload-dir", action="store_true")
    return parser


def _uses_registry_options(args: argparse.Namespace) -> bool:
    return bool(args.require_published or args.registry != "testpypi" or args.propagation_timeout)


def _run_validate_only(parser: argparse.ArgumentParser, args: argparse.Namespace) -> int:
    if args.upload_dir is not None or args.verify_upload_dir or _uses_registry_options(args):
        parser.error("--validate-only cannot be combined with upload options")
    wheel, sdist = validate_local_artifacts(
        args.dist_dir,
        package=args.package,
        version=args.version,
    )
    print(f"local artifacts passed: wheel={wheel.name}, sdist={sdist.name}")
    return 0


def _run_verify_upload_dir(parser: argparse.ArgumentParser, args: argparse.Namespace) -> int:
    if _uses_registry_options(args):
        parser.error("--verify-upload-dir cannot be combined with registry options")
    approved = validate_approved_upload(
        args.dist_dir,
        args.upload_dir,
        package=args.package,
        version=args.version,
    )
    print("approved upload passed: " + ", ".join(path.name for path in approved))
    return 0


def _run_registry_comparison(parser: argparse.ArgumentParser, args: argparse.Namespace) -> int:
    if args.propagation_timeout and not args.require_published:
        parser.error("--propagation-timeout requires --require-published")
    if args.require_published:
        missing, wheel_url = verify_published_with_propagation_wait(
            args.dist_dir,
            args.upload_dir,
            package=args.package,
            version=args.version,
            registry=args.registry,
            timeout=args.propagation_timeout,
        )
    else:
        registry_name, _, file_host = REGISTRIES[args.registry]
        missing, wheel_url = prepare_upload(
            args.dist_dir,
            args.upload_dir,
            fetch_published_artifacts(args.package, args.version, registry=args.registry),
            package=args.package,
            version=args.version,
            registry_name=registry_name,
            file_host=file_host,
        )
    _write_actions_outputs(upload_required=bool(missing), wheel_url=wheel_url)
    return 0


def main() -> int:
    parser = _build_parser()
    args = parser.parse_args()
    if args.validate_only:
        return _run_validate_only(parser, args)
    if args.upload_dir is None:
        parser.error("--upload-dir is required unless --validate-only is used")
    if args.verify_upload_dir:
        return _run_verify_upload_dir(parser, args)
    return _run_registry_comparison(parser, args)


if __name__ == "__main__":
    sys.exit(main())
