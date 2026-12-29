from datetime import datetime, timezone
from decimal import Decimal
import json
import logging
import os
from typing import Optional
import uuid

from fastapi import APIRouter, Body, Depends, Header, HTTPException, Query, Response
from fastapi.concurrency import run_in_threadpool
from opentelemetry.trace import SpanKind
from pydantic import BaseModel
from sqlalchemy.orm import Session

from common.lifecycle import (
    ALLOWED_TRANSITIONS,
    STATUS_CANCELLED,
    STATUS_CREATED,
    STATUS_DELIVERED,
    STATUS_PAID,
    STATUS_SHIPPED,
    order_cache_key as _order_cache_key,
)

from .chaos import get_chaos_config
from .database import SessionLocal
from .kafka_client import publish
from .mock_client import authorize_payment, fetch_shipping_quote
from .models import Customer, Order, OrderEvent, OrderItem, Payment, Product
from .pagination import DEFAULT_PER_PAGE, MAX_PER_PAGE, paginate
from .redis_client import cache_delete, cache_get_json, cache_set_json, get_redis
from .schemas import (
    OrderCreate,
    OrderEventResponse,
    OrderPayRequest,
    OrderResponse,
)
from .tracing import get_tracer, inject_traceparent
from .websocket_manager import manager

router = APIRouter(prefix="/orders", tags=["Orders"])
tracer = get_tracer("api-rest")
logger = logging.getLogger(__name__)

VALID_STATUSES = set(ALLOWED_TRANSITIONS.keys())
KAFKA_ORDER_TOPIC = os.getenv("KAFKA_ORDER_TOPIC", "order_events")
ORDER_CACHE_TTL = int(os.getenv("ORDER_CACHE_TTL", "30"))
IDEMPOTENCY_TTL = int(os.getenv("PAYMENT_IDEMPOTENCY_TTL", "300"))


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _serialize_order(order: Order) -> dict:
    return OrderResponse.model_validate(order).model_dump(mode="json")


def get_order_or_404(order_id: int, db: Session, for_update: bool = False) -> Order:
    q = db.query(Order).filter(Order.id == order_id)
    if for_update:
        q = q.with_for_update()
    order = q.first()
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
    return order


def validate_customer_exists(customer_id: Optional[int], db: Session) -> Optional[Customer]:
    if customer_id is None:
        return None
    customer = db.query(Customer).filter(Customer.id == customer_id).first()
    if not customer:
        raise HTTPException(
            status_code=404,
            detail=f"Customer {customer_id} not found",
        )
    return customer


def build_event_payload(event_type: str, order: Order | dict) -> dict:
    if isinstance(order, dict):
        order_id = order["id"]
        customer = order["customer"]
        status = order["status"]
    else:
        order_id = order.id
        customer = order.customer
        status = order.status
    payload = {
        "event_id": str(uuid.uuid4()),
        "type": event_type,
        "order_id": order_id,
        "customer": customer,
        "status": status,
    }
    inject_traceparent(payload)
    return payload


def send_kafka_event(payload: dict) -> bool:
    return publish(KAFKA_ORDER_TOPIC, payload)


async def emit_event(event_type: str, order: Order | dict) -> None:
    order_id = order["id"] if isinstance(order, dict) else order.id
    order_status = order["status"] if isinstance(order, dict) else order.status
    with tracer.start_as_current_span(
        f"kafka.publish.{event_type}",
        kind=SpanKind.PRODUCER,
        attributes={
            "messaging.system": "kafka",
            "messaging.destination": KAFKA_ORDER_TOPIC,
            "order.id": order_id,
            "order.status": order_status,
        },
    ):
        payload = build_event_payload(event_type, order)
        published = await run_in_threadpool(send_kafka_event, payload)
        if not published:
            logger.error(
                "Kafka event delivery failed for type=%s order_id=%s",
                event_type,
                order_id,
            )
        await manager.broadcast(json.dumps(payload))


class ErrorDetail(BaseModel):
    detail: str


