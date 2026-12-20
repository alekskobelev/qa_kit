import os

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from .database import SessionLocal
from .models import Customer, Product
from .pagination import DEFAULT_PER_PAGE, MAX_PER_PAGE, paginate
from .redis_client import cache_get_json, cache_set_json, get_redis
from .schemas import CustomerResponse, ProductResponse

router = APIRouter(tags=["Catalog"])
CATALOG_CACHE_TTL = int(os.getenv("CATALOG_CACHE_TTL", "60"))

_PAGINATION_HEADER_SCHEMA = {
    "X-Total-Count": {"description": "Total records", "schema": {"type": "integer"}},
    "X-Page": {"description": "Current page", "schema": {"type": "integer"}},
    "X-Per-Page": {"description": "Page size", "schema": {"type": "integer"}},
    "X-Total-Pages": {"description": "Total pages", "schema": {"type": "integer"}},
}


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@router.get(
    "/customers",
    response_model=list[CustomerResponse],
    responses={200: {"headers": _PAGINATION_HEADER_SCHEMA}},
)
def list_customers(
    response: Response,
    page: int = Query(1, ge=1),
    per_page: int = Query(DEFAULT_PER_PAGE, ge=1, le=MAX_PER_PAGE),
    db: Session = Depends(get_db),
):
    query = db.query(Customer).order_by(Customer.id)
    return paginate(query, response, page, per_page)


@router.get(
    "/products",
    response_model=list[ProductResponse],
    responses={
        200: {
            "headers": {
                **_PAGINATION_HEADER_SCHEMA,
                "X-Cache": {"description": "Redis cache status", "schema": {"type": "string"}},
            }
        }
    },
)
def list_products(
    response: Response,
    page: int = Query(1, ge=1),
    per_page: int = Query(DEFAULT_PER_PAGE, ge=1, le=MAX_PER_PAGE),
    db: Session = Depends(get_db),
):
    cache_key = f"products:p{page}:n{per_page}"
    if get_redis() is not None:
        cached = cache_get_json(cache_key)
        if cached is not None:
            for header_name, header_val in cached.get("headers", {}).items():
                response.headers[header_name] = header_val
            response.headers["X-Cache"] = "HIT"
            return cached.get("items", [])

    query = db.query(Product).order_by(Product.id)
    items = paginate(query, response, page, per_page)
    serialized = [
        ProductResponse.model_validate(item).model_dump(mode="json")
        for item in items
    ]
    pagination_headers = {
        h: response.headers[h]
        for h in ("X-Total-Count", "X-Page", "X-Per-Page", "X-Total-Pages")
        if h in response.headers
    }
    if cache_set_json(
        cache_key,
        {"items": serialized, "headers": pagination_headers},
        ttl_seconds=CATALOG_CACHE_TTL,
    ):
        response.headers["X-Cache"] = "MISS"
    else:
        response.headers["X-Cache"] = "BYPASS"
    return serialized
