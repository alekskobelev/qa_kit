# GraphQL API

Сервис построен на FastAPI и Strawberry и читает/изменяет заказы в общей базе PostgreSQL.

- GraphQL endpoint и GraphiQL: http://localhost:8001/graphql
- Health: http://localhost:8001/health

Стандартные GraphQL имена полей — camelCase. Strawberry автоматически преобразует имена Python `orders_count`, `create_order` и `change_status` в `ordersCount`, `createOrder` и `changeStatus`.

## Схема

`Order` содержит поля `id`, `customer` и `status`.

Query:

- `orders(page: Int = 1, perPage: Int = 100): [Order!]!` — отсортированный по ID список. `page` ограничивается снизу значением 1; `perPage` — диапазоном 1–500.
- `ordersCount: Int!` — общее число заказов.
- `order(id: Int!): Order` — заказ по ID или `null`, если он не найден.

Mutation:

- `createOrder(customer: String!): Order!` — создать заказ со статусом `created`.
- `changeStatus(id: Int!, status: String!): Order!` — выполнить разрешённый переход. Неизвестный заказ и недопустимый статус возвращаются как GraphQL errors.

Разрешённые переходы: `created` → `paid` или `cancelled`; `paid` → `shipped` или `cancelled`; `shipped` → `delivered`.

## Примеры

Список и общее количество:

```graphql
query {
  orders(page: 1, perPage: 20) {
    id
    customer
    status
  }
  ordersCount
}
```

Чтение одного заказа:

```graphql
query {
  order(id: 1) {
    id
    customer
    status
  }
}
```

Создание:

```graphql
mutation {
  createOrder(customer: "Alex") {
    id
    customer
    status
  }
}
```

Изменение статуса:

```graphql
mutation {
  changeStatus(id: 1, status: "paid") {
    id
    customer
    status
  }
}
```

Для HTTP-клиента отправьте POST на `http://localhost:8001/graphql`, задайте `Content-Type: application/json` и передайте query в JSON-поле `query`:

```json
{
  "query": "query { orders(page: 1, perPage: 20) { id customer status } ordersCount }"
}
```

## Особенности и проверки

Мутации `createOrder` и `changeStatus` публикуют события `order_created` и `order_status_changed` в Kafka-топик `order_events` (с передачей `traceparent` в Jaeger) — при недоступности брокера запись в PostgreSQL сохраняется (fail-open).

Проверьте пагинацию, отсутствующий ID (`order` возвращает `null`), неверный статус, запрещённый переход и изменение несуществующего заказа. GraphQL-ошибки передаются в стандартном поле `errors` ответа GraphQL при HTTP-статусе `200 OK`.
