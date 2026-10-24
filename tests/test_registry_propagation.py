"""Registry propagation wait for post-upload verification, driven by a fake index.

The fake index is a loopback HTTP server that speaks the PyPI JSON API shape.
Each test scripts what the index returns on each read, so the tests exercise
the real request, parsing and verification path rather than a stubbed fetch.
A fake monotonic clock replaces wall time: pauses advance it, and a scripted
reply can advance it too, which simulates a slow request.
"""

from __future__ import annotations

import hashlib
import json
import socket
import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from scripts import prepare_testpypi_upload as registry_module
from scripts.prepare_testpypi_upload import (
    MIN_REQUEST_TIMEOUT_SECONDS,
    REQUEST_TIMEOUT_SECONDS,
    RETRYABLE_VERIFICATION_ERRORS,
    ArtifactsNotYetPublished,
    PublishedArtifact,
    RegistryTemporarilyUnavailable,
    main,
    propagation_delay,
    verify_published_with_propagation_wait,
)

pytestmark = pytest.mark.suite_sdk
PACKAGE = "netbox-sdk"
VERSION = "0.0.11"
WHEEL = "netbox_sdk-0.0.11-py3-none-any.whl"
SDIST = "netbox_sdk-0.0.11.tar.gz"


@dataclass
class FakeClock:
    now: float = 0.0
    sleeps: list[float] = field(default_factory=list)

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


@dataclass(frozen=True)
class Reply:
    status: int
    body: dict[str, object] | None = None
    cost: float = 0.0
    truncated: bool = False


@dataclass
class FakeIndex:
    """Scripted PyPI JSON API: one reply per read, the last one repeats."""

    replies: list[Reply]
    clock: FakeClock
    paths: list[str] = field(default_factory=list)
    started_at: list[float] = field(default_factory=list)

    def next_reply(self, path: str) -> Reply:
        self.paths.append(path)
        self.started_at.append(self.clock.now)
        reply = self.replies[min(len(self.paths), len(self.replies)) - 1]
        self.clock.now += reply.cost
        return reply


def _row(name: str, digest: str, host: str = "test-files.pythonhosted.org") -> dict[str, object]:
    return {
        "filename": name,
        "digests": {"sha256": digest},
        "url": f"https://{host}/packages/{name}",
    }


def _payload(*rows: dict[str, object]) -> dict[str, object]:
    return {"urls": list(rows)}


@pytest.fixture
def dist(tmp_path: Path) -> Path:
    directory = tmp_path / "dist"
    directory.mkdir()
    (directory / WHEEL).write_bytes(b"wheel")
    (directory / SDIST).write_bytes(b"sdist")
    return directory


def _digest(dist: Path, name: str) -> str:
    return hashlib.sha256((dist / name).read_bytes()).hexdigest()


def _complete(dist: Path, host: str = "test-files.pythonhosted.org") -> dict[str, object]:
    return _payload(
        _row(WHEEL, _digest(dist, WHEEL), host=host),
        _row(SDIST, _digest(dist, SDIST), host=host),
    )


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> FakeClock:
    fake = FakeClock()
    monkeypatch.setattr(registry_module, "_sleep", fake.sleep)
    monkeypatch.setattr(registry_module, "_monotonic", fake.monotonic)
    return fake


def _route_registries_to(monkeypatch: pytest.MonkeyPatch, base: str) -> None:
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    for name in ("HTTP_PROXY", "http_proxy", "HTTPS_PROXY", "https_proxy", "ALL_PROXY"):
        monkeypatch.delenv(name, raising=False)
    registries = {
        key: (name, base, host) for key, (name, _, host) in registry_module.REGISTRIES.items()
    }
    monkeypatch.setattr(registry_module, "REGISTRIES", registries)


