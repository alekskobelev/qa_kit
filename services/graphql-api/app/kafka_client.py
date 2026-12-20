import os

from common.kafka_client import publish_json

KAFKA_BOOTSTRAP_SERVERS = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "kafka:9092").strip()
KAFKA_ORDER_TOPIC = os.getenv("KAFKA_ORDER_TOPIC", "order_events")


def publish_order_event(payload: dict) -> bool:
    if not KAFKA_BOOTSTRAP_SERVERS:
        return False
    return publish_json(
        KAFKA_ORDER_TOPIC,
        payload,
        bootstrap_servers=KAFKA_BOOTSTRAP_SERVERS,
    )
