import math
from typing import Any, Sequence

from fastapi import Response

DEFAULT_PER_PAGE = 100
MAX_PER_PAGE = 500

PAGINATION_HEADERS = [
    "X-Total-Count",
    "X-Page",
    "X-Per-Page",
    "X-Total-Pages",
]


def normalize_pagination(page: int, per_page: int) -> tuple[int, int]:
    if page < 1:
        page = 1
    if per_page < 1:
        per_page = DEFAULT_PER_PAGE
    if per_page > MAX_PER_PAGE:
        per_page = MAX_PER_PAGE
    return page, per_page


def set_pagination_headers(
    response: Response, page: int, per_page: int, total: int, pages: int
) -> None:
    response.headers["X-Total-Count"] = str(total)
    response.headers["X-Page"] = str(page)
    response.headers["X-Per-Page"] = str(per_page)
    response.headers["X-Total-Pages"] = str(pages)


def paginate(
    query,
    response: Response,
    page: int = 1,
    per_page: int = DEFAULT_PER_PAGE,
) -> Sequence[Any]:
    """Возвращает одну страницу выборки и проставляет заголовки пагинации."""
    page, per_page = normalize_pagination(page, per_page)

    total = query.order_by(None).count()
    pages = max(1, math.ceil(total / per_page)) if total else 1
    items = (
        []
        if page > pages
        else query.offset((page - 1) * per_page).limit(per_page).all()
    )
    set_pagination_headers(response, page, per_page, total, pages)
    return items
