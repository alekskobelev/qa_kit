from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
import os
import signal
import threading
import time

from kafka import KafkaConsumer
from kafka.errors import KafkaError, KafkaTimeoutError
from kafka.structs import OffsetAndMetadata, TopicPartition
from opentelemetry.trace import SpanKind, Status, StatusCode
from prometheus_client import CONTENT_TYPE_LATEST, Counter, generate_latest
from sqlalchemy.exc import IntegrityError, OperationalError

from common.db import (
    check_db_health,
    create_db_engine,
    init_db as common_init_db,
    make_session_factory,
)
from common.kafka_client import publish_json
from common.models import Base, OrderEvent
from common.tracing import (
    extract_context,
    get_tracer,
    init_sentry,
    init_tracing,
    shutdown_tracing,
)

init_sentry(__name__)
init_tracing("worker-kafka")
tracer = get_tracer("worker-kafka")

bootstrap_servers = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "kafka:9092").strip()
topic = os.getenv("KAFKA_ORDER_TOPIC", "order_events")
dlq_topic = os.getenv("KAFKA_DLQ_TOPIC", "order_events_dlq")
max_retries = max(1, int(os.getenv("WORKER_MAX_RETRIES", "3")))
metrics_port = int(os.getenv("WORKER_METRICS_PORT", "8010"))
logger = logging.getLogger(__name__)

engine = create_db_engine()
SessionLocal = make_session_factory(engine)

WORKER_MESSAGES = Counter(
    "worker_kafka_messages_total",
    "Total Kafka order events processed by worker-kafka",
    ["status"],
)
_consumer_ready = False
_shutdown_event = threading.Event()


def _handle_signal(_signum, _frame) -> None:
    _shutdown_event.set()


class _WorkerHttpHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args) -> None:
        return

    def do_GET(self) -> None:
        if self.path == "/health":
            try:
                check_db_health(SessionLocal)
                payload = {
                    "status": "ok" if _consumer_ready else "starting",
                    "service": "worker-kafka",
                    "consumer_ready": _consumer_ready,
                }
                code = 200 if _consumer_ready else 503
            except Exception:
                payload = {"status": "error", "detail": "PostgreSQL is unavailable"}
                code = 503
            body = json.dumps(payload).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        if self.path == "/metrics":
            body = generate_latest()
            self.send_response(200)
            self.send_header("Content-Type", CONTENT_TYPE_LATEST)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        self.send_response(404)
        self.end_headers()


