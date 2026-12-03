import os
import time
import json
import logging
import sentry_sdk
from sentry_sdk.integrations.logging import LoggingIntegration

from kafka import KafkaConsumer
from kafka.errors import KafkaTimeoutError
from kafka.structs import OffsetAndMetadata, TopicPartition
from sqlalchemy import create_engine, Column, Integer, String, DateTime, func, text
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import declarative_base, sessionmaker

sentry_dsn = os.getenv("SENTRY_DSN")
if not sentry_dsn:
    logging.getLogger(__name__).warning(
        "Sentry is disabled because SENTRY_DSN is not configured."
    )

sentry_sdk.init(
    dsn=sentry_dsn or None,
    environment=os.getenv("SENTRY_ENVIRONMENT", "local"),
    integrations=[
        LoggingIntegration(level=logging.WARNING, event_level=logging.ERROR)
    ],
)

database_url = os.getenv("DATABASE_URL")
bootstrap_servers = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "kafka:9092")
topic = os.getenv("KAFKA_ORDER_TOPIC", "order_events")
logger = logging.getLogger(__name__)

engine = create_engine(database_url, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

Base = declarative_base()


class OrderEvent(Base):
    __tablename__ = "order_events"

    id = Column(Integer, primary_key=True)
    event_id = Column(String, nullable=True, unique=True)
    type = Column(String, nullable=False)
    order_id = Column(Integer, nullable=False)
    customer = Column(String, nullable=False)
    status = Column(String, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


last_database_error = None
for _ in range(10):
    try:
        Base.metadata.create_all(bind=engine)
        with engine.begin() as connection:
            connection.execute(text(
                "ALTER TABLE order_events ADD COLUMN IF NOT EXISTS event_id VARCHAR"
            ))
            connection.execute(text(
                "CREATE UNIQUE INDEX IF NOT EXISTS uq_order_events_event_id "
                "ON order_events(event_id) WHERE event_id IS NOT NULL"
            ))
        break
    except OperationalError as exc:
        last_database_error = exc
        time.sleep(2)
else:
    raise RuntimeError(
        "PostgreSQL is unavailable after 10 startup attempts"
    ) from last_database_error


consumer = None

for _ in range(10):
    try:
        consumer = KafkaConsumer(
            topic,
            bootstrap_servers=bootstrap_servers,
            value_deserializer=lambda v: json.loads(v.decode("utf-8")),
            auto_offset_reset="earliest",
            enable_auto_commit=False,
            group_id="qa_worker",
        )
        break
    except KafkaTimeoutError:
        time.sleep(2)


def main():
    if consumer is None:
        raise RuntimeError("Kafka consumer did not become available")
    for message in consumer:
        data = message.value
        event_id = data.get("event_id")
        session = SessionLocal()
        try:
            event = OrderEvent(
                event_id=event_id,
                type=data.get("type", ""),
                order_id=data.get("order_id"),
                customer=data.get("customer", ""),
                status=data.get("status", ""),
            )
            session.add(event)
            session.commit()
        except IntegrityError:
            session.rollback()
            duplicate = (
                event_id is not None
                and session.query(OrderEvent.id).filter_by(event_id=event_id).first()
                is not None
            )
            if not duplicate:
                raise
        except Exception:
            session.rollback()
            logger.exception("Failed to persist Kafka order event")
            raise
        finally:
            session.close()

        consumer.commit(
            {
                TopicPartition(message.topic, message.partition): OffsetAndMetadata(
                    message.offset + 1, ""
                )
            }
        )


if __name__ == "__main__":
    main()
