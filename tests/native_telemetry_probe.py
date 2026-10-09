"""Verify real native OTLP export against an isolated loopback collector."""

from __future__ import annotations

import os
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from fastapi import Body, FastAPI, WebSocket
from fastapi.testclient import TestClient
from opentelemetry import _logs, metrics, trace
from opentelemetry.proto.collector.logs.v1.logs_service_pb2 import ExportLogsServiceRequest
from opentelemetry.proto.collector.metrics.v1.metrics_service_pb2 import ExportMetricsServiceRequest
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest
from opentelemetry.sdk._logs import LoggerProvider
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider

from netbox_sdk import metrics as client_metrics
from netbox_sdk import telemetry as client_telemetry

payloads: dict[str, list[bytes]] = {}
headers: list[str | None] = []


class Collector(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        payloads.setdefault(self.path, []).append(
            self.rfile.read(int(self.headers["Content-Length"]))
        )
        headers.append(self.headers.get("X-Probe-Token"))
        self.send_response(200)
        self.end_headers()

    def do_GET(self) -> None:
        body = b'{"id":17}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        pass


mode, factory = sys.argv[1:3]
scratch = tempfile.TemporaryDirectory(prefix="native-netbox-probe-")
os.environ["XDG_CONFIG_HOME"] = scratch.name
server = ThreadingHTTPServer(("127.0.0.1", 0), Collector)
thread = threading.Thread(target=server.serve_forever, daemon=True)
thread.start()
endpoint = f"http://127.0.0.1:{server.server_port}"
os.environ["OTEL_EXPORTER_OTLP_ENDPOINT"] = endpoint
if mode == "absent":
    os.environ.pop("OTEL_EXPORTER_OTLP_ENDPOINT")
os.environ["OTEL_EXPORTER_OTLP_HEADERS"] = "x-probe-token=collector-header-canary"
os.environ["FASTAPI_OTEL_AUTO_CONFIGURE"] = "true"
os.environ["OTEL_SERVICE_NAME"] = "netbox-probe"
os.environ["OTEL_METRIC_EXPORT_INTERVAL"] = "3600000"
if mode == "disabled":
    os.environ["OTEL_SDK_DISABLED"] = "true"
if mode == "empty":
    os.environ["OTEL_EXPORTER_OTLP_ENDPOINT"] = ""
if mode == "signals":
    os.environ["OTEL_TRACES_EXPORTER"] = "none"
    os.environ["OTEL_LOGS_EXPORTER"] = "none"
    os.environ["OTEL_EXPORTER_OTLP_METRICS_ENDPOINT"] = endpoint + "/custom/metrics"
if mode == "metrics-disabled":
    os.environ["OTEL_METRICS_EXPORTER"] = "none"
if mode == "logs-only":
    os.environ["OTEL_EXPORTER_OTLP_ENDPOINT"] = ""
    os.environ["OTEL_EXPORTER_OTLP_LOGS_ENDPOINT"] = endpoint + "/v1/logs"
    os.environ["OTEL_TRACES_EXPORTER"] = "none"
    os.environ["OTEL_METRICS_EXPORTER"] = "none"
if mode == "override":
    os.environ["OTEL_EXPORTER_OTLP_TRACES_ENDPOINT"] = endpoint + "/custom/traces"

providers = {}
if mode in {"explicit", "custom"}:
    resource = Resource.create({"service.name": "operator-provider"})
    providers = {
        "tracer_provider": TracerProvider(resource=resource),
        "meter_provider": MeterProvider(resource=resource),
        "logger_provider": LoggerProvider(resource=resource),
    }
    if mode == "custom":
        trace.set_tracer_provider(providers["tracer_provider"])
        metrics.set_meter_provider(providers["meter_provider"])
        _logs.set_logger_provider(providers["logger_provider"])


def bootstrap_client() -> None:
    client_telemetry._get_tracer(client_telemetry._load_otel_modules())
    client_metrics._get_instruments()


if mode in {"client-first", "client-only"}:
    bootstrap_client()
if mode == "client-only":
    app = FastAPI(
        telemetry={"tracing": False, "metrics": False, "logs": False, "auto_configure": False}
    )
elif mode == "raw":
    app = FastAPI()
else:
    from netbox_sdk.mock.app import create_mock_app

    app = create_mock_app(telemetry=providers if mode == "explicit" else None)


@app.get("/__client")
async def client_request():
    from netbox_sdk.client import NetBoxApiClient
    from netbox_sdk.config import Config

    sdk = NetBoxApiClient(
        Config(
            base_url=endpoint,
            token_version="v1",
            token_secret="client-token-secret-canary",
            otel_enabled=True,
        )
    )
    if mode == "client-exception":

        async def failing_request(**_kwargs: object):
            raise RuntimeError("client-exception-secret-canary")

        sdk._request_impl = failing_request
    try:
        response = await sdk.request("GET", "/api/dcim/devices/17/", use_cache=False)
        return response.json()
    except RuntimeError as exc:
        assert mode == "client-exception"
        assert str(exc) == "client-exception-secret-canary"
        return {"failed": True}
    finally:
        await sdk.close()


@app.get("/__probe/{number}")
def read_number(number: int) -> dict[str, int]:
    return {"number": number}


@app.post("/__body")
def read_body(password: int = Body(embed=True)) -> dict[str, int]:
    return {"password": password}


@app.get("/__failure")
def error() -> None:
    raise RuntimeError("exception-secret-canary")


@app.websocket("/__socket")
async def socket(connection: WebSocket) -> None:
    await connection.accept()
    await connection.send_text("ready")
    await connection.close()


@app.websocket("/__socket_failure")
async def socket_failure(connection: WebSocket) -> None:
    await connection.accept()
    raise RuntimeError("websocket-exception-secret-canary")


def run_http_requests(client: TestClient) -> None:
    assert client.get("/__probe/7").json() == {"number": 7}
    assert client.get("/__probe/invalid").status_code == 422
    assert (
        client.get(
            "/__probe/path-secret-canary?streamToken=query-secret-canary",
            headers={
                "Authorization": "Bearer authorization-secret-canary",
                "Cookie": "session=cookie-secret-canary",
            },
        ).status_code
        == 422
    )
    assert (
        client.post("/__body", json={"password": "validation-body-secret-canary"}).status_code
        == 422
    )
    assert client.get("/__failure").status_code == 500
    if mode in {
        "client-first",
        "server-first",
        "custom",
        "explicit",
        "client-only",
        "client-exception",
    }:
        assert client.get("/__client").status_code == 200


def run_websocket_requests(client: TestClient) -> None:
    with client.websocket_connect("/__socket") as connection:
        assert connection.receive_text() == "ready"
    try:
        with client.websocket_connect("/__socket_failure") as connection:
            connection.receive_text()
    except RuntimeError as exc:
        assert str(exc) == "websocket-exception-secret-canary"


def run_requests() -> None:
    for index in range(2):
        with TestClient(app, raise_server_exceptions=False) as client:
            if mode == "server-first" and index == 0:
                bootstrap_client()
            run_http_requests(client)
            run_websocket_requests(client)


def decode_payloads() -> tuple[list, list, set[str], set[str]]:
    specifications = {
        "/v1/traces": (
            ExportTraceServiceRequest,
            "resource_spans",
            "scope_spans",
            "spans",
            "traces",
        ),
        "/custom/traces": (
            ExportTraceServiceRequest,
            "resource_spans",
            "scope_spans",
            "spans",
            "traces",
        ),
        "/v1/metrics": (
            ExportMetricsServiceRequest,
            "resource_metrics",
            "scope_metrics",
            "metrics",
            "metrics",
        ),
        "/custom/metrics": (
            ExportMetricsServiceRequest,
            "resource_metrics",
            "scope_metrics",
            "metrics",
            "metrics",
        ),
        "/v1/logs": (
            ExportLogsServiceRequest,
            "resource_logs",
            "scope_logs",
            "log_records",
            "logs",
        ),
    }
    records: dict[str, list] = {"traces": [], "metrics": [], "logs": []}
    resource_names: set[str] = set()
    for path, batches in payloads.items():
        decoder, resource_field, scope_field, record_field, signal = specifications[path]
        for payload in batches:
            decoded = decoder.FromString(payload)
            assert decoded.ListFields()
            for resource in getattr(decoded, resource_field):
                resource_names.update(
                    value.value.string_value
                    for value in resource.resource.attributes
                    if value.key == "service.name"
                )
                for scope in getattr(resource, scope_field):
                    records[signal].extend(getattr(scope, record_field))
    return (
        records["traces"],
        records["logs"],
        {metric.name for metric in records["metrics"]},
        resource_names,
    )


def exported_client_counts() -> list[int]:
    """Inspect actual request counter points, including duplicate exporters."""
    result = []
    for batch in payloads.get("/v1/metrics", []):
        decoded = ExportMetricsServiceRequest.FromString(batch)
        for resource in decoded.resource_metrics:
            for scope in resource.scope_metrics:
                for metric in scope.metrics:
                    if metric.name == "netbox.client.request.count":
                        result.extend(point.as_int for point in metric.sum.data_points)
    return result


def close_test_providers() -> None:
    """Stop this isolated probe's SDK workers while its collector is still alive."""
    selected = [
        *providers.values(),
        trace.get_tracer_provider(),
        metrics.get_meter_provider(),
        _logs.get_logger_provider(),
    ]
    native = sys.modules.get("netbox_sdk.server_telemetry")
    if native is not None:
        selected.extend([native._native_provider, native._native_meter])
    closed: set[int] = set()
    for provider in selected:
        if not isinstance(provider, (TracerProvider, MeterProvider, LoggerProvider)):
            continue
        if id(provider) not in closed:
            provider.shutdown()
            closed.add(id(provider))


try:
    run_requests()
    if mode in {
        "client-first",
        "server-first",
        "custom",
        "explicit",
        "client-only",
        "client-exception",
    }:
        trace.get_tracer_provider().force_flush()
        metrics.get_meter_provider().force_flush()
        counts = exported_client_counts()
        assert counts and max(counts) == 2, counts
        if mode in {"client-first", "server-first", "client-only", "explicit", "client-exception"}:
            assert counts == [2], counts
            assert metrics.get_meter_provider() is client_metrics._SDK_PROVIDER
            assert trace.get_tracer_provider() is client_telemetry._SDK_PROVIDER
    if mode in {"disabled", "empty", "absent"}:
        assert not payloads, payloads.keys()
    elif mode == "client-only":
        assert set(payloads) == {"/v1/traces", "/v1/metrics"}
        spans, logs, metric_names, resources = decode_payloads()
        assert len(spans) == 2
        assert all(span.kind == 3 for span in spans)
        assert resources == {"netbox-probe"}
        assert not logs
        assert {"netbox.client.request.count", "netbox.client.request.duration"} <= metric_names
    elif mode == "signals":
        assert set(payloads) == {"/custom/metrics"}, payloads.keys()
        assert "http.server.request.duration" in decode_payloads()[2]
    elif mode == "metrics-disabled":
        assert set(payloads) == {"/v1/traces", "/v1/logs"}, payloads.keys()
        assert decode_payloads()[0]
        assert decode_payloads()[1]
        assert not decode_payloads()[2]
    elif mode == "logs-only":
        assert set(payloads) == {"/v1/logs"}, payloads.keys()
        assert decode_payloads()[1]
        assert b"exception-secret-canary" not in b"".join(payloads["/v1/logs"])
    else:
        trace_path = "/custom/traces" if mode == "override" else "/v1/traces"
        assert set(payloads) == {trace_path, "/v1/logs", "/v1/metrics"}, payloads.keys()
        spans, logs, metric_names, resource_names = decode_payloads()
        expected_resources = {"operator-provider"} if providers else {"netbox-probe"}
        if mode == "explicit":
            expected_resources.add("netbox-probe")
        assert resource_names == expected_resources
        assert sum(span.name == "GET /__probe/{number}" for span in spans) == 6
        assert sum(span.name == "WS /__socket" for span in spans) == 2
        assert sum(span.name == "WS /__socket_failure" for span in spans) == 2
        assert "http.server.request.duration" in metric_names
        assert len(logs) == 10, len(logs)
        assert any(record.event_name == "fastapi.validation.failed" for record in logs)
        assert any(record.event_name == "fastapi.websocket.exception" for record in logs)
        assert any(
            attribute.key == "exception.type" for record in logs for attribute in record.attributes
        )
        exported = b"".join(payload for batches in payloads.values() for payload in batches)
        for canary in [
            b"client-token-secret-canary",
            b"client-exception-secret-canary",
            b"authorization-secret-canary",
            b"cookie-secret-canary",
            b"validation-body-secret-canary",
            b"collector-header-canary",
        ]:
            assert canary not in exported
        for canary in [
            b"path-secret-canary",
            b"query-secret-canary",
            b"exception-secret-canary",
            b"websocket-exception-secret-canary",
        ]:
            assert (canary in exported) is (mode == "raw"), canary
        if mode in {
            "client-first",
            "server-first",
            "custom",
            "explicit",
            "client-only",
            "client-exception",
        }:
            assert {"netbox.client.request.count", "netbox.client.request.duration"} <= metric_names
            client_spans = [span for span in spans if span.kind == 3]
            if mode == "client-exception":
                assert all(
                    span.status.code == 2 and not span.status.message for span in client_spans
                )
                assert all(len(span.events) == 1 for span in client_spans)
                assert all(
                    [(a.key, a.value.string_value) for a in span.events[0].attributes]
                    == [("exception.type", "RuntimeError")]
                    for span in client_spans
                )
            assert len(client_spans) == 2, [(s.name, s.kind) for s in spans]
            server_spans = [s for s in spans if s.name == "GET /__client"]
            assert len(server_spans) == 2
            assert {s.trace_id for s in client_spans} == {s.trace_id for s in server_spans}
            assert all(any(s.span_id == c.parent_span_id for s in spans) for c in client_spans)
        if mode == "custom":
            assert trace.get_tracer_provider() is providers["tracer_provider"]
            assert metrics.get_meter_provider() is providers["meter_provider"]
            assert _logs.get_logger_provider() is providers["logger_provider"]
        if providers:
            with (
                providers["tracer_provider"]
                .get_tracer("ownership-probe")
                .start_as_current_span("still-owned") as span
            ):
                assert span.is_recording()
    assert all(value == "collector-header-canary" for value in headers)
finally:
    close_test_providers()
    server.shutdown()
    server.server_close()
    thread.join(timeout=5)
    assert not thread.is_alive()
    scratch.cleanup()
print(f"Native actual OTLP signals, privacy, and lifecycle verified: {factory} {mode}")