_PAGINATION_HEADER_SCHEMA = {
    "X-Total-Count": {"description": "Total records", "schema": {"type": "integer"}},
    "X-Page": {"description": "Current page", "schema": {"type": "integer"}},
    "X-Per-Page": {"description": "Page size", "schema": {"type": "integer"}},
    "X-Total-Pages": {"description": "Total pages", "schema": {"type": "integer"}},
}
_ERR_400 = {400: {"model": ErrorDetail, "description": "Invalid request or state transition"}}
_ERR_404 = {404: {"model": ErrorDetail, "description": "Resource not found"}}
_ERR_PAY = {
    400: {"model": ErrorDetail, "description": "Invalid state transition or payment error"},
    402: {"model": ErrorDetail, "description": "Payment declined"},
    403: {"model": ErrorDetail, "description": "Payment blocked by risk check"},
    404: {"model": ErrorDetail, "description": "Order not found"},
    503: {"model": ErrorDetail, "description": "Payment gateway temporarily unavailable"},
}


def _validate_transition(current_status: str, new_status: str, chaos_cfg: dict) -> None:
    if new_status not in VALID_STATUSES:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid order status '{new_status}'",
        )
    allowed = ALLOWED_TRANSITIONS.get(current_status, set())
    if new_status not in allowed and not chaos_cfg.get("allow_invalid_transition"):
        raise HTTPException(
            status_code=400,
            detail=f"Cannot change status from '{current_status}' to '{new_status}'",
        )


def _apply_status_change_sync(order_id: int, new_status: str, refund_on_cancel: bool = False) -> dict:
    chaos_cfg = get_chaos_config()
    with SessionLocal() as db:
        order = get_order_or_404(order_id, db, for_update=True)
        _validate_transition(order.status, new_status, chaos_cfg)
        if refund_on_cancel and new_status == STATUS_CANCELLED:
            for pmt in order.payments:
                if pmt.status == "succeeded":
                    pmt.status = "refunded"
        order.status = new_status
        db.add(order)
        db.commit()
        db.refresh(order)
        if not chaos_cfg.get("skip_cache_invalidation"):
            cache_delete(_order_cache_key(order.id))
        return _serialize_order(order)


async def change_status_by_id(
    order_id: int, new_status: str, refund_on_cancel: bool = False
) -> dict:
    serialized = await run_in_threadpool(
        _apply_status_change_sync, order_id, new_status, refund_on_cancel
    )
    await emit_event("order_status_changed", serialized)
    return serialized


async def change_status(order: Order, new_status: str, db: Session) -> Order:
    chaos_cfg = get_chaos_config()
    _validate_transition(order.status, new_status, chaos_cfg)
    order.status = new_status
    db.add(order)
    db.commit()
    db.refresh(order)
    if not chaos_cfg.get("skip_cache_invalidation"):
        cache_delete(_order_cache_key(order.id))
    await emit_event("order_status_changed", order)
    return order


def _create_order_sync(payload: OrderCreate) -> tuple[dict, Optional[str], bool]:
    with SessionLocal() as db:
        customer_obj = validate_customer_exists(payload.customer_id, db)

        total_amount = Decimal("0")
        order_items: list[OrderItem] = []

        if payload.items:
            product_ids = {item.product_id for item in payload.items}
            products = {
                p.id: p
                for p in db.query(Product).filter(Product.id.in_(product_ids)).all()
            }
            missing = sorted(product_ids - set(products.keys()))
            if missing:
                raise HTTPException(
                    status_code=404,
                    detail=f"Products not found: {missing}",
                )
            for item in payload.items:
                product = products[item.product_id]
                line_total = product.price * item.quantity
                total_amount += line_total
                order_items.append(
                    OrderItem(
                        product_id=product.id,
                        quantity=item.quantity,
                        unit_price=product.price,
                    )
                )

        if payload.city is not None:
            city = payload.city.strip() or None
        else:
            city = customer_obj.city if customer_obj else None
        return (
            {
                "customer": payload.customer,
                "customer_id": payload.customer_id,
                "comment": payload.comment,
                "city": city,
                "total_amount": total_amount,
                "items": [
                    {
                        "product_id": it.product_id,
                        "quantity": it.quantity,
                        "unit_price": it.unit_price,
                    }
                    for it in order_items
                ],
            },
            city,
            bool(order_items),
        )


