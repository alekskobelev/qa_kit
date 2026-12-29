# API Gateway, WireMock и Redis

В QA Kit включены единая точка входа (API Gateway), сервис заглушек внешних API (WireMock) и кэширование в Redis.

## API Gateway (`http://localhost:8087`)

Nginx Reverse Proxy объединяет сервисы под одним адресом и добавляет заголовки `X-Gateway: qa-kit-gateway` и `X-Request-ID`:

| Префикс | Назначение |
|---|---|
| `/api/*` | REST API (`api-rest:8000`) |
| `/api/ws/orders` | Legacy WebSocket заказов (`api-rest:8000/ws/orders`) |
| `/graphql` | GraphQL API (`graphql-api:8000/graphql`) |
| `/graphql-health` | Проверка готовности GraphQL API (`graphql-api:8000/health`) |
| `/ws` и `/ws-api/*` | WebSocket Service (`websocket-service:8002`) |
| `/soap` | SOAP Service (`soap-service:8080`) |
| `/mock/*` | Mock Service WireMock (`mock-service:8080`); `/mock/__admin` через шлюз закрыт (`403`) |
| `/jmeter/*` | JMeter Web UI (`jmeter:8086`) |
| `/grpcui/*` | gRPC UI (`grpcui:8080`) |
| `/playground/*` | API Playground |
| `/` | Портал сервисов |
| `/health` | Проверка самого Gateway |

## Mock Service / WireMock (`http://localhost:8085`)

Заглушки лежат в `services/mock-service/mappings/` и монтируются в контейнер без пересборки:

| Метод и путь | Поведение |
|---|---|
| `POST /payments/authorize` | Возвращает `200 authorized` с `transaction_id`; если `"card_last4": "0000"` — возвращает `402 declined` |
| `GET /shipping/quote?city=Москва` | Расчёт доставки (шаблон ответа по query-параметру `city`) |
| `POST /risk/check` | Проверка фрод-риска (`200 approved: true`; при `amount >= 500000` возвращает `approved: false`, что приводит к отказу `402` при оплате) |
| `GET /slow` | Искусственная задержка `2500 ms` для тестирования таймаутов |
| `GET /unstable` | Возвращает `503 Service Unavailable` с заголовком `Retry-After: 5` |

Административное API WireMock: `http://localhost:8085/__admin/mappings` и `http://localhost:8085/__admin/health`.

## Redis (`127.0.0.1:6379`, UI: `http://localhost:8089`)

Redis настроен с конфигурацией `infra/redis/redis.conf` и используется в REST API для кэширования `GET /orders/{order_id}` (TTL 30 сек) и `GET /products` (TTL 60 сек), а также хранения флагов `/chaos` (`qa_kit:chaos`) и ключей идемпотентности оплаты (`Idempotency-Key`). Статус кэша возвращается в HTTP-заголовке `X-Cache` (`HIT`, `MISS` или `BYPASS`), а смена статуса заказа автоматически сбрасывает кэш (если не включён баг-флаг `skip_cache_invalidation`). Для просмотра и редактирования ключей в браузере используйте **Redis Commander**: `http://localhost:8089/`.
