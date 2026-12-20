import json
import logging
import os
import threading
from typing import Any, Dict, Optional

from kafka import KafkaProducer
from kafka.errors import KafkaError, KafkaTimeoutError

logger = logging.getLogger(__name__)

_lock = threading.Lock()
_producers: Dict[str, Dict[str, Any]] = {}


def _resolve_servers(bootstrap_servers: Optional[str]) -> str:
    if bootstrap_servers is not None:
        return bootstrap_servers.strip()
    return os.getenv("KAFKA_BOOTSTRAP_SERVERS", "").strip()


def _acquire_producer_entry(bootstrap_servers: Optional[str] = None) -> Optional[Dict[str, Any]]:
    servers = _resolve_servers(bootstrap_servers)
    if not servers:
        return None
    with _lock:
        entry = _producers.get(servers)
        if entry is None:
            try:
                client = KafkaProducer(
                    bootstrap_servers=servers,
                    value_serializer=lambda v: json.dumps(v).encode("utf-8"),
                    request_timeout_ms=3000,
                    max_block_ms=3000,
                )
                entry = {
                    "servers": servers,
                    "client": client,
                    "inflight": 0,
                    "broken": False,
                }
                _producers[servers] = entry
            except (KafkaTimeoutError, KafkaError, Exception) as exc:
                logger.warning("Kafka producer unavailable (%s): %s", servers, exc)
                return None
        entry["inflight"] += 1
        return entry


def get_producer(bootstrap_servers: Optional[str] = None) -> Optional[KafkaProducer]:
    servers = _resolve_servers(bootstrap_servers)
    if not servers:
        return None
    with _lock:
        entry = _producers.get(servers)
        if entry is not None and not entry["broken"]:
            return entry["client"]
    entry = _acquire_producer_entry(servers)
    if entry is None:
        return None
    with _lock:
        entry["inflight"] -= 1
    return entry["client"]


def reset_producer(bootstrap_servers: Optional[str] = None) -> None:
    servers = _resolve_servers(bootstrap_servers)
    to_close: Optional[KafkaProducer] = None
    with _lock:
        entry = _producers.pop(servers, None)
        if entry is not None:
            entry["broken"] = True
            if entry["inflight"] == 0:
                to_close = entry["client"]
    if to_close is not None:
        try:
            to_close.close(timeout=1.0)
        except Exception:
            pass


def publish_json(
    topic: str,
    value: dict,
    bootstrap_servers: Optional[str] = None,
    timeout: float = 5.0,
) -> bool:
    entry = _acquire_producer_entry(bootstrap_servers)
    if entry is None:
        logger.warning("Kafka producer unavailable; skipping event %s", value.get("type"))
        return False

    client: KafkaProducer = entry["client"]
    order_id = value.get("order_id") if isinstance(value, dict) else None
    key_bytes = str(order_id).encode("utf-8") if order_id is not None else None
    to_close: Optional[KafkaProducer] = None
    try:
        client.send(topic, key=key_bytes, value=value).get(timeout=timeout)
        return True
    except (KafkaTimeoutError, KafkaError, Exception) as exc:
        logger.warning("Failed to publish Kafka event to %s: %s", topic, exc)
        with _lock:
            entry["broken"] = True
            if _producers.get(entry["servers"]) is entry:
                _producers.pop(entry["servers"], None)
        return False
    finally:
        with _lock:
            entry["inflight"] -= 1
            if entry["broken"] and entry["inflight"] == 0:
                to_close = client
        if to_close is not None:
            try:
                to_close.close(timeout=1.0)
            except Exception:
                pass