def _start_http_server() -> ThreadingHTTPServer:
    httpd = ThreadingHTTPServer(("0.0.0.0", metrics_port), _WorkerHttpHandler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    return httpd


def init_db() -> None:
    common_init_db(engine, base=Base)


def connect_consumer():
    for _ in range(15):
        if _shutdown_event.is_set():
            return None
        try:
            return KafkaConsumer(
                topic,
                bootstrap_servers=bootstrap_servers,
                auto_offset_reset="earliest",
                enable_auto_commit=False,
                group_id="qa_worker",
                consumer_timeout_ms=1000,
            )
        except (KafkaTimeoutError, KafkaError):
            _shutdown_event.wait(2)
    return None


def _commit_offset(consumer, message) -> None:
    consumer.commit(
        {
            TopicPartition(message.topic, message.partition): OffsetAndMetadata(
                message.offset + 1, ""
            )
        }
    )


def _send_to_dlq(message, reason: str, parsed_data=None) -> bool:
    raw_text = ""
    if message.value is not None:
        raw_text = message.value.decode("utf-8", errors="replace")
    dlq_payload = {
        "source": "worker-kafka",
        "original_topic": message.topic,
        "partition": message.partition,
        "offset": message.offset,
        "reason": reason,
        "payload": parsed_data,
        "raw_value": raw_text,
    }
    sent = publish_json(dlq_topic, dlq_payload, bootstrap_servers=bootstrap_servers)
    if not sent:
        logger.error("Failed to send offset %s to DLQ %s", message.offset, dlq_topic)
    return sent


def _parse_strict_int(raw_id) -> int:
    if isinstance(raw_id, (bool, float)):
        raise ValueError(f"order_id must be integer, got {type(raw_id).__name__}")
    return int(raw_id)


class PermanentEventError(Exception):
    pass


def _persist_event(data: dict) -> str:
    event_id = data.get("event_id")
    order_id = _parse_strict_int(data["order_id"])
    for attempt in range(1, max_retries + 1):
        session = SessionLocal()
        try:
            event = OrderEvent(
                event_id=event_id,
                type=str(data.get("type", "")),
                order_id=order_id,
                customer=str(data.get("customer", "")),
                status=str(data.get("status", "")),
            )
            session.add(event)
            session.commit()
            return "processed"
        except IntegrityError as exc:
            session.rollback()
            duplicate = (
                event_id is not None
                and session.query(OrderEvent.id)
                .filter_by(event_id=event_id)
                .first()
                is not None
            )
            if duplicate:
                return "duplicate"
            raise PermanentEventError(str(exc)) from exc
        except OperationalError:
            session.rollback()
            if attempt >= max_retries:
                raise
            time.sleep(0.5 * attempt)
        except (TypeError, ValueError) as exc:
            session.rollback()
            raise PermanentEventError(str(exc)) from exc
        finally:
            session.close()
    return "error"


def main():
    global _consumer_ready
    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)

    httpd = _start_http_server()
    init_db()
    consumer = connect_consumer()
    if consumer is None:
        if _shutdown_event.is_set():
            httpd.shutdown()
            return
        raise RuntimeError("Kafka consumer did not become available")
    _consumer_ready = True

    try:
        while not _shutdown_event.is_set():
            for message in consumer:
                if _shutdown_event.is_set():
                    break
                try:
                    data = json.loads(message.value.decode("utf-8"))
                except Exception as exc:
                    logger.error(
                        "Sending malformed Kafka message at offset %s to DLQ: %s",
                        message.offset,
                        exc,
                    )
                    if _send_to_dlq(message, f"invalid_json: {exc}"):
                        WORKER_MESSAGES.labels("dlq").inc()
                        _commit_offset(consumer, message)
                    continue

                if not isinstance(data, dict) or data.get("order_id") is None:
                    logger.error(
                        "Sending invalid event payload at offset %s to DLQ: %s",
                        message.offset,
                        data,
                    )
                    if _send_to_dlq(message, "missing_order_id", parsed_data=data):
                        WORKER_MESSAGES.labels("dlq").inc()
                        _commit_offset(consumer, message)
                    continue

                try:
                    order_id_int = _parse_strict_int(data["order_id"])
                except (TypeError, ValueError) as exc:
                    logger.error(
                        "Sending invalid order_id at offset %s to DLQ: %s",
                        message.offset,
                        exc,
                    )
                    if _send_to_dlq(message, f"invalid_order_id: {exc}", parsed_data=data):
                        WORKER_MESSAGES.labels("dlq").inc()
                        _commit_offset(consumer, message)
                    continue

                ctx = extract_context(data.get("traceparent"))
                with tracer.start_as_current_span(
                    f"kafka.consume.{topic}",
                    context=ctx,
                    kind=SpanKind.CONSUMER,
                    attributes={
                        "messaging.system": "kafka",
                        "messaging.destination": topic,
                        "order.id": order_id_int,
                        "order.event_type": data.get("type", ""),
                    },
                ) as span:
                    try:
                        outcome = _persist_event(data)
                        WORKER_MESSAGES.labels(outcome).inc()
                        _commit_offset(consumer, message)
                    except PermanentEventError as exc:
                        logger.error(
                            "Sending permanent-error event at offset %s to DLQ: %s",
                            message.offset,
                            exc,
                        )
                        span.record_exception(exc)
                        span.set_status(Status(StatusCode.ERROR, str(exc)))
                        if _send_to_dlq(message, f"permanent_error: {exc}", parsed_data=data):
                            WORKER_MESSAGES.labels("dlq").inc()
                            _commit_offset(consumer, message)
                    except OperationalError as exc:
                        logger.warning(
                            "Transient DB error at offset %s; skipping commit for retry: %s",
                            message.offset,
                            exc,
                        )
                        span.record_exception(exc)
                        span.set_status(Status(StatusCode.ERROR, str(exc)))
                        WORKER_MESSAGES.labels("transient_error").inc()
                        _shutdown_event.wait(1.0)
                    except Exception as exc:
                        logger.exception(
                            "Unexpected error processing offset %s; sending to DLQ",
                            message.offset,
                        )
                        span.record_exception(exc)
                        span.set_status(Status(StatusCode.ERROR, str(exc)))
                        if _send_to_dlq(message, f"unexpected_error: {exc}", parsed_data=data):
                            WORKER_MESSAGES.labels("dlq").inc()
                            _commit_offset(consumer, message)
    finally:
        _consumer_ready = False
        try:
            consumer.close()
        except Exception:
            pass
        try:
            httpd.shutdown()
        except Exception:
            pass
        shutdown_tracing()


if __name__ == "__main__":
    main()
