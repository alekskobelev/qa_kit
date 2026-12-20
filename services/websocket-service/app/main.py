from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timezone
import json
import logging
import os
import threading

from fastapi import FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from kafka import KafkaConsumer
from kafka.errors import KafkaError, KafkaTimeoutError
from prometheus_fastapi_instrumentator import Instrumentator
from sqlalchemy import text

from common.db import init_db as common_init_db
from common.tracing import init_sentry

from .manager import hub
from .tracing import setup_fastapi_tracing

init_sentry(__name__)

try:
    from .database import SessionLocal, engine
    from .models import Base, Order

    DB_ENABLED = True
except Exception:
    SessionLocal = None
    engine = None
    Base = None
    Order = None
    DB_ENABLED = False

try:
    from .kafka_client import emit

    KAFKA_ENABLED = True
except Exception:
    def emit(_: dict) -> bool:
        return False

    KAFKA_ENABLED = False


APP_NAME = "qa-websocket"
DEFAULT_CHANNEL = os.getenv("WS_DEFAULT_CHANNEL", "general")
KAFKA_BOOTSTRAP = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "").strip()
KAFKA_ORDER_TOPIC = os.getenv("KAFKA_ORDER_TOPIC", "order_events")
WS_ORDERS_CHANNEL = os.getenv("WS_ORDERS_CHANNEL", "orders")
WS_KAFKA_GROUP = os.getenv("WS_KAFKA_GROUP", "qa_websocket_orders")

logger = logging.getLogger("qa_ws")
logger.setLevel(logging.INFO)

if not logger.handlers:
    handler = logging.StreamHandler()
    formatter = logging.Formatter(
        "%(asctime)s | %(levelname)s | %(name)s | %(message)s"
    )
    handler.setFormatter(formatter)
    logger.addHandler(handler)


def now():
    return datetime.now(timezone.utc).isoformat()


def jdump(obj) -> str:
    try:
        return json.dumps(obj, ensure_ascii=False)
    except Exception:
        return str(obj)


def init_db() -> None:
    if not DB_ENABLED:
        return
    common_init_db(engine, base=Base)


def _order_events_consumer_loop(
    loop: asyncio.AbstractEventLoop, stop_event: threading.Event
) -> None:
    if not KAFKA_BOOTSTRAP:
        return
    while not stop_event.is_set():
        consumer = None
        try:
            consumer = KafkaConsumer(
                KAFKA_ORDER_TOPIC,
                bootstrap_servers=KAFKA_BOOTSTRAP,
                auto_offset_reset="latest",
                enable_auto_commit=True,
                group_id=WS_KAFKA_GROUP,
                consumer_timeout_ms=1000,
            )
            while not stop_event.is_set():
                for message in consumer:
                    if stop_event.is_set():
                        break
                    try:
                        data = json.loads(message.value.decode("utf-8"))
                    except Exception:
                        continue
                    if not isinstance(data, dict):
                        continue
                    payload = {
                        "type": "order_event",
                        "channel": WS_ORDERS_CHANNEL,
                        "event": data,
                        "ts": now(),
                    }
                    fut = asyncio.run_coroutine_threadsafe(
                        hub.broadcast_json(WS_ORDERS_CHANNEL, payload), loop
                    )
                    try:
                        fut.result(timeout=2.0)
                    except Exception:
                        pass
        except (KafkaTimeoutError, KafkaError, Exception) as exc:
            logger.warning("Order events consumer error in websocket-service: %s", exc)
            stop_event.wait(2.0)
        finally:
            if consumer is not None:
                try:
                    consumer.close()
                except Exception:
                    pass


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    stop_event = threading.Event()
    loop = asyncio.get_running_loop()
    thread = threading.Thread(
        target=_order_events_consumer_loop,
        args=(loop, stop_event),
        daemon=True,
    )
    thread.start()
    try:
        yield
    finally:
        stop_event.set()
        thread.join(timeout=2.0)


app = FastAPI(title="QA Kit WebSocket Service", version="0.2.0", lifespan=lifespan)

origins = os.getenv(
    "CORS_ALLOW_ORIGINS",
    "http://localhost:8090,http://localhost:8091,http://localhost:8088,http://127.0.0.1:8090,http://127.0.0.1:8091,http://127.0.0.1:8088",
).split(",")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in origins if o.strip()],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