def _persist_new_order_sync(draft: dict) -> dict:
    with SessionLocal() as db:
        order = Order(
            customer=draft["customer"],
            status=STATUS_CREATED,
            customer_id=draft["customer_id"],
            total_amount=draft["total_amount"],
            comment=draft["comment"],
        )
        for item_data in draft["items"]:
            order.items.append(OrderItem(**item_data))
        db.add(order)
        db.commit()
        db.refresh(order)
        return _serialize_order(order)


@router.post("", response_model=OrderResponse, responses={**_ERR_404})
async def create_order(payload: OrderCreate):
    draft, city, has_items = await run_in_threadpool(_create_order_sync, payload)
    if city and has_items:
        quote = await run_in_threadpool(fetch_shipping_quote, city)
        if quote and quote.get("cost") is not None:
            shipping_cost = Decimal(str(quote["cost"]))
            draft["total_amount"] += shipping_cost
            shipping_note = f"Доставка ({city}): {shipping_cost} RUB"
            draft["comment"] = (
                f"{draft['comment']} · {shipping_note}"
                if draft["comment"]
                else shipping_note
            )
    serialized = await run_in_threadpool(_persist_new_order_sync, draft)
    await emit_event("order_created", serialized)
    return serialized


@router.get(
    "",
    response_model=list[OrderResponse],
    responses={200: {"headers": _PAGINATION_HEADER_SCHEMA}},
)
def list_orders(
    response: Response,
    page: int = Query(1, ge=1, description="Номер страницы, начиная с 1"),
    per_page: int = Query(
        DEFAULT_PER_PAGE, ge=1, le=MAX_PER_PAGE, description="Строк на страницу"
    ),
    status: Optional[str] = Query(None, description="Фильтр по статусу"),
    db: Session = Depends(get_db),
):
    query = db.query(Order)
    if status:
        query = query.filter(Order.status == status)
    return paginate(query.order_by(Order.id.desc()), response, page, per_page)


@router.get(
    "/{order_id}",
    response_model=OrderResponse,
    responses={
        200: {
            "headers": {
                "X-Cache": {"description": "Redis cache status", "schema": {"type": "string"}}
            }
        },
        **_ERR_404,
    },
)
def get_order(
    order_id: int, response: Response, db: Session = Depends(get_db)
):
    cache_key = _order_cache_key(order_id)
    if get_redis() is not None:
        cached = cache_get_json(cache_key)
        if cached is not None:
            response.headers["X-Cache"] = "HIT"
            return cached

    order = get_order_or_404(order_id, db)
    serialized = _serialize_order(order)
    if cache_set_json(cache_key, serialized, ttl_seconds=ORDER_CACHE_TTL):
        response.headers["X-Cache"] = "MISS"
    else:
        response.headers["X-Cache"] = "BYPASS"
    return serialized


@router.get("/{order_id}/events", response_model=list[OrderEventResponse], responses={**_ERR_404})
def list_order_events(order_id: int, db: Session = Depends(get_db)):
    get_order_or_404(order_id, db)
    return (
        db.query(OrderEvent)
        .filter(OrderEvent.order_id == order_id)
        .order_by(OrderEvent.id.desc())
        .all()
    )


def _prepare_payment_sync(
    order_id: int, idempotency_key: Optional[str]
) -> tuple[Optional[dict], Decimal, dict]:
    if idempotency_key:
        cached = cache_get_json(f"idemp:pay:{order_id}:{idempotency_key}")
        if isinstance(cached, dict) and cached.get("id") == order_id:
            return cached, Decimal("0"), {}

    chaos_cfg = get_chaos_config()
    with SessionLocal() as db:
        order = get_order_or_404(order_id, db)
        _validate_transition(order.status, STATUS_PAID, chaos_cfg)
        return None, (order.total_amount or Decimal("0")), chaos_cfg


