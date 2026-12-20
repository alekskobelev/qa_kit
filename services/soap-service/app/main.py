import collections.abc
import http.cookies
import os
import sys
import time
from types import ModuleType
import urllib
import urllib.error
import urllib.parse
import urllib.request
from socketserver import ThreadingMixIn
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer, make_server

# Spyne 2.14's bundled six importer cannot resolve these dotted modules here.
_spyne_moves = ModuleType("spyne.util.six.moves")
_spyne_moves.__path__ = []
_spyne_moves.collections_abc = collections.abc
_spyne_moves.http_cookies = http.cookies
_spyne_moves.urllib = urllib
sys.modules.setdefault("spyne.util.six.moves", _spyne_moves)
for _module_name, _module in (
    ("collections_abc", collections.abc),
    ("http_cookies", http.cookies),
    ("urllib", urllib),
    ("urllib.error", urllib.error),
    ("urllib.parse", urllib.parse),
    ("urllib.request", urllib.request),
):
    sys.modules.setdefault(f"spyne.util.six.moves.{_module_name}", _module)

from opentelemetry.trace import SpanKind, Status, StatusCode
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from sentry_sdk.integrations.wsgi import SentryWsgiMiddleware
from spyne import Application, Integer, ServiceBase, Unicode, rpc
from spyne.model.complex import ComplexModel
from spyne.protocol.soap import Soap11
from spyne.server.wsgi import WsgiApplication

from common.db import (
    check_db_health,
    create_db_engine,
    init_db as common_init_db,
    make_session_factory,
)
from common.models import Base, Order
from common.tracing import (
    extract_carrier_context,
    get_tracer,
    init_sentry,
    init_tracing,
)

init_sentry(__name__)
init_tracing("soap-service")
tracer = get_tracer("soap-service")

MAX_BODY_BYTES = int(os.getenv("SOAP_MAX_BODY_BYTES", str(1024 * 1024)))
engine = create_db_engine()
SessionLocal = make_session_factory(engine)

SOAP_REQUESTS = Counter(
    "soap_http_requests_total",
    "Total HTTP requests handled by soap-service",
    ["method", "status"],
)
SOAP_LATENCY = Histogram(
    "soap_http_request_duration_seconds",
    "HTTP request latency for soap-service",
    ["method"],
)

CORS_HEADERS = [
    ("Access-Control-Allow-Origin", "*"),
    ("Access-Control-Allow-Methods", "GET, POST, OPTIONS"),
    ("Access-Control-Allow-Headers", "Content-Type, SOAPAction, traceparent"),
]


class OrderType(ComplexModel):
    id = Integer
    customer = Unicode
    status = Unicode
    error = Unicode


class OrderSoapService(ServiceBase):
    @rpc(Integer, _returns=OrderType)
    def GetOrder(ctx, id):
        with tracer.start_as_current_span(
            "soap.GetOrder",
            kind=SpanKind.INTERNAL,
            attributes={"order.id": id if id is not None else -1},
        ):
            if id is None or id <= 0:
                return OrderType(
                    id=0,
                    customer="",
                    status="",
                    error="order_id must be a positive integer",
                )
            session = SessionLocal()
            try:
                order = session.query(Order).filter(Order.id == id).first()
                if not order:
                    return OrderType(
                        id=0,
                        customer="",
                        status="",
                        error="order not found",
                    )
                return OrderType(
                    id=order.id,
                    customer=order.customer,
                    status=order.status,
                    error="",
                )
            finally:
                session.close()


def init_db() -> None:
    # Only ensure the orders table if auto-migrate is enabled (never fail on read-only DB).
    auto_raw = os.getenv("DB_AUTO_MIGRATE", "1").strip().lower()
    if auto_raw in {"0", "false", "no", "off"}:
        common_init_db(engine, base=Base, auto_migrate=False)
        return
    try:
        common_init_db(engine, base=Base)
    except Exception:
        check_db_health(SessionLocal)


soap_app = Application(
    [OrderSoapService],
    tns="qa.soap.orders",
    in_protocol=Soap11(validator="lxml"),
    out_protocol=Soap11(),
)

wsgi_app = SentryWsgiMiddleware(WsgiApplication(soap_app))


