from concurrent import futures
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import signal
import threading
import time
import uuid

import grpc
from grpc_reflection.v1alpha import reflection
from opentelemetry.trace import SpanKind, Status, StatusCode
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from sqlalchemy.orm import Session

from common.db import check_db_health, init_db
from common.lifecycle import (
    ALLOWED_TRANSITIONS,
    STATUS_CREATED,
    invalidate_order_cache,
)
from common.tracing import (
    extract_carrier_context,
    get_tracer,
    init_sentry,
    init_tracing,
    inject_traceparent,
    shutdown_tracing,
)

from . import db
from . import order_pb2
from . import order_pb2_grpc
from .kafka_client import publish_order_event
from .models import Order

init_sentry(__name__)
init_tracing("grpc-service")
tracer = get_tracer("grpc-service")

DEFAULT_REDIS_URL = os.getenv("REDIS_URL", "redis://redis:6379/0")
GRPC_METRICS_PORT = int(os.getenv("GRPC_METRICS_PORT", "8000"))

GRPC_REQUESTS = Counter(
    "grpc_requests_total",
    "Total gRPC requests handled by OrderService",
    ["method", "code"],
)
GRPC_LATENCY = Histogram(
    "grpc_request_duration_seconds",
    "Latency of gRPC OrderService methods",
    ["method"],
)


def _extract_grpc_context(context):
    if context is None:
        return None
    metadata = context.invocation_metadata() or ()
    carrier = {str(k).lower(): str(v) for k, v in metadata}
    return extract_carrier_context(carrier)


def _emit_order_event(event_type: str, order: Order) -> None:
    payload = {
        "event_id": str(uuid.uuid4()),
        "type": event_type,
        "order_id": order.id,
        "customer": order.customer,
        "status": order.status,
    }
    with tracer.start_as_current_span(
        f"kafka.publish.{event_type}",
        kind=SpanKind.PRODUCER,
        attributes={"order.id": order.id, "order.status": order.status},
    ):
        inject_traceparent(payload)
        publish_order_event(payload)


