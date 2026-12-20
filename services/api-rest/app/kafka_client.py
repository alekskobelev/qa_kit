import os

from common.kafka_client import publish_json

bootstrap_servers = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "kafka:9092")


def publish(topic: str, value: dict) -> bool:
    return publish_json(topic, value, bootstrap_servers=bootstrap_servers)