def _record_declined_payment_sync(
    order_id: int, method: str, amount: Decimal, chaos_cfg: dict
) -> None:
    with SessionLocal() as db:
        order = get_order_or_404(order_id, db, for_update=True)
        payment = Payment(
            order_id=order.id,
            amount=order.total_amount or amount,
            method=method,
            status="declined",
            paid_at=None,
        )
        db.add(payment)
        db.commit()
        if not chaos_cfg.get("skip_cache_invalidation"):
            cache_delete(_order_cache_key(order.id))


def _finalize_paid_order_sync(
    order_id: int,
    method: str,
    amount: Decimal,
    chaos_cfg: dict,
    idempotency_key: Optional[str],
) -> dict:
    with SessionLocal() as db:
        order = get_order_or_404(order_id, db, for_update=True)
        _validate_transition(order.status, STATUS_PAID, chaos_cfg)
        payment = Payment(
            order_id=order.id,
            amount=order.total_amount or amount,
            method=method,
            status="succeeded",
            paid_at=datetime.now(timezone.utc),
        )
        order.status = STATUS_PAID
        db.add(payment)
        db.add(order)
        db.commit()
        db.refresh(order)
        if not chaos_cfg.get("skip_cache_invalidation"):
            cache_delete(_order_cache_key(order.id))
        serialized = _serialize_order(order)
        if idempotency_key:
            cache_set_json(
                f"idemp:pay:{order.id}:{idempotency_key}",
                serialized,
                ttl_seconds=IDEMPOTENCY_TTL,
            )
        return serialized


@router.post("/{order_id}/pay", response_model=OrderResponse, responses=_ERR_PAY)
async def pay_order(
    order_id: int,
    payload: Optional[OrderPayRequest] = Body(default=None),
    idempotency_key: Optional[str] = Header(default=None, alias="Idempotency-Key"),
):
    cached_resp, order_total, chaos_cfg = await run_in_threadpool(
        _prepare_payment_sync, order_id, idempotency_key
    )
    if cached_resp is not None:
        return cached_resp

    pay_req = payload or OrderPayRequest()
    ok, code, auth_body = await run_in_threadpool(
        authorize_payment,
        order_id,
        order_total,
        pay_req.card_last4,
        chaos_cfg,
    )

    if not ok:
        if code == 503:
            logger.error(
                "Payment gateway 503 for order_id=%s: %s",
                order_id,
                auth_body,
            )
            raise HTTPException(
                status_code=503,
                detail="Payment gateway temporarily unavailable (simulated 503)",
            )
        await run_in_threadpool(
            _record_declined_payment_sync,
            order_id,
            pay_req.method,
            order_total,
            chaos_cfg,
        )
        reason = auth_body.get("reason") or auth_body.get("error") or "declined"
        raise HTTPException(
            status_code=402 if code == 402 else (403 if code == 403 else 400),
            detail=f"Payment declined: {reason}",
        )

    serialized = await run_in_threadpool(
        _finalize_paid_order_sync,
        order_id,
        pay_req.method,
        order_total,
        chaos_cfg,
        idempotency_key,
    )
    await emit_event("order_status_changed", serialized)
    return serialized


@router.post("/{order_id}/ship", response_model=OrderResponse, responses={**_ERR_400, **_ERR_404})
async def ship_order(order_id: int):
    return await change_status_by_id(order_id, STATUS_SHIPPED)


@router.post("/{order_id}/deliver", response_model=OrderResponse, responses={**_ERR_400, **_ERR_404})
async def deliver_order(order_id: int):
    return await change_status_by_id(order_id, STATUS_DELIVERED)


@router.post("/{order_id}/cancel", response_model=OrderResponse, responses={**_ERR_400, **_ERR_404})
async def cancel_order(order_id: int):
    return await change_status_by_id(order_id, STATUS_CANCELLED, refund_on_cancel=True)
