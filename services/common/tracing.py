import json
import logging
import os
import urllib.request
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor,
    SpanExporter,
    SpanExportResult,
)
from opentelemetry.trace import SpanKind, Status, StatusCode
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator
import sentry_sdk
from sentry_sdk.integrations.logging import LoggingIntegration

logger = logging.getLogger(__name__)
_propagator = TraceContextTextMapPropagator()
_initialized = False


def init_sentry(logger_name: str = __name__) -> None:
    sentry_dsn = os.getenv("SENTRY_DSN")
    if not sentry_dsn:
        logging.getLogger(logger_name).warning(
            "Sentry is disabled because SENTRY_DSN is not configured."
        )
    sentry_sdk.init(
        dsn=sentry_dsn or None,
        environment=os.getenv("SENTRY_ENVIRONMENT", "local"),
        integrations=[
            LoggingIntegration(level=logging.WARNING, event_level=logging.ERROR)
        ],
    )


def _otlp_attr_value(val: Any) -> Dict[str, Any]:
    if isinstance(val, bool):
        return {"boolValue": val}
    if isinstance(val, int):
        return {"intValue": str(val)}
    if isinstance(val, float):
        return {"doubleValue": val}
    return {"stringValue": str(val)}


class OtlpHttpJsonExporter(SpanExporter):
    """Lightweight OTLP/HTTP JSON span exporter with zero protobuf dependency."""

    def __init__(self, endpoint: str, timeout: float = 2.0):
        self.url = endpoint.rstrip("/") + "/v1/traces"
        self.timeout = timeout

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        if not spans:
            return SpanExportResult.SUCCESS

        grouped: Dict[Tuple[Tuple[str, str], ...], Dict[str, Any]] = {}
        for span in spans:
            res_key = tuple(
                sorted((str(k), repr(v)) for k, v in span.resource.attributes.items())
            )
            bucket = grouped.get(res_key)
            if bucket is None:
                bucket = {
                    "resource": {
                        "attributes": [
                            {"key": k, "value": _otlp_attr_value(v)}
                            for k, v in span.resource.attributes.items()
                        ]
                    },
                    "scopeSpans": [
                        {
                            "scope": {"name": "qa-kit"},
                            "spans": [],
                        }
                    ],
                }
                grouped[res_key] = bucket

            ctx = span.context
            item: Dict[str, Any] = {
                "traceId": f"{ctx.trace_id:032x}",
                "spanId": f"{ctx.span_id:016x}",
                "name": span.name,
                "kind": span.kind.value + 1,
                "startTimeUnixNano": str(span.start_time or 0),
                "endTimeUnixNano": str(span.end_time or 0),
                "attributes": [
                    {"key": k, "value": _otlp_attr_value(v)}
                    for k, v in (span.attributes or {}).items()
                ],
                "status": {"code": span.status.status_code.value},
            }
            if span.parent is not None:
                item["parentSpanId"] = f"{span.parent.span_id:016x}"
            if span.status.description:
                item["status"]["message"] = span.status.description
            bucket["scopeSpans"][0]["spans"].append(item)

        payload = {"resourceSpans": list(grouped.values())}
        body = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            self.url,
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout):
                return SpanExportResult.SUCCESS
        except Exception as exc:
            logger.debug("OTLP trace export failed: %s", exc)
            return SpanExportResult.FAILURE

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        return True

    def shutdown(self) -> None:
        return None


def init_tracing(service_name: str) -> None:
    global _initialized
    if _initialized:
        return
    endpoint = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", "").strip()
    if not endpoint:
        return
    provider = TracerProvider(resource=Resource.create({"service.name": service_name}))
    provider.add_span_processor(BatchSpanProcessor(OtlpHttpJsonExporter(endpoint)))
    trace.set_tracer_provider(provider)
    _initialized = True


def shutdown_tracing() -> None:
    provider = trace.get_tracer_provider()
    if hasattr(provider, "force_flush"):
        try:
            provider.force_flush(timeout_millis=2000)
        except Exception:
            pass
    if hasattr(provider, "shutdown"):
        try:
            provider.shutdown()
        except Exception:
            pass


def get_tracer(name: str = "qa-kit"):
    return trace.get_tracer(name)


def inject_traceparent(carrier: Optional[Dict[str, Any]] = None) -> Optional[str]:
    holder: Dict[str, str] = {}
    _propagator.inject(holder)
    tp = holder.get("traceparent")
    if carrier is not None and tp:
        carrier["traceparent"] = tp
    return tp


def extract_context(traceparent: Optional[str]):
    if not traceparent:
        return None
    return _propagator.extract({"traceparent": traceparent})


def extract_carrier_context(headers: Mapping[str, str]):
    carrier = {str(k).lower(): str(v) for k, v in headers.items() if v}
    if not carrier:
        return None
    return _propagator.extract(carrier)


def setup_fastapi_tracing(app, service_name: str) -> None:
    init_tracing(service_name)
    tracer = get_tracer(service_name)

    @app.middleware("http")
    async def otel_http_middleware(request, call_next):
        if request.url.path in ("/metrics", "/health"):
            return await call_next(request)
        ctx = extract_carrier_context(request.headers)
        route = request.scope.get("route")
        route_path = getattr(route, "path", None) or request.url.path
        span_name = f"{request.method} {route_path}"
        with tracer.start_as_current_span(
            span_name,
            context=ctx,
            kind=SpanKind.SERVER,
            attributes={
                "http.method": request.method,
                "http.target": request.url.path,
                "http.route": route_path,
            },
        ) as span:
            try:
                response = await call_next(request)
                resolved_route = request.scope.get("route")
                resolved_path = getattr(resolved_route, "path", None)
                if resolved_path and resolved_path != route_path:
                    span.update_name(f"{request.method} {resolved_path}")
                    span.set_attribute("http.route", resolved_path)
                span.set_attribute("http.status_code", response.status_code)
                if response.status_code >= 500:
                    span.set_status(Status(StatusCode.ERROR))
                return response
            except Exception as exc:
                span.record_exception(exc)
                span.set_status(Status(StatusCode.ERROR, str(exc)))
                raise
