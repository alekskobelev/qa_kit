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
  "customer": "Alex",
  "customer_id": 1,
  "comment": "Тестовый заказ"
}
```

`customer` обязателен; `customer_id` и `comment` необязательны. Минимальный запрос:

```json
{"customer": "Alex"}
```

Успешный ответ (HTTP 200) содержит `id`, `customer`, `status`, `customer_id`, `total_amount`, `currency` и `comment`. Новый заказ получает статус `created`; сумма по умолчанию `0`, валюта `RUB`.

### Получить заказ

`GET /orders/{order_id}`

```http
GET http://localhost:8000/orders/1
```

Несуществующий заказ возвращает HTTP 404 с `{"detail":"Order not found"}`.

### Список заказов

`GET /orders?page=1&per_page=100&status=created`

Все параметры необязательны:

- `page` — начиная с 1, по умолчанию `1`.
- `per_page` — по умолчанию `100`, максимум `500`.
- `status` — точный фильтр по статусу.

Ответ — массив заказов. Информация о пагинации возвращается в заголовках `X-Total-Count`, `X-Page`, `X-Per-Page`, `X-Total-Pages`. Для пустого набора `X-Total-Pages` равен `1`; запрошенная страница выше последней нормализуется к последней странице.

### Переходы статуса

Все действия — `POST /orders/{order_id}/{action}` без тела запроса:

| Действие | Переход |
|---|---|
| `pay` | `created` → `paid` |
| `ship` | `paid` → `shipped` |
| `deliver` | `shipped` → `delivered` |
| `cancel` | `created` или `paid` → `cancelled` |

Например: `POST http://localhost:8000/orders/1/pay`.

Недопустимый переход возвращает HTTP 400, а неизвестный заказ — HTTP 404. Статусы конечные: из `delivered` и `cancelled` переходов нет.

## Каталог

`GET /customers?page=1&per_page=100` возвращает страницу клиентов с полями `id`, `name`, `email`, `city`, `segment`, `created_at`.

`GET /products?page=1&per_page=100` возвращает страницу товаров с полями `id`, `sku`, `title`, `category`, `price`, `created_at`.

Оба списка используют те же ограничения пагинации и заголовки, что и `/orders`.

## Health и метрики

- `GET /health` выполняет запрос к PostgreSQL: `{"status":"ok"}` при доступности базы; HTTP 503 при её недоступности.
- `GET /metrics` отдаёт метрики Prometheus.

## События

При создании заказа и успешном изменении его статуса REST API публикует событие в Kafka-совместимый топик `order_events` и отправляет его подключённым клиентам legacy WebSocket `ws://localhost:8000/ws/orders`. Событие включает `event_id`, `type`, `order_id`, `customer` и `status`. Worker записывает события в таблицу `order_events`; детали формата приведены в [руководстве Kafka](kafka.html).

## Что проверять

- позитивные и негативные сценарии CRUD и каталога;
- границы и заголовки пагинации;
- корректные и запрещённые переходы статусов;
- коды 400, 404, 422 и 503;
- согласованность состояния заказа в REST, GraphQL, SOAP и gRPC;
- публикацию `order_events` и сохранение событий worker-ом.
