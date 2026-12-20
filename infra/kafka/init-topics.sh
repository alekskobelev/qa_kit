#!/bin/sh
set -eu

BROKERS="${KAFKA_BOOTSTRAP_SERVERS:-kafka:9092}"
PARTITIONS="${KAFKA_DEFAULT_PARTITIONS:-3}"
REPLICATION="${KAFKA_DEFAULT_REPLICATION:-1}"
RETENTION_MS="${KAFKA_DEFAULT_RETENTION_MS:-604800000}"

create_topic() {
  topic="$1"
  if rpk topic list --brokers "$BROKERS" | awk 'NR>1 {print $1}' | grep -Fxq "$topic"; then
    echo "Topic '$topic' already exists"
  else
    rpk topic create "$topic" \
      --brokers "$BROKERS" \
      -p "$PARTITIONS" \
      -r "$REPLICATION" \
      -c "retention.ms=$RETENTION_MS"
    echo "Created topic '$topic'"
  fi
}

create_topic "${KAFKA_ORDER_TOPIC:-order_events}"
create_topic "${KAFKA_WS_TOPIC:-ws_events}"
create_topic "${KAFKA_DLQ_TOPIC:-order_events_dlq}"
