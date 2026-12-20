from datetime import datetime
from decimal import Decimal
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


class OrderItemCreate(BaseModel):
    product_id: int
    quantity: int = Field(1, ge=1, le=100)


class OrderCreate(BaseModel):
    customer: str = Field(..., min_length=1)
    customer_id: Optional[int] = None
    comment: Optional[str] = None
    city: Optional[str] = None
    items: list[OrderItemCreate] = Field(default_factory=list)

    @field_validator("customer")
    @classmethod
    def _validate_customer(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("customer must not be blank")
        return cleaned


class OrderPayRequest(BaseModel):
    method: str = "card"
    card_last4: str = Field("4242", pattern=r"^\d{4}$")


class OrderItemResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    product_id: int
    quantity: int
    unit_price: Decimal


class PaymentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    amount: Decimal
    method: str
    status: str
    paid_at: Optional[datetime] = None


class OrderEventResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    event_id: Optional[str] = None
    type: str
    order_id: int
    customer: str
    status: str
    created_at: Optional[datetime] = None


class OrderResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    customer: str
    status: str
    customer_id: Optional[int] = None
    total_amount: Decimal = Decimal("0")
    currency: str = "RUB"
    comment: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    items: list[OrderItemResponse] = Field(default_factory=list)
    payments: list[PaymentResponse] = Field(default_factory=list)


class CustomerResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    email: str
    city: str
    segment: str
    created_at: Optional[datetime] = None


class ProductResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    sku: str
    title: str
    category: str
    price: Decimal
    created_at: Optional[datetime] = None


class PageMeta(BaseModel):
    total: int
    page: int
    per_page: int
    pages: int


class ChaosConfig(BaseModel):
    slow_payment_ms: int = Field(0, ge=0, le=5000)
    force_payment_503: bool = False
    allow_invalid_transition: bool = False
    skip_cache_invalidation: bool = False
