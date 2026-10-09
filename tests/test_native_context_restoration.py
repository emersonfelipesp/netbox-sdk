"""The real mock factory isolates excluded nested native request context."""

from typing import Any

import pytest

pytestmark = pytest.mark.suite_sdk


def context_probe_app(provider: Any) -> Any:
    from netbox_sdk.mock.app import create_mock_app

    return create_mock_app(
        telemetry={
            "auto_configure": False,
            "tracing": True,
            "metrics": False,
            "logs": False,
            "tracer_provider": provider,
            "exclude": lambda scope: scope["path"] == "/excluded-context-probe",
        }
    )


async def exercise_nested_context(application: Any, fail: bool) -> list[Any]:
    import httpx
    from fastapi.telemetry._api import _REQUEST_TELEMETRY_KEY
    from opentelemetry import context as otel_context

    observed = []

    @application.get("/excluded-context-probe")
    async def excluded() -> dict[str, bool]:
        observed.append(otel_context.get_value(_REQUEST_TELEMETRY_KEY))
        if fail:
            raise RuntimeError("The excluded-request exception path is intentional.")
        return {"excluded": True}

    @application.get("/parent-context-probe")
    async def parent() -> dict[str, int]:
        inherited = otel_context.get_value(_REQUEST_TELEMETRY_KEY)
        assert inherited is not None
        transport = httpx.ASGITransport(app=application, raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url="http://local.test") as client:
            response = await client.get("/excluded-context-probe")
        assert otel_context.get_value(_REQUEST_TELEMETRY_KEY) is inherited
        return {"nested_status": response.status_code}

    transport = httpx.ASGITransport(app=application)
    async with httpx.AsyncClient(transport=transport, base_url="http://local.test") as client:
        response = await client.get(
            "/parent-context-probe",
            headers={"traceparent": "00-11111111111111111111111111111111-2222222222222222-01"},
        )
    assert response.status_code == 200
    assert response.json() == {"nested_status": 500 if fail else 200}
    return observed


@pytest.mark.parametrize("fail", [False, True])
def test_excluded_nested_request_restores_native_context(
    fail: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    import asyncio

    from fastapi.telemetry._api import _REQUEST_TELEMETRY_KEY
    from opentelemetry import context as otel_context
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
    from opentelemetry.sdk.trace.sampling import ALWAYS_ON
    from opentelemetry.trace import SpanKind

    monkeypatch.delenv("OTEL_SDK_DISABLED", raising=False)
    original = otel_context.get_value(_REQUEST_TELEMETRY_KEY)
    provider = TracerProvider(sampler=ALWAYS_ON)
    exporter = InMemorySpanExporter()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    try:
        observed = asyncio.run(exercise_nested_context(context_probe_app(provider), fail))
        assert observed == [None]
        spans = [span for span in exporter.get_finished_spans() if span.kind is SpanKind.SERVER]
        assert len(spans) == 1
        assert spans[0].parent is not None
        assert spans[0].parent.span_id == int("2222222222222222", 16)
        assert spans[0].context.trace_id == int("11111111111111111111111111111111", 16)
        with provider.get_tracer("caller").start_as_current_span("caller-continues") as span:
            assert span.is_recording()
        assert otel_context.get_value(_REQUEST_TELEMETRY_KEY) is original
    finally:
        provider.shutdown()
