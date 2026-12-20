import json
import logging
import os
import threading
from typing import Any, Dict, Optional

import redis

logger = logging.getLogger(__name__)

STATUS_CREATED = "created"
STATUS_PAID = "paid"
STATUS_SHIPPED = "shipped"
STATUS_DELIVERED = "delivered"
STATUS_CANCELLED = "cancelled"

ALLOWED_TRANSITIONS = {
    STATUS_CREATED: {STATUS_PAID, STATUS_CANCELLED},
    STATUS_PAID: {STATUS_SHIPPED, STATUS_CANCELLED},
    STATUS_SHIPPED: {STATUS_DELIVERED},
    STATUS_DELIVERED: set(),
    STATUS_CANCELLED: set(),
}

_redis_lock = threading.Lock()
_clients: Dict[str, redis.Redis] = {}


def order_cache_key(order_id: int) -> str:
    return f"order:{order_id}"


def _resolve_redis_url(default_url: Optional[str] = None) -> str:
    if "REDIS_URL" in os.environ:
        return os.environ["REDIS_URL"].strip()
    return (default_url or "").strip()


def get_redis(default_url: Optional[str] = None) -> Optional[redis.Redis]:
    url = _resolve_redis_url(default_url)
    if not url:
        return None
    with _redis_lock:
        client = _clients.get(url)
        if client is None:
            client = redis.Redis.from_url(
                url,
                decode_responses=True,
                socket_connect_timeout=1.0,
                socket_timeout=1.0,
            )
            _clients[url] = client
        return client


def ping_redis(default_url: Optional[str] = None) -> str:
    client = get_redis(default_url)
    if client is None:
        return "disabled"
    try:
        client.ping()
        return "ok"
    except Exception as exc:
        logger.warning("Redis ping failed: %s", exc)
        return "unavailable"


def cache_get_json(key: str, default_url: Optional[str] = None) -> Optional[Any]:
    client = get_redis(default_url)
    if client is None:
        return None
    try:
        raw = client.get(key)
        if raw is None:
            return None
        return json.loads(raw)
    except Exception as exc:
        logger.warning("Redis GET failed for key=%s: %s", key, exc)
        return None


def cache_set_json(
    key: str,
    value: Any,
    ttl_seconds: Optional[int] = 30,
    default_url: Optional[str] = None,
) -> bool:
    client = get_redis(default_url)
    if client is None:
        return False
    try:
        serialized = json.dumps(value, default=str)
        if ttl_seconds is None:
            client.set(key, serialized)
        else:
            client.setex(key, ttl_seconds, serialized)
        return True
    except Exception as exc:
        logger.warning("Redis SET failed for key=%s: %s", key, exc)
        return False


def cache_delete(key: str, default_url: Optional[str] = None) -> None:
    client = get_redis(default_url)
    if client is None:
        return
    try:
        client.delete(key)
    except Exception as exc:
        logger.warning("Redis DELETE failed for key=%s: %s", key, exc)


def invalidate_order_cache(
    order_id: int, default_url: Optional[str] = None
) -> None:
    cache_delete(order_cache_key(order_id), default_url=default_url)