@pytest.fixture
def serve(
    monkeypatch: pytest.MonkeyPatch, clock: FakeClock
) -> Iterator[Callable[[list[Reply]], FakeIndex]]:
    servers: list[ThreadingHTTPServer] = []

    def start(replies: list[Reply]) -> FakeIndex:
        index = FakeIndex(replies, clock)

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802 - http.server API
                reply = index.next_reply(self.path)
                encoded = b"" if reply.body is None else json.dumps(reply.body).encode()
                declared = len(encoded) + (64 if reply.truncated else 0)
                self.send_response(reply.status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(declared))
                self.end_headers()
                self.wfile.write(encoded)

            def log_message(self, format: str, *args: object) -> None:  # noqa: A002
                return

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        servers.append(server)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        _route_registries_to(monkeypatch, f"http://127.0.0.1:{server.server_address[1]}/pypi")
        return index

    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


def _verify(dist: Path, tmp_path: Path, *, registry: str = "testpypi", timeout: float = 600.0):
    return verify_published_with_propagation_wait(
        dist,
        tmp_path / "verified",
        package=PACKAGE,
        version=VERSION,
        registry=registry,
        timeout=timeout,
    )


def _run_cli(dist: Path, tmp_path: Path, *extra: str) -> int:
    argv = [
        "prepare_testpypi_upload.py",
        "--package",
        PACKAGE,
        "--version",
        VERSION,
        "--dist-dir",
        str(dist),
        "--upload-dir",
        str(tmp_path / "verified"),
        *extra,
    ]
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr("sys.argv", argv)
        return main()


def test_propagation_delay_doubles_and_caps() -> None:
    delays = [propagation_delay(retry) for retry in range(1, 8)]
    assert delays == [5.0, 10.0, 20.0, 40.0, 60.0, 60.0, 60.0]


def test_delayed_testpypi_index_completes_without_intervention(
    dist: Path, tmp_path: Path, serve: Callable[[list[Reply]], FakeIndex], clock: FakeClock
) -> None:
    index = serve([Reply(404), Reply(404), Reply(200, _complete(dist))])
    output = tmp_path / "github-output"

    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("GITHUB_OUTPUT", str(output))
        exit_code = _run_cli(dist, tmp_path, "--require-published", "--propagation-timeout", "600")

    assert exit_code == 0
    assert index.paths == [f"/pypi/{PACKAGE}/{VERSION}/json"] * 3
    assert clock.sleeps == [5.0, 10.0]
    outputs = output.read_text(encoding="utf-8")
    assert "upload_required=false" in outputs
    assert f"/{WHEEL}#sha256={_digest(dist, WHEEL)}" in outputs
    assert list((tmp_path / "verified").iterdir()) == []


def test_partially_visible_set_waits_for_the_missing_artifact(
    dist: Path, tmp_path: Path, serve: Callable[[list[Reply]], FakeIndex], clock: FakeClock
) -> None:
    wheel_only = _payload(_row(WHEEL, _digest(dist, WHEEL)))
    index = serve([Reply(200, wheel_only), Reply(200, _complete(dist))])

    missing, wheel_url = _verify(dist, tmp_path)

    assert missing == []
    assert wheel_url is not None
    assert len(index.paths) == 2
    assert clock.sleeps == [5.0]


def test_always_missing_artifact_fails_at_the_deadline(
    dist: Path, tmp_path: Path, serve: Callable[[list[Reply]], FakeIndex], clock: FakeClock
) -> None:
    index = serve([Reply(404)])

    with pytest.raises(ArtifactsNotYetPublished, match="still failing after"):
        _verify(dist, tmp_path, timeout=120)

    assert clock.sleeps == [5.0, 10.0, 20.0, 40.0, 45.0]
    assert clock.now == pytest.approx(120)
    assert index.started_at == [0.0, 5.0, 15.0, 35.0, 75.0]
    assert not (tmp_path / "verified").exists()


