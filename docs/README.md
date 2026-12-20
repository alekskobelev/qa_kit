# Документация QA Kit

Этот файл — единый каталог документации проекта. Для чтения открывайте HTML-страницы из портала; Markdown-файлы остаются исходниками, которые удобно редактировать в репозитории. Каталог портала: `/docs/README.html`. Краткое описание и быстрый старт находятся в корневом `README.md`, сведения об интерфейсах — в [README фронтендов](../frontends/README.md).

## Руководства

| Тема | HTML-инструкция | Исходник Markdown |
|---|---|---|
| Запуск стенда и подключение к PostgreSQL 18 | [Открыть HTML](guides/start.html) | `start.md` |
| REST API | [Открыть HTML](guides/restapi.html) | `restapi.md` |
| GraphQL API | [Открыть HTML](guides/graphql.html) | `graphql.md` |
| gRPC API | [Открыть HTML](guides/grpc.html) | `grpc.md` |
| SOAP API | [Открыть HTML](guides/soap.html) | `soap.md` |
| WebSocket | [Открыть HTML](guides/websocket.html) | `websocket.md` |
| API Playground | [Открыть HTML](guides/playground.html) | `playground.md` |
| Kafka и обработка событий | [Открыть HTML](guides/kafka.html) | `kafka.md` |
| Логи и метрики | [Открыть HTML](guides/observability.html) | `observability.md` |
| Python Load Runner (JMX-совместимый) | [Открыть HTML](guides/jmeter.html) | `jmeter.md` |
| API Gateway, WireMock и Redis | [Открыть HTML](guides/gateway-mock.html) | `gateway-mock.md` |

## Как устроены страницы портала

В `guides` пользователям предназначены HTML-страницы. Они подключают общий `guide.js` и показывают отформатированные инструкции; Markdown (`*.md`) используется как источник текста. Поэтому для чтения открывайте HTML, а при редактировании меняйте соответствующий `.md`, не создавая вторую копию содержимого в `.html`.

Стабильные адреса страниц портала имеют вид `/docs/guides/<имя>.html`. Не перемещайте и не переименовывайте HTML-оболочки без обновления ссылок в портале и Playground. Стили и загрузчик общие для всех руководств: `guides/guide.css` и `guides/guide.js`.

## Другие технические материалы

- [OpenAPI-спецификация REST API](http://localhost:8000/openapi.json).
- [Protobuf-схема OrderService](http://localhost:8090/proto/grpc/order.proto).
- Настройка и устройство веб-интерфейсов описаны в [README фронтендов](../frontends/README.md).

После изменения Markdown пересоберите портал из корня репозитория:

```powershell
docker compose up -d --build portal
```

## Рекомендуемый маршрут обучения

| Этап | Время | Раздел | Что освоите |
|---|---|---|---|
| 1 | ~15 мин | [Быстрый старт](guides/start.html) и [Тренажёр заказов](/trainer.html) | Запуск стенда, цикл заказа `created -> paid -> shipped -> delivered`, квест «Дело №402» |
| 2 | ~25 мин | [REST API](guides/restapi.html) и [API Playground](guides/playground.html) | CRUD заказов, ошибки оплаты (`402`, `403`, `503`), идемпотентность и Chaos-режим |
| 3 | ~20 мин | [API Gateway, WireMock и Redis](guides/gateway-mock.html) | Единая точка входа `:8088`, кэш Redis (`HIT`/`MISS`/`BYPASS`) и заглушки оплаты |
| 4 | ~25 мин | [Kafka и события](guides/kafka.html), [WebSocket](guides/websocket.html) | Доставка событий в `order_events`, DLQ `order_events_dlq` и live-подписка |
| 5 | ~20 мин | [GraphQL](guides/graphql.html), [gRPC](guides/grpc.html), [SOAP](guides/soap.html) | Альтернативные контракты и проверка одного заказа через разные протоколы |
| 6 | ~20 мин | [Наблюдаемость](guides/observability.html) и [Load Runner](guides/jmeter.html) | Метрики Prometheus, алерты, Jaeger-трассировки, Grafana и нагрузочные JMX-прогоны |

## Проверь себя

1. **Почему заказ после карты `0000` остаётся в статусе `created`, хотя в `payments` появилась запись?**
   <details><summary>Ответ</summary>Mock-шлюз возвращает <code>HTTP 402</code>, запись в <code>payments</code> фиксируется со статусом <code>declined</code>, а FSM заказа переводит заказ в <code>paid</code> только при успешной оплате.</details>

2. **В каком случае `GET /orders/{id}` покажет `X-Cache: BYPASS` вместо `HIT`/`MISS`?**
   <details><summary>Ответ</summary>При активном флаге <code>skip_cache_invalidation: true</code> в <code>/chaos</code> или при обходе кэша; после сброса Chaos и повторного чтения без изменений ответ снова кэшируется (<code>MISS</code> -> <code>HIT</code>).</details>

3. **Что происходит с невалидным сообщением в Kafka после 3 попыток обработки `worker-kafka`?**
   <details><summary>Ответ</summary>После исчерпания <code>WORKER_MAX_RETRIES=3</code> сообщение отправляется в dead-letter топик <code>order_events_dlq</code>, чтобы не блокировать консьюмер.</details>

4. **Как проверить наличие бинарного `jmeter` CLI и где хранятся отчёты нагрузочных тестов?**
   <details><summary>Ответ</summary>В контейнере запущен <code>Python Load Runner (JMX-совместимый)</code> (<code>services/jmeter/app/server.py</code>) без JVM; отчёты пишутся в <code>/data</code> с fallback в <code>/tmp/jmeter-data</code>.</details>
