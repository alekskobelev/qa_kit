# WebSocket

В QA Kit есть два независимых WebSocket endpoint с разными протоколами. Не отправляйте команды одного сервиса другому.

## 1. WebSocket сервиса заказов (порт 8000)

Endpoint: `ws://localhost:8000/ws/orders`. Он использует REST API и поддерживает команды `ping`, `create_order`, `change_status` и `get_order`. JSON-команда передаётся непосредственно в корне сообщения, поле `payload` не используется.

Проверка соединения:

```json
{"action": "ping"}
```

Ожидаемый ответ:

```json
{"type": "pong"}
```

Создать заказ:

```json
{"action": "create_order", "customer": "Alex"}
```

Успешный ответ содержит `type: "result"`, `action: "create_order"` и объект `order` с `id`, `customer`, `status`. Поле `customer` обязательно.

Изменить статус:

```json
{"action": "change_status", "order_id": 1, "status": "paid"}
```

Получить заказ:

```json
{"action": "get_order", "order_id": 1}
```

`change_status` и `get_order` требуют `order_id`; при успешной операции сервер отвечает сообщением `result`. Некорректная команда или недопустимый статус возвращает сообщение `error`. Разрешённые переходы: `created` → `paid`/`cancelled`; `paid` → `shipped`/`cancelled`; `shipped` → `delivered`.

Создание заказа и успешный переход статуса отправляют событие в `order_events`, а также рассылают его подключённым клиентам legacy WS.

## 2. Канальный WebSocket service (порт 8002)

- HTTP health: `http://localhost:8002/health`
- HTTP статистика соединений: `http://localhost:8002/stats`
- HTTP broadcast: `POST http://localhost:8002/broadcast?message=hello&channel=general`
- WebSocket: `ws://localhost:8002/ws?channel=general`

Если `channel` не задан, используется `general`. После подключения сервер отправляет `system` message. Каждую WS-команду отправляйте как JSON-объект:

```json
{
  "action": "echo",
  "payload": {"text": "hello"},
  "request_id": "echo-1"
}
```

При обработке команды сначала приходит `ack` с тем же `request_id`; затем — результат/событие. Если идентификатор не задан, сервер использует `no-id`.

### Поддерживаемые команды

`echo` возвращает `type: "echo"` и переданный `payload` в `data`, затем отправляет событие `ws.echo`.

```json
{"action": "echo", "payload": {"text": "hello"}, "request_id": "echo-1"}
```

`triplet_demo` после `ack` отправляет два сообщения `step` (с номерами 1 и 2), затем событие `ws.triplet_demo`.

```json
{"action": "triplet_demo", "payload": {}, "request_id": "triplet-1"}
```

`broadcast` рассылает всем подключённым клиентам канала сообщение типа `message`. Сообщение передавайте в `payload.message`.

```json
{"action": "broadcast", "payload": {"message": "hello all"}, "request_id": "broadcast-1"}
```

`get_order` читает заказ по `payload.id`; ответ имеет `type: "order"` и `data` с заказом либо `null`, после него отправляется событие `order.viewed`.

```json
{"action": "get_order", "payload": {"id": 1}, "request_id": "order-1"}
```

`list_orders` возвращает до пяти последних заказов по убыванию ID в `data`, затем отправляет событие `order.listed`.

```json
{"action": "list_orders", "payload": {}, "request_id": "orders-1"}
```

События отдельного WebSocket service публикуются в `ws_events`. Для этого топика в текущем Compose не запущен consumer.

## Ошибки и тестирование

- Невалидный JSON и JSON не-объект возвращают `type: "error"`.
- Неизвестная команда возвращает ошибку, содержащую неизвестный action.
- Проверьте два клиента в одном канале: broadcast должен быть виден обоим.
- Проверьте несколько каналов: broadcast должен оставаться в указанном канале.
- `GET /health` возвращает `status: "degraded"` и `database: "down"` при проблеме с БД; проверка не заменяет проверку успешной SQL-операции.
- Для просмотра событий используйте Kafka UI на http://localhost:8081 и топик, соответствующий сервису: `order_events` или `ws_events`.
- Логи контейнера: `docker compose logs -f websocket-service`.
