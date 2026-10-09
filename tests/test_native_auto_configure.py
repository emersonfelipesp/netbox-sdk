"""Public native automatic telemetry requires explicit operator opt-in."""

import os
from typing import Any

import pytest

pytestmark = pytest.mark.suite_sdk


def _assert_native_configuration_copy(configuration: dict[str, Any], expected: bool) -> None:
    from netbox_sdk.server_telemetry import native_server_configuration

    assert native_server_configuration(configuration)["auto_configure"] is expected


@pytest.mark.parametrize("environment", [None, "true", "false", ""])
@pytest.mark.parametrize("explicit", [None, True, False])
def test_public_automatic_environment_and_dictionary_precedence(
    environment: str | None, explicit: bool | None, monkeypatch: pytest.MonkeyPatch
) -> None:
    from netbox_sdk.mock.app import create_mock_app
    from netbox_sdk.server_telemetry import _automatic_signal

    monkeypatch.delenv("OTEL_SDK_DISABLED", raising=False)
    for signal in ("", "_TRACES", "_METRICS", "_LOGS"):
        monkeypatch.delenv(f"OTEL_EXPORTER_OTLP{signal}_ENDPOINT", raising=False)
    if environment is None:
        monkeypatch.delenv("FASTAPI_OTEL_AUTO_CONFIGURE", raising=False)
    else:
        monkeypatch.setenv("FASTAPI_OTEL_AUTO_CONFIGURE", environment)
    configuration = {} if explicit is None else {"auto_configure": explicit}
    original = dict(configuration)
    app = create_mock_app(telemetry=configuration)
    expected = environment == "true" if explicit is None else explicit
    assert app._telemetry["auto_configure"] is expected
    _assert_native_configuration_copy(configuration, expected)
    assert configuration == original
    assert os.getenv("FASTAPI_OTEL_AUTO_CONFIGURE") == environment
    assert os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT") is None
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://127.0.0.1:1")
    assert _automatic_signal(configuration, "tracing") is expected


async def _request_disabled_application(application: Any) -> None:
    import httpx

    @application.get("/disabled-signals-probe")
    async def disabled() -> dict[str, bool]:
        return {"disabled": True}

    transport = httpx.ASGITransport(app=application)
    async with httpx.AsyncClient(transport=transport, base_url="http://local.test") as client:
        response = await client.get("/disabled-signals-probe")
    assert response.status_code == 200


def test_disabled_sdk_retains_enabled_caller_provider_ownership(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio
    from unittest.mock import Mock

    from opentelemetry.sdk._logs import LoggerProvider
    from opentelemetry.sdk._logs.export import InMemoryLogRecordExporter, SimpleLogRecordProcessor
    from opentelemetry.sdk.metrics import MeterProvider
    from opentelemetry.sdk.metrics.export import InMemoryMetricReader
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    from netbox_sdk.mock.app import create_mock_app

    factory = create_mock_app
    monkeypatch.delenv("OTEL_SDK_DISABLED", raising=False)
    spans = InMemorySpanExporter()
    logs = InMemoryLogRecordExporter()
    reader = InMemoryMetricReader()
    tracer = TracerProvider()
    tracer.add_span_processor(SimpleSpanProcessor(spans))
    logger = LoggerProvider()
    logger.add_log_record_processor(SimpleLogRecordProcessor(logs))
    meter = MeterProvider(metric_readers=[reader])
    providers = {"tracer_provider": tracer, "logger_provider": logger, "meter_provider": meter}
    shutdowns = []
    for provider in providers.values():
        shutdown = Mock(wraps=provider.shutdown)
        monkeypatch.setattr(provider, "shutdown", shutdown)
        shutdowns.append(shutdown)
    configuration = dict(providers, auto_configure=True, tracing=True, metrics=True, logs=True)
    original = configuration.copy()
    monkeypatch.setenv("OTEL_SDK_DISABLED", "true")
    monkeypatch.setenv("FASTAPI_OTEL_AUTO_CONFIGURE", "true")
    try:
        application = factory(telemetry=configuration)
        _verify_disabled_configuration(application, configuration, original, providers)
        asyncio.run(_request_disabled_application(application))
        _verify_no_native_signals(spans, logs, reader)
        _verify_caller_continuation(tracer, logger, meter, spans, logs, reader)
        for shutdown in shutdowns:
            shutdown.assert_not_called()
    finally:
        for provider in providers.values():
            provider.shutdown()


def _verify_disabled_configuration(
    application: Any,
    configuration: dict[str, Any],
    original: dict[str, Any],
    providers: dict[str, Any],
) -> None:
    assert configuration == original
    for name, provider in providers.items():
        assert application._telemetry[name] is provider
    for flag in ("auto_configure", "tracing", "metrics", "logs"):
        assert application._telemetry[flag] is False


def _verify_no_native_signals(spans: Any, logs: Any, reader: Any) -> None:
    assert spans.get_finished_spans() == ()
    assert logs.get_finished_logs() == ()
    assert reader.get_metrics_data() is None


def _verify_caller_continuation(
    tracer: Any,
    logger: Any,
    meter: Any,
    spans: Any,
    logs: Any,
    reader: Any,
) -> None:
    with tracer.get_tracer("caller").start_as_current_span("caller-continues"):
        pass
    logger.get_logger("caller").emit(body="Caller continues")
    meter.get_meter("caller").create_counter("caller.continues").add(1)
    assert len(spans.get_finished_spans()) == 1
    assert len(logs.get_finished_logs()) == 1
    assert reader.get_metrics_data() is not None


@pytest.mark.parametrize("service", [None, "operator-native-service"])
def test_public_native_resources_do_not_inject_an_application_service(
    service: str | None, monkeypatch: pytest.MonkeyPatch
) -> None:
    from netbox_sdk import __version__, server_telemetry

    monkeypatch.delenv("OTEL_SDK_DISABLED", raising=False)
    monkeypatch.delenv("OTEL_RESOURCE_ATTRIBUTES", raising=False)
    if service is None:
        monkeypatch.delenv("OTEL_SERVICE_NAME", raising=False)
    else:
        monkeypatch.setenv("OTEL_SERVICE_NAME", service)
    monkeypatch.setattr(server_telemetry, "_native_provider", None)
    monkeypatch.setattr(server_telemetry, "_native_meter", None)
    tracer = server_telemetry._native_tracer_provider()
    meter = server_telemetry._native_meter_provider()
    try:
        for resource in (tracer.resource, meter._sdk_config.resource):
            attributes = resource.attributes
            assert attributes["service.version"] == __version__
            if service is None:
                assert attributes["service.name"].startswith("unknown_service")
            else:
                assert attributes["service.name"] == service
        assert os.getenv("OTEL_SERVICE_NAME") == service
    finally:
        tracer.shutdown()
        meter.shutdown()