def test_slow_requests_count_against_the_deadline(
    dist: Path, tmp_path: Path, serve: Callable[[list[Reply]], FakeIndex], clock: FakeClock
) -> None:
    index = serve([Reply(503, {"message": "busy"}, cost=REQUEST_TIMEOUT_SECONDS)])

    with pytest.raises(RegistryTemporarilyUnavailable, match="still failing after"):
        _verify(dist, tmp_path, timeout=120)

    # Each read costs 30 s, so reads start at 0, 35 and 75; the last pause is
    # cut to the 15 s left, and no read starts at or after the deadline.
    assert index.started_at == [0.0, 35.0, 75.0]
    assert clock.sleeps == [5.0, 10.0, 15.0]
    assert clock.now == pytest.approx(120)


def test_request_timeout_is_cut_to_the_time_left(dist: Path, tmp_path: Path) -> None:
    fake = FakeClock()
    timeouts: list[float] = []

    def fetch(
        package: str, version: str, *, registry: str, request_timeout: float
    ) -> dict[str, PublishedArtifact]:
        timeouts.append(request_timeout)
        fake.now += 25
        return {}

    with pytest.raises(ArtifactsNotYetPublished):
        verify_published_with_propagation_wait(
            dist,
            tmp_path / "verified",
            package=PACKAGE,
            version=VERSION,
            registry="testpypi",
            timeout=40,
            fetch=fetch,
            sleep=fake.sleep,
            clock=fake.monotonic,
        )

    # First read: full timeout; it ends at 25 s, pause 5 s; the second read
    # starts with 10 s left and ends after the deadline.
    assert timeouts == [REQUEST_TIMEOUT_SECONDS, 10.0]
    assert fake.sleeps == [5.0]


@pytest.mark.parametrize("overrun", [0.0, 0.25], ids=["exact-expiry", "overslept"])
def test_no_read_starts_once_the_deadline_has_passed(
    dist: Path, tmp_path: Path, overrun: float
) -> None:
    fake = FakeClock()
    reads: list[float] = []
    complete = {
        WHEEL: PublishedArtifact(
            sha256=_digest(dist, WHEEL),
            url=f"https://test-files.pythonhosted.org/packages/{WHEEL}",
        ),
        SDIST: PublishedArtifact(
            sha256=_digest(dist, SDIST),
            url=f"https://test-files.pythonhosted.org/packages/{SDIST}",
        ),
    }

    def fetch(
        package: str, version: str, *, registry: str, request_timeout: float
    ) -> dict[str, PublishedArtifact]:
        reads.append(fake.now)
        # The set becomes visible only after the window; reading it then
        # would certify a state the window never observed.
        return {} if len(reads) == 1 else complete

    def sleep(seconds: float) -> None:
        fake.sleep(seconds + overrun)

    with pytest.raises(ArtifactsNotYetPublished, match="after 1 read"):
        verify_published_with_propagation_wait(
            dist,
            tmp_path / "verified",
            package=PACKAGE,
            version=VERSION,
            registry="testpypi",
            timeout=5,
            fetch=fetch,
            sleep=sleep,
            clock=fake.monotonic,
        )

    assert reads == [0.0]


def test_read_in_flight_at_the_deadline_is_judged_on_its_content(
    dist: Path, tmp_path: Path, serve: Callable[[list[Reply]], FakeIndex], clock: FakeClock
) -> None:
    # The second read starts at 5 s inside a 6 s window and completes at 9 s.
    # Its verified, digest-matching set is accepted: the deadline bounds when
    # reads start, and a correct publication must not be reported as failed.
    index = serve([Reply(404, cost=0.0), Reply(200, _complete(dist), cost=4.0)])

    missing, wheel_url = _verify(dist, tmp_path, timeout=6)

    assert missing == []
    assert wheel_url is not None
    assert index.started_at == [0.0, 5.0]
    assert clock.now == pytest.approx(9.0)


