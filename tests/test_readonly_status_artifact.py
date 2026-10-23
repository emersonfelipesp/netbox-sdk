"""Fresh installed-wheel status qualification against a synthetic local TLS server."""

from __future__ import annotations

import json
import os
import shutil
import socket
import ssl
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

pytestmark = pytest.mark.suite_sdk
CANARY = "synthetic-artifact-token-must-not-appear"
AUDIT_HOOK = """
import os
import sys

def readonly_audit(event, arguments):
    port = int(os.environ["NETBOX_SDK_TEST_PORT"])
    if event == "socket.connect" and arguments[1] != ("127.0.0.1", port):
        sys.stderr.write("READONLY_UNEXPECTED_NETWORK\\n")
        raise PermissionError("Synthetic fixed-origin boundary")
    if event == "socket.getaddrinfo" and arguments[0] not in {"127.0.0.1", "localhost"}:
        sys.stderr.write("READONLY_UNEXPECTED_NETWORK\\n")
        raise PermissionError("Synthetic fixed-origin boundary")
    denied = event in {"os.mkdir", "os.chmod", "os.remove", "os.rename", "os.rmdir", "os.link", "os.symlink", "os.truncate", "os.utime"}
    if event == "open":
        flags = arguments[2]
        denied = isinstance(flags, int) and bool(flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND))
    if denied:
        sys.stderr.write("READONLY_WRITE_ATTEMPT:" + event + "\\n")
        raise PermissionError("Synthetic read-only filesystem boundary")

sys.addaudithook(readonly_audit)
"""
ORDINARY_REQUEST = """
import asyncio
import json
import os
from netbox_sdk.client import NetBoxApiClient
from netbox_sdk.config import Config

async def probe() -> None:
    config = Config(base_url='https://127.0.0.1:' + os.environ['NETBOX_SDK_TEST_PORT'], token_key='artifact', token_secret=os.environ['NETBOX_SDK_TEST_TOKEN'], ssl_verify=True, otel_enabled=False)
    async with NetBoxApiClient(config, http_cache=False) as client:
        response = await client.request_one_shot('GET', '/api/status/', headers={'Accept-Encoding':'identity'})
    assert response.status == 200
    assert response.headers['Content-Type'] == 'application/json'
    assert json.loads(response.text)['netbox-version'] == '4.7.0'
    print(json.dumps({'status':response.status,'ordinary_defaults_preserved':True}),flush=True)

asyncio.run(probe())
"""


@pytest.fixture
def installed_python():
    selected = os.environ.get("NETBOX_SDK_ARTIFACT_PYTHON")
    if not selected:
        pytest.skip("Installed-wheel qualification requires NETBOX_SDK_ARTIFACT_PYTHON")
    python = Path(selected)
    assert python.is_file()
    return python


class SyntheticStatusServer(ThreadingHTTPServer):
    def __init__(self, certificate, key):
        super().__init__(("127.0.0.1", 0), SyntheticStatusHandler)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(certificate, key)
        self.socket = context.wrap_socket(self.socket, server_side=True)
        self.mode = "success"
        self.requests = []


class SyntheticStatusHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        server = self.server
        server.requests.append((self.command, self.path, dict(self.headers)))
        if server.mode == "disconnect":
            self.connection.shutdown(socket.SHUT_RDWR)
            self.connection.close()
            return
        status = {"redirect": 302, "unauthorized": 401}.get(server.mode, 200)
        body = json.dumps(
            {
                "netbox-version": "4.7.0",
                "python-version": "3.13.0",
                "plugins": {"example_plugin": "1.2.3"},
                "ignored-secret": CANARY,
            }
        ).encode()
        if server.mode == "oversized":
            body = b"x" * 70000
        if server.mode == "invalid":
            body = b'{"netbox-version":"4.7.0","netbox-version":"4.6.0"}'
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        if status == 302:
            self.send_header("Location", "/unexpected-redirect/")
        if server.mode == "encoded":
            self.send_header("Content-Encoding", "deflate")
        if server.mode == "duplicate-content-type":
            self.send_header("Content-Type", "text/html")
        if server.mode == "duplicate-content-encoding":
            self.send_header("Content-Encoding", "identity")
            self.send_header("Content-Encoding", "gzip")
        if server.mode == "repeatable-headers":
            self.send_header("Set-Cookie", "first=1")
            self.send_header("Set-Cookie", "second=2")
        self.end_headers()
        self.wfile.write(body)


def run_checked(arguments, **kwargs):
    result = subprocess.run(arguments, capture_output=True, text=True, timeout=20, **kwargs)
    assert result.returncode == 0, (result.stdout, result.stderr)
    return result.stdout


def metadata(path):
    value = path.stat()
    return value.st_mode, value.st_atime_ns, value.st_mtime_ns, value.st_ctime_ns


def test_installed_module_has_no_fresh_import_or_status_writes(installed_python, tmp_path):
    openssl = shutil.which("openssl")
    assert openssl is not None, "Synthetic artifact TLS qualification requires openssl"
    certificate, key = tmp_path / "certificate.pem", tmp_path / "key.pem"
    run_checked(
        [
            openssl,
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-days",
            "1",
            "-subj",
            "/CN=localhost",
            "-addext",
            "subjectAltName=IP:127.0.0.1,DNS:localhost",
            "-keyout",
            str(key),
            "-out",
            str(certificate),
        ]
    )
    info = json.loads(
        run_checked(
            [
                str(installed_python),
                "-I",
                "-B",
                "-c",
                "import json,sysconfig,netbox_sdk; print(json.dumps({'module':netbox_sdk.__file__,'site':sysconfig.get_path('purelib')}))",
            ]
        )
    )
    site = Path(info["site"])
    assert Path(info["module"]).is_relative_to(site), (
        "The qualification must import an installed wheel"
    )
    hook = site / "sitecustomize.py"
    assert not hook.exists(), "Do not replace another environment's startup hook"
    hook.write_text(AUDIT_HOOK)
    server = SyntheticStatusServer(certificate, key)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        qualify_status_cases(installed_python, tmp_path, certificate, server)
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=5)
        hook.unlink()


