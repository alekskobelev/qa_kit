from contextlib import asynccontextmanager
import json
import logging
import os
from typing import Optional

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.openapi.utils import get_openapi
from prometheus_fastapi_instrumentator import Instrumentator
from pydantic import BaseModel
from sqlalchemy import text

from common.db import init_db as common_init_db
from common.tracing import init_sentry

from .chaos import router as chaos_router
from .database import SessionLocal, engine
from .models import Base, Order, OrderItem, Payment
from .pagination import PAGINATION_HEADERS
from .redis_client import ping_redis
from .routes_catalog import router as catalog_router
from .routes_orders import (
    STATUS_CREATED,
    change_status_by_id,
    emit_event,
    router as orders_router,
)
from .tracing import setup_fastapi_tracing
from .websocket_manager import manager

logger = logging.getLogger(__name__)
init_sentry(__name__)

RESET_ORDERS = os.getenv("RESET_ORDERS_ON_START", "false").lower() == "true"


def init_db() -> None:
    drop_tables = (
        [OrderItem.__table__, Payment.__table__, Order.__table__]
        if RESET_ORDERS
        else None
    )
    common_init_db(engine, base=Base, drop_tables=drop_tables)


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    yield


class HealthResponse(BaseModel):
    status: str
    postgres: str = "ok"
    redis: Optional[str] = None


app = FastAPI(title="QA Kit REST API", version="0.1.0", lifespan=lifespan, docs_url=None)

origins = os.getenv(
    "CORS_ALLOW_ORIGINS",
    "http://localhost:8090,http://localhost:8091,http://localhost:8087,http://127.0.0.1:8090,http://127.0.0.1:8091,http://127.0.0.1:8087",
).split(",")
ALLOWED_ORIGINS = [o.strip() for o in origins if o.strip()]

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=[
        "Content-Type",
        "Accept",
        "Idempotency-Key",
        "X-Request-ID",
        "traceparent",
        "tracestate",
        "Cache-Control",
        "Pragma",
    ],
    expose_headers=[*PAGINATION_HEADERS, "X-Cache"],
)


@app.get("/docs", include_in_schema=False)
def swagger_ui_docs(request: Request):
    prefix = request.headers.get("x-forwarded-prefix", "").rstrip("/")
    if prefix not in ("", "/api"):
        prefix = ""
    return get_swagger_ui_html(
        openapi_url=f"{prefix}/openapi.json",
        title=f"{app.title} - Swagger UI",
    )

setup_fastapi_tracing(app, "api-rest")
Instrumentator(
    excluded_handlers=["/health", "/metrics"],
    should_group_status_codes=False,
).instrument(app).expose(app)


@app.get("/health", response_model=HealthResponse)
def health():
    db = SessionLocal()
    try:
        db.execute(text("SELECT 1"))
    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail="PostgreSQL is unavailable",
        ) from exc
    finally:
        db.close()
    return {
        "status": "ok",
        "postgres": "ok",
        "redis": ping_redis(),
    }


def _ws_create_order_sync(customer: str) -> dict:
    with SessionLocal() as db:
        order = Order(customer=customer, status=STATUS_CREATED)
        db.add(order)
        db.commit()
        db.refresh(order)
        return {"id": order.id, "customer": order.customer, "status": order.status}


def _ws_get_order_sync(order_id: int) -> Optional[dict]:
    with SessionLocal() as db:
        order = db.query(Order).filter(Order.id == order_id).first()
        if not order:
            return None
        return {"id": order.id, "customer": order.customer, "status": order.status}


def _parse_int_id(raw_id) -> Optional[int]:
    if isinstance(raw_id, (bool, float)):
        return None
    try:
        return int(raw_id)
    except (TypeError, ValueError):
        return None