class OrderService(order_pb2_grpc.OrderServiceServicer):
    def _get_session(self) -> Session:
        return db.SessionLocal()

    def _to_response(self, order: Order) -> order_pb2.OrderResponse:
        return order_pb2.OrderResponse(
            id=order.id,
            customer=order.customer,
            status=order.status,
            error="",
        )

    def GetOrder(self, request, context):
        t0 = time.perf_counter()
        code_label = "OK"
        ctx = _extract_grpc_context(context)
        try:
            with tracer.start_as_current_span(
                "grpc.OrderService/GetOrder",
                context=ctx,
                kind=SpanKind.SERVER,
                attributes={"rpc.system": "grpc", "order.id": request.id},
            ) as span:
                session = self._get_session()
                try:
                    order = session.query(Order).filter(Order.id == request.id).first()
                    if not order:
                        code_label = "NOT_FOUND"
                        span.set_status(Status(StatusCode.ERROR, "order not found"))
                        context.abort(grpc.StatusCode.NOT_FOUND, "order not found")
                    return self._to_response(order)
                finally:
                    session.close()
        except grpc.RpcError:
            raise
        except Exception as exc:
            code_label = "INTERNAL"
            raise
        finally:
            GRPC_REQUESTS.labels("GetOrder", code_label).inc()
            GRPC_LATENCY.labels("GetOrder").observe(time.perf_counter() - t0)

    def CreateOrder(self, request, context):
        t0 = time.perf_counter()
        code_label = "OK"
        ctx = _extract_grpc_context(context)
        try:
            with tracer.start_as_current_span(
                "grpc.OrderService/CreateOrder",
                context=ctx,
                kind=SpanKind.SERVER,
                attributes={"rpc.system": "grpc"},
            ) as span:
                customer = request.customer.strip()
                if not customer:
                    code_label = "INVALID_ARGUMENT"
                    span.set_status(Status(StatusCode.ERROR, "customer is required"))
                    context.abort(grpc.StatusCode.INVALID_ARGUMENT, "customer is required")
                session = self._get_session()
                try:
                    order = Order(customer=customer, status=STATUS_CREATED)
                    session.add(order)
                    session.commit()
                    session.refresh(order)
                    invalidate_order_cache(order.id, default_url=DEFAULT_REDIS_URL)
                    _emit_order_event("order_created", order)
                    return self._to_response(order)
                finally:
                    session.close()
        except grpc.RpcError:
            raise
        except Exception:
            code_label = "INTERNAL"
            raise
        finally:
            GRPC_REQUESTS.labels("CreateOrder", code_label).inc()
            GRPC_LATENCY.labels("CreateOrder").observe(time.perf_counter() - t0)

    def ChangeStatus(self, request, context):
        t0 = time.perf_counter()
        code_label = "OK"
        ctx = _extract_grpc_context(context)
        try:
            with tracer.start_as_current_span(
                "grpc.OrderService/ChangeStatus",
                context=ctx,
                kind=SpanKind.SERVER,
                attributes={
                    "rpc.system": "grpc",
                    "order.id": request.id,
                    "order.target_status": request.status,
                },
            ) as span:
                new_status = request.status.strip()
                session = self._get_session()
                try:
                    order = session.query(Order).filter(Order.id == request.id).first()
                    if not order:
                        code_label = "NOT_FOUND"
                        span.set_status(Status(StatusCode.ERROR, "order not found"))
                        context.abort(grpc.StatusCode.NOT_FOUND, "order not found")
                    allowed = ALLOWED_TRANSITIONS.get(order.status, set())
                    if new_status not in allowed:
                        msg = f"Cannot change status from '{order.status}' to '{new_status}'"
                        code_label = "FAILED_PRECONDITION"
                        span.set_status(Status(StatusCode.ERROR, msg))
                        context.abort(grpc.StatusCode.FAILED_PRECONDITION, msg)
                    order.status = new_status
                    session.add(order)
                    session.commit()
                    session.refresh(order)
                    invalidate_order_cache(order.id, default_url=DEFAULT_REDIS_URL)
                    _emit_order_event("order_status_changed", order)
                    return self._to_response(order)
                finally:
                    session.close()
        except grpc.RpcError:
            raise
        except Exception:
            code_label = "INTERNAL"
            raise
        finally:
            GRPC_REQUESTS.labels("ChangeStatus", code_label).inc()
            GRPC_LATENCY.labels("ChangeStatus").observe(time.perf_counter() - t0)


class _MetricsHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args) -> None:
        return

    def do_GET(self) -> None:
        if self.path == "/health":
            try:
                check_db_health(db.SessionLocal)
                body = json.dumps({"status": "ok", "service": "grpc-service"}).encode("utf-8")
                self.send_response(200)
            except Exception:
                body = json.dumps(
                    {"status": "error", "detail": "PostgreSQL is unavailable"}
                ).encode("utf-8")
                self.send_response(503)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        if self.path == "/metrics":
            data = generate_latest()
            self.send_response(200)
            self.send_header("Content-Type", CONTENT_TYPE_LATEST)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return

        self.send_response(404)
        self.end_headers()


def _start_metrics_server() -> ThreadingHTTPServer:
    httpd = ThreadingHTTPServer(("0.0.0.0", GRPC_METRICS_PORT), _MetricsHandler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    return httpd


def serve():
    init_db(db.engine, base=db.Base)
    httpd = _start_metrics_server()

    server = grpc.server(futures.ThreadPoolExecutor(max_workers=10))
    order_pb2_grpc.add_OrderServiceServicer_to_server(OrderService(), server)
    reflection.enable_server_reflection(
        ("qa.OrderService", reflection.SERVICE_NAME),
        server,
    )
    server.add_insecure_port("[::]:50051")
    server.start()
    print(f"gRPC OrderService started on :50051 (metrics/health on :{GRPC_METRICS_PORT})")

    stop_event = threading.Event()

    def _handle_signal(_signum, _frame):
        stop_event.set()

    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)

    try:
        stop_event.wait()
    finally:
        server.stop(grace=5).wait()
        try:
            httpd.shutdown()
        except Exception:
            pass
        shutdown_tracing()


if __name__ == "__main__":
    serve()
