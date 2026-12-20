import threading
from typing import Any, Dict

from fastapi import APIRouter

from .redis_client import cache_get_json, cache_set_json
from .schemas import ChaosConfig

CHAOS_KEY = "qa_kit:chaos"

_DEFAULT_CHAOS: Dict[str, Any] = {
    "slow_payment_ms": 0,
    "force_payment_503": False,
    "allow_invalid_transition": False,
    "skip_cache_invalidation": False,
}
_chaos_lock = threading.Lock()
_memory_chaos: Dict[str, Any] = dict(_DEFAULT_CHAOS)

router = APIRouter(prefix="/chaos", tags=["Chaos"])


def get_chaos_config() -> Dict[str, Any]:
    cached = cache_get_json(CHAOS_KEY)
    if isinstance(cached, dict):
        merged = dict(_DEFAULT_CHAOS)
        merged.update(cached)
        with _chaos_lock:
            _memory_chaos.update(merged)
        return merged
    with _chaos_lock:
        return dict(_memory_chaos)


def set_chaos_config(cfg: ChaosConfig) -> Dict[str, Any]:
    data = cfg.model_dump()
    with _chaos_lock:
        _memory_chaos.update(data)
    # Persist without TTL so volatile-lru never evicts active chaos flags.
    cache_set_json(CHAOS_KEY, data, ttl_seconds=None)
    return dict(data)


@router.get("", response_model=ChaosConfig)
def read_chaos():
    return get_chaos_config()


@router.post("", response_model=ChaosConfig)
def update_chaos(payload: ChaosConfig):
    return set_chaos_config(payload)


@router.post("/reset", response_model=ChaosConfig)
def reset_chaos():
    return set_chaos_config(ChaosConfig())