def test_request_timeout_never_drops_below_the_floor(dist: Path, tmp_path: Path) -> None:
    timeouts: list[float] = []

    def fetch(
        package: str, version: str, *, registry: str, request_timeout: float
    ) -> dict[str, PublishedArtifact]:
        timeouts.append(request_timeout)
        return {}

    with pytest.raises(ArtifactsNotYetPublished, match="after 1 read"):
        verify_published_with_propagation_wait(
            dist,
            tmp_path / "verified",
            package=PACKAGE,
            version=VERSION,
            registry="testpypi",
            timeout=0,
            fetch=fetch,
            sleep=lambda seconds: None,
            clock=lambda: 0.0,
        )

    assert timeouts == [MIN_REQUEST_TIMEOUT_SECONDS]


def test_always_missing_artifact_turns_the_cli_red(
    dist: Path, tmp_path: Path, serve: Callable[[list[Reply]], FakeIndex], clock: FakeClock
) -> None:
    wheel_only = _payload(_row(WHEEL, _digest(dist, WHEEL), host="files.pythonhosted.org"))
    serve([Reply(200, wheel_only)])

    with pytest.raises(ArtifactsNotYetPublished, match=SDIST):
        _run_cli(
            dist,
            tmp_path,
            "--registry",
            "pypi",
            "--require-published",
            "--propagation-timeout",
            "900",
        )

    assert clock.now == pytest.approx(900)


def test_digest_mismatch_fails_immediately_without_retrying(
    dist: Path, tmp_path: Path, serve: Callable[[list[Reply]], FakeIndex], clock: FakeClock
) -> None:
    mismatched = _payload(_row(WHEEL, "0" * 64), _row(SDIST, _digest(dist, SDIST)))
    index = serve([Reply(200, mismatched)])

    with pytest.raises(RuntimeError, match="artifact hash mismatch") as excinfo:
        _verify(dist, tmp_path)

    assert not isinstance(excinfo.value, RETRYABLE_VERIFICATION_ERRORS)
    assert len(index.paths) == 1
    assert clock.sleeps == []


def test_mismatch_observed_mid_wait_fails_on_that_read(
    dist: Path, tmp_path: Path, serve: Callable[[list[Reply]], FakeIndex], clock: FakeClock
) -> None:
    mismatched = _payload(_row(WHEEL, "f" * 64), _row(SDIST, _digest(dist, SDIST)))
    index = serve([Reply(404), Reply(200, mismatched), Reply(404)])

    with pytest.raises(RuntimeError, match="artifact hash mismatch"):
        _verify(dist, tmp_path)

    assert len(index.paths) == 2
    assert clock.sleeps == [5.0]


@pytest.mark.parametrize(
    ("reply", "message"),
    [
        (Reply(403, {"message": "forbidden"}), "HTTP 403"),
        (Reply(410, {"message": "gone"}), "HTTP 410"),
        (Reply(200, {"urls": "not-a-list"}), "does not contain an artifact list"),
        (Reply(200, {"urls": [{"filename": WHEEL}]}), "incomplete artifact provenance"),
    ],
)
def test_permanent_request_and_metadata_failures_are_not_retried(
    dist: Path,
    tmp_path: Path,
    serve: Callable[[list[Reply]], FakeIndex],
    clock: FakeClock,
    reply: Reply,
    message: str,
) -> None:
    index = serve([reply, Reply(200, _complete(dist))])

    with pytest.raises(RuntimeError, match=message) as excinfo:
        _verify(dist, tmp_path)

    assert not isinstance(excinfo.value, RETRYABLE_VERIFICATION_ERRORS)
    assert len(index.paths) == 1
    assert clock.sleeps == []


@pytest.mark.parametrize(
    "reply",
    [
        Reply(429, {"message": "slow down"}),
        Reply(500, {"message": "error"}),
        Reply(502, {"message": "bad gateway"}),
        Reply(503, {"message": "busy"}),
        Reply(504, {"message": "timeout"}),
        Reply(200, {"urls": []}, truncated=True),
    ],
    ids=["429", "500", "502", "503", "504", "truncated-body"],
)
def test_transient_failure_is_retried_until_the_set_appears(
    dist: Path,
    tmp_path: Path,
    serve: Callable[[list[Reply]], FakeIndex],
    clock: FakeClock,
    reply: Reply,
) -> None:
    index = serve([reply, Reply(200, _complete(dist))])

    missing, wheel_url = _verify(dist, tmp_path)

    assert missing == []
    assert wheel_url is not None
    assert len(index.paths) == 2
    assert clock.sleeps == [5.0]