setup_fastapi_tracing(app, "websocket-service")
Instrumentator(
    excluded_handlers=["/health", "/metrics"],
    should_group_status_codes=False,
).instrument(app).expose(app)


@app.get("/health")
def health():
    logger.info("HTTP /health")
    if not DB_ENABLED:
        raise HTTPException(status_code=503, detail="Database integration is disabled")
    try:
        with SessionLocal() as db:
            db.execute(text("SELECT 1"))
    except Exception as exc:
        logger.exception("Database health check failed")
        raise HTTPException(
            status_code=503,
            detail="PostgreSQL is unavailable",
        ) from exc
    return {"status": "ok", "service": APP_NAME}


@app.get("/stats")
def stats():
    s = hub.stats()
    logger.info("HTTP /stats %s", jdump(s))
    return s


@app.post("/broadcast")
async def broadcast(message: str, channel: str = DEFAULT_CHANNEL):
    payload = {"type": "broadcast", "channel": channel, "message": message, "ts": now()}

    logger.info("HTTP BROADCAST IN channel=%s message=%s", channel, message)

    sent = await hub.broadcast_json(channel, payload)

    logger.info(
        "HTTP BROADCAST OUT channel=%s connections=%s payload=%s",
        channel,
        sent,
        jdump(payload),
    )

    await run_in_threadpool(emit, {"source": APP_NAME, **payload})

    return {"ok": True, "channel": channel, "connections": sent}


async def send_ack(ws: WebSocket, request_id: str):
    out = {"type": "ack", "request_id": request_id, "ts": now()}
    await ws.send_json(out)
    logger.info("WS OUT payload=%s", jdump(out))


async def send_event(ws: WebSocket, name: str, request_id: str, extra=None):
    out = {
        "type": "event",
        "name": name,
        "request_id": request_id,
        "ts": now(),
        "extra": extra or {},
    }
    await ws.send_json(out)
    logger.info("WS OUT payload=%s", jdump(out))
    await run_in_threadpool(emit, {"source": APP_NAME, **out})