@app.websocket("/ws/orders")
async def orders_ws(websocket: WebSocket):
    origin = websocket.headers.get("origin")
    if origin and origin.rstrip("/") not in ALLOWED_ORIGINS:
        logger.warning("Rejected WebSocket connection from disallowed origin: %s", origin)
        await websocket.close(code=1008)
        return
    await manager.connect(websocket)
    try:
        while True:
            raw = await websocket.receive_text()
            try:
                data = json.loads(raw)
            except Exception:
                await websocket.send_text(
                    json.dumps({"type": "error", "error": "invalid_json"})
                )
                continue

            if not isinstance(data, dict):
                await websocket.send_text(
                    json.dumps(
                        {"type": "error", "error": "message must be a JSON object"}
                    )
                )
                continue

            action = data.get("action")

            if action == "ping":
                await websocket.send_text(json.dumps({"type": "pong"}))
                continue

            if action == "create_order":
                customer = data.get("customer")
                if not customer or not isinstance(customer, str) or not customer.strip():
                    await websocket.send_text(
                        json.dumps(
                            {
                                "type": "error",
                                "action": "create_order",
                                "error": "customer is required",
                            }
                        )
                    )
                    continue

                order_data = await run_in_threadpool(_ws_create_order_sync, customer.strip())
                await emit_event("order_created", order_data)

                await websocket.send_text(
                    json.dumps(
                        {
                            "type": "result",
                            "action": "create_order",
                            "order": order_data,
                        }
                    )
                )
                continue

            if action == "change_status":
                order_id = data.get("order_id")
                new_status = data.get("status")

                if order_id is None or not isinstance(new_status, str) or not new_status.strip():
                    await websocket.send_text(
                        json.dumps(
                            {
                                "type": "error",
                                "action": "change_status",
                                "error": "order_id and non-empty string status are required",
                            }
                        )
                    )
                    continue

                order_id_int = _parse_int_id(order_id)
                if order_id_int is None:
                    await websocket.send_text(
                        json.dumps(
                            {
                                "type": "error",
                                "action": "change_status",
                                "error": "order_id must be integer",
                            }
                        )
                    )
                    continue

                try:
                    updated = await change_status_by_id(order_id_int, new_status.strip())
                except HTTPException as exc:
                    await websocket.send_text(
                        json.dumps(
                            {
                                "type": "error",
                                "action": "change_status",
                                "error": exc.detail,
                            }
                        )
                    )
                    continue

                await websocket.send_text(
                    json.dumps(
                        {
                            "type": "result",
                            "action": "change_status",
                            "order": {
                                "id": updated["id"],
                                "customer": updated["customer"],
                                "status": updated["status"],
                            },
                        }
                    )
                )
                continue

            if action == "get_order":
                order_id = data.get("order_id")
                if order_id is None:
                    await websocket.send_text(
                        json.dumps(
                            {
                                "type": "error",
                                "action": "get_order",
                                "error": "order_id is required",
                            }
                        )
                    )
                    continue

                order_id_int = _parse_int_id(order_id)
                if order_id_int is None:
                    await websocket.send_text(
                        json.dumps(
                            {
                                "type": "error",
                                "action": "get_order",
                                "error": "order_id must be integer",
                            }
                        )
                    )
                    continue

                order_data = await run_in_threadpool(_ws_get_order_sync, order_id_int)
                if not order_data:
                    await websocket.send_text(
                        json.dumps(
                            {
                                "type": "error",
                                "action": "get_order",
                                "error": "order not found",
                            }
                        )
                    )
                    continue

                await websocket.send_text(
                    json.dumps(
                        {
                            "type": "result",
                            "action": "get_order",
                            "order": order_data,
                        }
                    )
                )
                continue

            await websocket.send_text(
                json.dumps(
                    {
                        "type": "error",
                        "error": "unknown_action",
                        "raw_action": action,
                    }
                )
            )
    except WebSocketDisconnect:
        pass
    except Exception as exc:
        logger.warning("WebSocket /ws/orders closed with error: %s", exc)
    finally:
        manager.disconnect(websocket)


app.include_router(orders_router)
app.include_router(catalog_router)
app.include_router(chaos_router)


def custom_openapi():
    if app.openapi_schema:
        return app.openapi_schema
    schema = get_openapi(
        title=app.title,
        version=app.version,
        routes=app.routes,
    )
    metrics_get = schema.get("paths", {}).get("/metrics", {}).get("get")
    if isinstance(metrics_get, dict):
        resp_200 = metrics_get.setdefault("responses", {}).setdefault("200", {})
        resp_200["description"] = resp_200.get("description") or "Successful Response"
        resp_200["content"] = {"text/plain": {"schema": {"type": "string"}}}
    app.openapi_schema = schema
    return app.openapi_schema


app.openapi = custom_openapi
