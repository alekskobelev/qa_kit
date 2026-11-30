from datetime import datetime
from decimal import Decimal
from typing import Optional

from pydantic import BaseModel


class OrderCreate(BaseModel):
    customer: str
    customer_id: Optional[int] = None
    comment: Optional[str] = None


class OrderResponse(BaseModel):
    id: int
    customer: str
    status: str
    customer_id: Optional[int] = None
    total_amount: Decimal = Decimal("0")
    currency: str = "RUB"
    comment: Optional[str] = None

    class Config:
        from_attributes = True


class CustomerResponse(BaseModel):
    id: int
    name: str
    email: str
    city: str
    segment: str
    created_at: Optional[datetime] = None

    class Config:
        from_attributes = True


class ProductResponse(BaseModel):
    id: int
    sku: str
    title: str
    category: str
    price: Decimal
    created_at: Optional[datetime] = None

    class Config:
        from_attributes = True


class PageMeta(BaseModel):
    total: int
    page: int
    per_page: int
    pages: int
