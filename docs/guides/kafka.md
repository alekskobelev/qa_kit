# Kafka API на Redpanda

В Docker Compose Kafka broker реализован Redpanda. Внутренний bootstrap-адрес для сервисов — `kafka:9092`; с хоста доступен порт `localhost:9092`. Kafka UI: http://localhost:8081.

## Топики

В проекте используются основные топики, создаваемые автоматически скриптом `init-topics.sh`:

| Топик | Источник | Обработка |
|---|---|---|
| `order_events` | REST API, legacy WS (`8000/ws/orders`), GraphQL API и gRPC Service | `worker-kafka` идемпотентно сохраняет события в таблицу PostgreSQL `order_events` |
| `ws_events` | Отдельный WebSocket service на `8002` | Публикация событий WebSocket; отдельный consumer в Compose не настроен |
| `order_events_dlq` | `worker-kafka` при исчерпании ретраев | Активный DLQ-топик: после `WORKER_MAX_RETRIES=3` неудачных попыток обработки poison-pill сообщения отправляются сюда без падения воркера |

Не путайте WebSocket endpoints: сервис на `8000` обрабатывает команды заказов, сервис на `8002` — каналы, broadcast и учебный JSON-протокол.

## Формат событий заказов

`POST /orders` создаёт событие типа `order_created`; успешный переход статуса — `order_status_changed`. Пример:

```json
{
  "event_id": "уникальный UUID",
  "type": "order_created",
  "order_id": 1,
  "customer": "Alex",
  "status": "created"
}
```

Для перехода статуса меняются `type` и `status`; остальные показанные поля сохраняются. Consumer группы `qa_worker` читает `order_events` с `auto_offset_reset=earliest`. Таблица хранит `event_id`, тип, ID заказа, клиента, статус и время приёма. Уникальность `event_id` защищает от повторной записи одного и того же события.

## Создать события

Отправьте запросы в REST API:

```http
POST http://localhost:8000/orders
Content-Type: application/json

{"customer": "Alex"}
```

Для последовательно успешных переходов используйте `POST /orders/{id}/pay`, затем `/ship`, затем `/deliver`. Для отмены используйте `/cancel` из `created` или `paid`.

Legacy WebSocket `ws://localhost:8000/ws/orders` также поддерживает `create_order` и `change_status`; формат команд описан в [руководстве WebSocket](websocket.html).

## Посмотреть сообщения

В Kafka UI откройте нужный топик (`order_events` или `ws_events`) и его сообщения.

> **Важно:** внутренний служебный топик `__consumer_offsets` хранит бинарные метаданные протокола Kafka и смещения consumer group (`qa_worker`), поэтому в режиме `Fallback` в нём отображаются управляющие символы — это нормальное поведение Kafka, а не ошибка кодировки.

Для CLI:

```powershell
docker exec -it qa_kafka rpk topic list
docker exec -it qa_kafka rpk topic consume order_events -n 10
docker exec -it qa_kafka rpk topic consume ws_events -n 10
```

Чтобы проверить запись worker-а, запросите базу:

```powershell
docker compose exec postgres psql -U qa -d qa_kit -c "SELECT event_id, type, order_id, status, created_at FROM order_events ORDER BY id DESC LIMIT 10;"
```

## Что проверять

- появление события при создании/изменении заказа;
- поля и уникальный `event_id`;
- порядок и количество событий;
- сохранение событий из `order_events` worker-ом;
- отсутствие ожидания consumer для `ws_events` — он не входит в текущий Compose.