@pytest.mark.parametrize(
    ("reply", "message"),
    [
        (Reply(503, {"message": "busy"}), "HTTP 503"),
        (Reply(200, {"urls": []}, truncated=True), "metadata request failed"),
    ],
    ids=["server-error", "truncated-body"],
)
def test_persistent_transient_failure_fails_at_the_deadline(
    dist: Path,
    tmp_path: Path,
    serve: Callable[[list[Reply]], FakeIndex],
    clock: FakeClock,
    reply: Reply,
    message: str,
) -> None:
    index = serve([reply])

    with pytest.raises(RegistryTemporarilyUnavailable, match=f"{message}.*still failing after"):
        _verify(dist, tmp_path, timeout=60)

    assert clock.now == pytest.approx(60)
    assert len(index.paths) == len(clock.sleeps)
    assert max(index.started_at) < 60


def test_unreachable_index_is_retried_and_then_fails(
    dist: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, clock: FakeClock
) -> None:
    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    closed_port = probe.getsockname()[1]
    probe.close()
    _route_registries_to(monkeypatch, f"http://127.0.0.1:{closed_port}/pypi")

    with pytest.raises(RegistryTemporarilyUnavailable, match="still failing after"):
        _verify(dist, tmp_path, timeout=30)

    assert clock.sleeps == [5.0, 10.0, 15.0]


def test_unexpected_artifact_fails_immediately(
    dist: Path, tmp_path: Path, serve: Callable[[list[Reply]], FakeIndex], clock: FakeClock
) -> None:
    extra = "netbox_sdk-0.0.11-cp313-cp313-manylinux.whl"
    index = serve([Reply(200, _payload(_row(WHEEL, _digest(dist, WHEEL)), _row(extra, "a" * 64)))])

    with pytest.raises(RuntimeError, match="unexpected artifact"):
        _verify(dist, tmp_path)

    assert len(index.paths) == 1
    assert clock.sleeps == []


def test_zero_window_keeps_the_single_read_behavior(
    dist: Path, tmp_path: Path, serve: Callable[[list[Reply]], FakeIndex], clock: FakeClock
) -> None:
    index = serve([Reply(404), Reply(200, _complete(dist))])

    with pytest.raises(ArtifactsNotYetPublished, match="after 1 read"):
        _run_cli(dist, tmp_path, "--require-published")

    assert len(index.paths) == 1
    assert clock.sleeps == []


@pytest.mark.parametrize(
    "arguments",
    [
        ["--propagation-timeout", "60"],
        ["--require-published", "--propagation-timeout", "-1"],
        ["--require-published", "--propagation-timeout", "nan"],
        ["--require-published", "--propagation-timeout", "inf"],
        ["--require-published", "--propagation-timeout", "1801"],
        ["--require-published", "--propagation-timeout", "soon"],
        ["--verify-upload-dir", "--propagation-timeout", "60"],
    ],
)
def test_invalid_propagation_arguments_are_rejected(
    dist: Path, tmp_path: Path, arguments: list[str]
) -> None:
    with pytest.raises(SystemExit) as excinfo:
        _run_cli(dist, tmp_path, *arguments)

    assert excinfo.value.code == 2


def test_validate_only_rejects_a_propagation_window(dist: Path) -> None:
    argv = [
        "prepare_testpypi_upload.py",
        "--package",
        PACKAGE,
        "--version",
        VERSION,
        "--dist-dir",
        str(dist),
        "--validate-only",
        "--propagation-timeout",
        "60",
    ]
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr("sys.argv", argv)
        with pytest.raises(SystemExit) as excinfo:
            main()

    assert excinfo.value.code == 2