def qualify_status_cases(python, root, certificate, server):
    config = root / "configuration"
    profile_dir = config / "netbox-sdk"
    profile_dir.mkdir(parents=True, mode=0o700)
    profile = profile_dir / "config.json"
    selected = {
        "base_url": f"https://127.0.0.1:{server.server_port}",
        "ssl_verify": True,
        "token_key": "artifact",
        "token_secret": CANARY,
    }
    profile.write_text(json.dumps({"profiles": {"default": selected, "selected": selected}}))
    profile.chmod(0o400)
    os.utime(profile, ns=(1, 2))
    profile_dir.chmod(0o500)
    config.chmod(0o500)
    cache = root / "cache"
    cache.mkdir(mode=0o500)
    before = {path: metadata(path) for path in (profile, profile_dir, config, cache)}
    environment = {
        **os.environ,
        "XDG_CONFIG_HOME": str(config),
        "NETBOX_SDK_HTTP_CACHE_DIR": str(cache),
        "SSL_CERT_FILE": str(certificate),
        "NETBOX_URL": "https://unused.example.test",
        "NETBOX_TOKEN_SECRET": "ambient",
        "NETBOX_SSL_VERIFY": "false",
        "SSLKEYLOGFILE": str(root / "forbidden-keylog"),
        "OTEL_EXPORTER_OTLP_ENDPOINT": "https://unused-collector.example.test",
        "NETBOX_SDK_TEST_PORT": str(server.server_port),
        "NETBOX_SDK_TEST_TOKEN": CANARY,
    }
    cases = (
        ("success", None, []),
        ("success", None, ["--profile", "selected"]),
        ("redirect", "redirect_refused", []),
        ("unauthorized", "authentication_failed", []),
        ("invalid", "response_invalid", []),
        ("oversized", "response_too_large", []),
        ("disconnect", "transport_failed", []),
        ("encoded", "transport_failed", []),
        ("duplicate-content-type", "transport_failed", []),
        ("duplicate-content-encoding", "transport_failed", []),
        ("repeatable-headers", None, []),
    )
    for mode, error, arguments in cases:
        server.mode = mode
        count = len(server.requests)
        result = subprocess.run(
            [str(python), "-I", "-B", "-m", "netbox_sdk.readonly_status", *arguments],
            env=environment,
            cwd=root,
            capture_output=True,
            text=True,
            timeout=20,
        )
        assert_result(result, error)
        assert_one_request(server, count)
        assert_preserved(result, before)
    assert_certificate_refusal(python, root, environment, before, server)
    assert_missing_profile_refusal(python, root, environment, before, server)
    assert_ordinary_request_defaults(python, root, environment, before, server)
    assert not (root / "forbidden-keylog").exists()
    assert list(cache.iterdir()) == []
    assert list(profile_dir.iterdir()) == [profile]


def assert_ordinary_request_defaults(python, root, environment, before, server):
    server.mode = "duplicate-content-type"
    count = len(server.requests)
    result = subprocess.run(
        [str(python), "-I", "-B", "-c", ORDINARY_REQUEST],
        env=environment,
        cwd=root,
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {"status": 200, "ordinary_defaults_preserved": True}
    assert_one_request(server, count)
    assert_preserved(result, before)


def assert_result(result, error):
    payload = json.loads(result.stdout)
    assert (result.returncode, payload["ok"]) == ((1, False) if error else (0, True)), result.stderr
    if error:
        assert payload["error"] == error
    else:
        assert payload["netbox_version"] == "4.7.0"
        assert payload["python_version"] == "3.13.0"
        assert payload["plugins"] == {"example_plugin": "1.2.3"}


def assert_one_request(server, count):
    assert len(server.requests) == count + 1, (
        "No redirect, auth replay, or internal reconnect retry"
    )
    method, path, headers = server.requests[-1]
    assert (method, path) == ("GET", "/api/status/")
    assert headers["Accept-Encoding"] == "identity"
    assert headers["Authorization"] == "Bearer nbt_artifact." + CANARY


def assert_preserved(result, before):
    assert CANARY not in result.stdout + result.stderr
    assert "READONLY_WRITE_ATTEMPT" not in result.stderr
    assert "READONLY_UNEXPECTED_NETWORK" not in result.stderr
    assert {path: metadata(path) for path in before} == before


def assert_certificate_refusal(python, root, environment, before, server):
    count = len(server.requests)
    changed = {**environment, "SSL_CERT_FILE": str(root / "absent-ca.pem")}
    result = subprocess.run(
        [str(python), "-I", "-B", "-m", "netbox_sdk.readonly_status"],
        env=changed,
        cwd=root,
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert_result(result, "transport_failed")
    assert len(server.requests) == count, "Untrusted TLS must fail before HTTP dispatch"
    assert_preserved(result, before)


def assert_missing_profile_refusal(python, root, environment, before, server):
    count = len(server.requests)
    missing = root / "absent-configuration"
    changed = {**environment, "XDG_CONFIG_HOME": str(missing)}
    result = subprocess.run(
        [str(python), "-I", "-B", "-m", "netbox_sdk.readonly_status"],
        env=changed,
        cwd=root,
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert_result(result, "profile_missing")
    assert len(server.requests) == count
    assert not missing.exists()
    assert_preserved(result, before)
