import os

from common.kafka_client import publish_json
from common.tracing import inject_traceparent

KAFKA_BOOTSTRAP = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "").strip()
KAFKA_TOPIC = os.getenv("KAFKA_WS_TOPIC", "ws_events")


def emit(event: dict) -> bool:
    if not KAFKA_BOOTSTRAP:
        return False
    payload = dict(event)
    inject_traceparent(payload)
    return publish_json(KAFKA_TOPIC, payload, bootstrap_servers=KAFKA_BOOTSTRAP)