def _extract_wsgi_headers(environ: dict) -> dict[str, str]:
    headers: dict[str, str] = {}
    for key, val in environ.items():
        if key.startswith("HTTP_") and isinstance(val, str):
            header_name = key[5:].replace("_", "-").lower()
            headers[header_name] = val
    return headers


class HealthAwareWSGI:
    def __init__(self, application):
        self.application = application

    def _send_json_error(self, start_response, status_str: str, body: bytes):
        start_response(
            status_str,
            [
                ("Content-Type", "application/json"),
                ("Content-Length", str(len(body))),
                *CORS_HEADERS,
            ],
        )
        return [body]

    def __call__(self, environ, start_response):
        path = environ.get("PATH_INFO", "/")
        method = environ.get("REQUEST_METHOD", "GET").upper()

        if method == "OPTIONS":
            start_response(
                "204 No Content",
                [("Content-Length", "0"), *CORS_HEADERS],
            )
            return [b""]

        if path == "/health" and method == "GET":
            try:
                check_db_health(SessionLocal)
            except Exception:
                return self._send_json_error(
                    start_response,
                    "503 Service Unavailable",
                    b'{"status":"error","detail":"PostgreSQL is unavailable"}',
                )
            return self._send_json_error(
                start_response,
                "200 OK",
                b'{"status":"ok"}',
            )

        if path == "/metrics" and method == "GET":
            body = generate_latest()
            start_response(
                "200 OK",
                [
                    ("Content-Type", CONTENT_TYPE_LATEST),
                    ("Content-Length", str(len(body))),
                ],
            )
            return [body]

        raw_len = environ.get("CONTENT_LENGTH")
        if raw_len not in (None, ""):
            try:
                content_len = int(raw_len)
            except (TypeError, ValueError):
                return self._send_json_error(
                    start_response,
                    "400 Bad Request",
                    b'{"error":"invalid Content-Length header"}',
                )
            if content_len < 0:
                return self._send_json_error(
                    start_response,
                    "400 Bad Request",
                    b'{"error":"negative Content-Length header"}',
                )
            if content_len > MAX_BODY_BYTES:
                return self._send_json_error(
                    start_response,
                    "413 Payload Too Large",
                    b'{"error":"payload too large"}',
                )

        t0 = time.perf_counter()
        status_holder = {"code": 200}

        def cors_tracing_start_response(status_str, headers, exc_info=None):
            try:
                status_holder["code"] = int(str(status_str).split(" ", 1)[0])
            except Exception:
                status_holder["code"] = 500
            existing = {k.lower() for k, _ in headers}
            merged = list(headers)
            for hk, hv in CORS_HEADERS:
                if hk.lower() not in existing:
                    merged.append((hk, hv))
            return start_response(status_str, merged, exc_info)

        ctx = extract_carrier_context(_extract_wsgi_headers(environ))
        with tracer.start_as_current_span(
            f"SOAP {method} {path}",
            context=ctx,
            kind=SpanKind.SERVER,
            attributes={"http.method": method, "http.target": path},
        ) as span:
            try:
                result = self.application(environ, cors_tracing_start_response)
                span.set_attribute("http.status_code", status_holder["code"])
                if status_holder["code"] >= 500:
                    span.set_status(Status(StatusCode.ERROR))
                return result
            except Exception as exc:
                status_holder["code"] = 500
                span.record_exception(exc)
                span.set_status(Status(StatusCode.ERROR, str(exc)))
                raise
            finally:
                SOAP_REQUESTS.labels(method, str(status_holder["code"])).inc()
                SOAP_LATENCY.labels(method).observe(time.perf_counter() - t0)


health_aware_wsgi_app = HealthAwareWSGI(wsgi_app)


class ThreadingWSGIServer(ThreadingMixIn, WSGIServer):
    daemon_threads = True


if __name__ == "__main__":
    init_db()
    server = make_server(
        "0.0.0.0",
        8080,
        health_aware_wsgi_app,
        server_class=ThreadingWSGIServer,
        handler_class=WSGIRequestHandler,
    )
    print("SOAP service started on :8080 (/)")
    server.serve_forever()
