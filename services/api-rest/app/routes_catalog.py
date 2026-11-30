from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from .database import SessionLocal
from .models import Customer, Product
from .schemas import CustomerResponse, ProductResponse
from .pagination import DEFAULT_PER_PAGE, MAX_PER_PAGE, paginate

router = APIRouter(tags=["Catalog"])


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@router.get("/customers", response_model=list[CustomerResponse])
async def list_customers(
    response: Response,
    page: int = Query(1, ge=1),
    per_page: int = Query(DEFAULT_PER_PAGE, ge=1, le=MAX_PER_PAGE),
    db: Session = Depends(get_db),
):
    query = db.query(Customer).order_by(Customer.id)
    return paginate(query, response, page, per_page)


@router.get("/products", response_model=list[ProductResponse])
async def list_products(
    response: Response,
    page: int = Query(1, ge=1),
    per_page: int = Query(DEFAULT_PER_PAGE, ge=1, le=MAX_PER_PAGE),
    db: Session = Depends(get_db),
):
    query = db.query(Product).order_by(Product.id)
    return paginate(query, response, page, per_page)