@app.websocket("/ws")
async def ws_endpoint(
    websocket: WebSocket,
    channel: str = Query(DEFAULT_CHANNEL),
):
    await hub.connect(websocket, channel)

    hello = {
        "type": "system",
        "message": f"connected to '{channel}'",
        "ts": now(),
    }
    await websocket.send_json(hello)
    logger.info("WS CONNECT channel=%s", channel)
    logger.info("WS OUT payload=%s", jdump(hello))

    try:
        while True:
            try:
                msg = await websocket.receive_json()
            except WebSocketDisconnect:
                raise
            except json.JSONDecodeError:
                err = {
                    "type": "error",
                    "request_id": "no-id",
                    "message": "invalid JSON",
                    "ts": now(),
                }
                await websocket.send_json(err)
                logger.info("WS OUT payload=%s", jdump(err))
                continue
            except Exception as exc:
                logger.warning("WS receive error on channel=%s: %s", channel, exc)
                break

            if not isinstance(msg, dict):
                err = {
                    "type": "error",
                    "request_id": "no-id",
                    "message": "message must be a JSON object",
                    "ts": now(),
                }
                await websocket.send_json(err)
                logger.info("WS OUT payload=%s", jdump(err))
                continue

            logger.info("WS IN channel=%s payload=%s", channel, jdump(msg))

            action = msg.get("action")
            raw_payload = msg.get("payload")
            payload = {} if raw_payload is None else raw_payload
            request_id = str(msg.get("request_id") or "no-id")

            if not isinstance(action, str) or not action.strip():
                err = {
                    "type": "error",
                    "request_id": request_id,
                    "message": "action must be a non-empty string",
                    "ts": now(),
                }
                await websocket.send_json(err)
                logger.info("WS OUT payload=%s", jdump(err))
                continue

            if not isinstance(payload, dict):
                err = {
                    "type": "error",
                    "request_id": request_id,
                    "message": "payload must be a JSON object",
                    "ts": now(),
                }
                await websocket.send_json(err)
                logger.info("WS OUT payload=%s", jdump(err))
                continue

            if action == "get_order":
                if not DB_ENABLED:
                    err = {
                        "type": "error",
                        "request_id": request_id,
                        "message": "db integration is disabled",
                        "ts": now(),
                    }
                    await websocket.send_json(err)
                    logger.info("WS OUT payload=%s", jdump(err))
                    continue

                raw_id = payload.get("id")
                if isinstance(raw_id, (bool, float)):
                    order_id = None
                else:
                    try:
                        order_id = int(raw_id)
                    except (TypeError, ValueError):
                        order_id = None
                if order_id is None:
                    err = {
                        "type": "error",
                        "request_id": request_id,
                        "message": "payload.id must be an integer",
                        "ts": now(),
                    }
                    await websocket.send_json(err)
                    logger.info("WS OUT payload=%s", jdump(err))
                    continue

                await send_ack(websocket, request_id)
                with SessionLocal() as db:
                    order = db.get(Order, order_id)

                out = {
                    "type": "order",
                    "request_id": request_id,
                    "data": None
                    if not order
                    else {
                        "id": order.id,
                        "customer": order.customer,
                        "status": order.status,
                        "created_at": str(order.created_at),
                    },
                    "ts": now(),
                }

                await websocket.send_json(out)
                logger.info("WS OUT payload=%s", jdump(out))

                await send_event(
                    websocket, "order.viewed", request_id, extra={"id": order_id}
                )

            elif action in ("echo", "triplet_demo", "broadcast", "list_orders"):
                if action == "list_orders" and not DB_ENABLED:
                    err = {
                        "type": "error",
                        "request_id": request_id,
                        "message": "db integration is disabled",
                        "ts": now(),
                    }
                    await websocket.send_json(err)
                    logger.info("WS OUT payload=%s", jdump(err))
                    continue

                await send_ack(websocket, request_id)

                if action == "echo":
                    out = {
                        "type": "echo",
                        "request_id": request_id,
                        "data": payload,
                        "ts": now(),
                    }
                    await websocket.send_json(out)
                    logger.info("WS OUT payload=%s", jdump(out))

                    await send_event(websocket, "ws.echo", request_id, extra=payload)

                elif action == "triplet_demo":
                    step1 = {
                        "type": "step",
                        "request_id": request_id,
                        "step": 1,
                        "message": "first response",
                        "ts": now(),
                    }
                    step2 = {
                        "type": "step",
                        "request_id": request_id,
                        "step": 2,
                        "message": "second response",
                        "ts": now(),
                    }

                    await websocket.send_json(step1)
                    logger.info("WS OUT payload=%s", jdump(step1))

                    await websocket.send_json(step2)
                    logger.info("WS OUT payload=%s", jdump(step2))

                    await send_event(websocket, "ws.triplet_demo", request_id)

                elif action == "broadcast":
                    msg_text = payload.get("message", "")
                    out = {
                        "type": "message",
                        "channel": channel,
                        "message": msg_text,
                        "ts": now(),
                    }
                    await hub.broadcast_json(channel, out)

                    logger.info("WS BROADCAST channel=%s payload=%s", channel, jdump(out))
                    await run_in_threadpool(emit, {"source": APP_NAME, **out})

                elif action == "list_orders":
                    with SessionLocal() as db:
                        orders = db.query(Order).order_by(Order.id.desc()).limit(5).all()

                    out = {
                        "type": "orders",
                        "request_id": request_id,
                        "data": [
                            {"id": o.id, "customer": o.customer, "status": o.status}
                            for o in orders
                        ],
                        "ts": now(),
                    }

                    await websocket.send_json(out)
                    logger.info("WS OUT payload=%s", jdump(out))

                    await send_event(websocket, "order.listed", request_id)

            else:
                err = {
                    "type": "error",
                    "request_id": request_id,
                    "message": f"unknown action: {action}",
                    "ts": now(),
                }
                await websocket.send_json(err)
                logger.info("WS OUT payload=%s", jdump(err))

    except WebSocketDisconnect:
        logger.info("WS DISCONNECT channel=%s", channel)

    except Exception as e:
        logger.exception("WS ERROR channel=%s err=%s", channel, str(e))
        try:
            await websocket.close()
        except Exception:
            pass
    finally:
        hub.disconnect(websocket, channel)
