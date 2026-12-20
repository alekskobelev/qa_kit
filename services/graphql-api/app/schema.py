import os
import uuid
from typing import List, Optional

from opentelemetry.trace import SpanKind
from sqlalchemy.orm import Session
import strawberry

from common.db import init_db as common_init_db
from common.lifecycle import (
    ALLOWED_TRANSITIONS,
    STATUS_CREATED,
    invalidate_order_cache,
)

from .db import Base, SessionLocal, engine
from .kafka_client import publish_order_event
from .models import Order
from .tracing import get_tracer, inject_traceparent

DEFAULT_REDIS_URL = os.getenv("REDIS_URL", "redis://redis:6379/0")
tracer = get_tracer("graphql-api")


def init_db() -> None:
    common_init_db(engine, base=Base)


def get_session() -> Session:
    return SessionLocal()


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


@strawberry.type
class OrderType:
    id: int
    customer: str
    status: str


@strawberry.type
class Query:
    @strawberry.field
    def orders(self, page: int = 1, per_page: int = 100) -> List[OrderType]:
        page = max(1, page)
        per_page = min(max(1, per_page), 500)
        session = get_session()
        try:
            items = (
                session.query(Order)
                .order_by(Order.id.desc())
                .offset((page - 1) * per_page)
                .limit(per_page)
                .all()
            )
            return [
                OrderType(id=o.id, customer=o.customer, status=o.status) for o in items
            ]
        finally:
            session.close()

    @strawberry.field
    def orders_count(self) -> int:
        session = get_session()
        try:
            return session.query(Order).count()
        finally:
            session.close()

    @strawberry.field
    def order(self, id: int) -> Optional[OrderType]:
        session = get_session()
        try:
            o = session.query(Order).filter(Order.id == id).first()
            if not o:
                return None
            return OrderType(id=o.id, customer=o.customer, status=o.status)
        finally:
            session.close()


@strawberry.type
class Mutation:
    @strawberry.mutation
    def create_order(self, customer: str) -> OrderType:
        customer_clean = customer.strip()
        if not customer_clean:
            raise ValueError("customer is required")
        session = get_session()
        try:
            order = Order(customer=customer_clean, status=STATUS_CREATED)
            session.add(order)
            session.commit()
            session.refresh(order)
            invalidate_order_cache(order.id, default_url=DEFAULT_REDIS_URL)
            _emit_order_event("order_created", order)
            return OrderType(id=order.id, customer=order.customer, status=order.status)
        finally:
            session.close()

    @strawberry.mutation
    def change_status(self, id: int, status: str) -> OrderType:
        new_status = status.strip()
        session = get_session()
        try:
            order = session.query(Order).filter(Order.id == id).first()
            if not order:
                raise ValueError("order not found")

            allowed = ALLOWED_TRANSITIONS.get(order.status, set())
            if new_status not in allowed:
                raise ValueError(
                    f"Cannot change status from '{order.status}' to '{new_status}'"
                )

            order.status = new_status
            session.add(order)
            session.commit()
            session.refresh(order)
            invalidate_order_cache(order.id, default_url=DEFAULT_REDIS_URL)
            _emit_order_event("order_status_changed", order)
            return OrderType(id=order.id, customer=order.customer, status=order.status)
        finally:
            session.close()


schema = strawberry.Schema(query=Query, mutation=Mutation)
