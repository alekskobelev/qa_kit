# REST API

REST API — сервис FastAPI, доступный по адресу `http://localhost:8000`.

- Swagger UI: http://localhost:8000/docs
- OpenAPI JSON сервера: http://localhost:8000/openapi.json
- Статус API и соединения с PostgreSQL: http://localhost:8000/health

`services/api-rest/openapi.json` — сохранённый OpenAPI-файл для работы офлайн. Runtime-схема по `/openapi.json` является актуальным контрактом сервера.

## Заказы

### Создать заказ

`POST /orders`

```json
{
  "customer": "Иван Иванов",
  "customer_id": 1,
  "city": "Москва",
  "comment": "Тестовый заказ",
  "items": [
    {"product_id": 1, "quantity": 2}
  ]
}
```

`customer` обязателен; `customer_id`, `city`, `comment` и `items` необязательны. Если передан `items`, сумма `total_amount` рассчитывается по ценам каталога `products` (при указании `city` дополнительно запрашивается стоимость доставки у `mock-service`; явно переданное `city: ""` отключает доставку). Минимальный запрос:

```json
{"customer": "Иван Иванов"}
```

Успешный ответ (HTTP 200) содержит `id`, `customer`, `status`, `customer_id`, `total_amount`, `currency`, `comment`, `items` и `payments`. Новый заказ получает статус `created`; сумма по умолчанию `0`, валюта `RUB`.

### Получить заказ

`GET /orders/{order_id}`

```http
GET http://localhost:8000/orders/1
```

Несуществующий заказ возвращает HTTP 404 с `{"detail":"Order not found"}`.

При настроенном Redis результат кэшируется на 30 секунд (заголовок ответа `X-Cache: HIT`, `MISS` или `BYPASS`). Смена статуса заказа сбрасывает кэш.

### Доступ через API Gateway

Тот же REST API доступен через [API Gateway](http://localhost:8087) с префиксом `/api`: например, `http://localhost:8087/api/orders`.

### Список заказов

`GET /orders?page=1&per_page=100&status=created`

Все параметры необязательны:

- `page` — начиная с 1, по умолчанию `1`.
- `per_page` — по умолчанию `100`, максимум `500`.
- `status` — точный фильтр по статусу.

Ответ — массив заказов. Информация о пагинации возвращается в заголовках `X-Total-Count`, `X-Page`, `X-Per-Page`, `X-Total-Pages`. Для пустого набора `X-Total-Pages` равен `1`; запрошенная страница выше последней нормализуется к последней странице.

### Переходы статуса и оплата

Для `ship`, `deliver` и `cancel` тело запроса не требуется (`POST /orders/{order_id}/{action}`). Для `pay` можно передать необязательное тело с данными карты (проверяется через `mock-service` / WireMock):

```json
{"method": "card", "card_last4": "4242"}
```

- Карта `"4242"` (или пустое тело): успешный платёж `succeeded`, заказ переходит в `paid`.
- Карта `"0000"`: WireMock отклоняет оплату — возвращается **HTTP 402**, в таблицу `payments` пишется запись `declined`, а статус заказа остаётся `created`.
- Риск-скоринг / антифрод-правило WireMock: возвращает **HTTP 403**, платёж отклоняется, статус заказа не меняется.
- Chaos-режим (`force_payment_503: true` в `POST /chaos`): оплата завершается с **HTTP 503** (симуляция недоступности шлюза); параметр `slow_payment_ms` добавляет искусственную задержку ответа на `POST /orders/{id}/pay`.

| Действие | Переход |
|---|---|
| `pay` | `created` → `paid` |
| `ship` | `paid` → `shipped` |
| `deliver` | `shipped` → `delivered` |
| `cancel` | `created` или `paid` → `cancelled` |

Например: `POST http://localhost:8000/orders/1/pay`.

Недопустимый переход возвращает HTTP 400 (если не включён соответствующий флаг в `/chaos`), а неизвестный заказ — HTTP 404. Статусы конечные: из `delivered` и `cancelled` переходов нет.

### События заказа и режим сбоев (`/chaos`)

- `GET /orders/{order_id}/events` возвращает сохранённые события заказа из таблицы `order_events`.
- `GET /chaos`, `POST /chaos`, `POST /chaos/reset` управляют учебными флагами сбоев (`slow_payment_ms`, `force_payment_503`, `allow_invalid_transition`, `skip_cache_invalidation`).

## Каталог

`GET /customers?page=1&per_page=100` возвращает страницу клиентов с полями `id`, `name`, `email`, `city`, `segment`, `created_at`.

`GET /products?page=1&per_page=100` возвращает страницу товаров с полями `id`, `sku`, `title`, `category`, `price`, `created_at` (кэшируется в Redis с заголовком `X-Cache`).

Если в `POST /orders` передан несуществующий `customer_id`, сервер возвращает HTTP 404 (`Customer <id> not found`).

Оба списка используют те же ограничения пагинации и заголовки, что и `/orders`.

## Health и метрики

- `GET /health` выполняет запрос к PostgreSQL и проверяет Redis: `{"status":"ok","postgres":"ok","redis":"ok|disabled|unavailable"}` при доступности базы; HTTP 503 при её недоступности.
- `GET /metrics` отдаёт метрики Prometheus.

## События

При создании заказа и успешном изменении его статуса REST API публикует событие в Kafka-совместимый топик `order_events` и отправляет его подключённым клиентам legacy WebSocket `ws://localhost:8000/ws/orders`. Событие включает `event_id`, `type`, `order_id`, `customer` и `status`. Worker записывает события в таблицу `order_events`; детали формата приведены в [руководстве Kafka](kafka.html).

## Что проверять

- позитивные и негативные сценарии CRUD и каталога;
- границы и заголовки пагинации;
- корректные и запрещённые переходы статусов;
- коды 400, 402, 404, 422 и 503;
- заголовки `X-Cache` при повторном чтении заказа/каталога и сброс кэша после изменения статуса;
- согласованность состояния заказа в REST, GraphQL, SOAP и gRPC;
- публикацию `order_events` и сохранение событий worker-ом.
