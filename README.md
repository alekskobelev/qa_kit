# QA Kit — локальная лаборатория для тестирования API

QA Kit — локальный Docker Compose стенд для практики тестирования API, очередей сообщений, кэширования, баз данных, нагрузки и наблюдаемости. Стек объединяет Python-микросервисы, PostgreSQL 18, Redpanda (Kafka), Redis 7, WireMock, Nginx API Gateway, ELK, Prometheus/Grafana, Jaeger, локальный Sentry, JMX-совместимый Load Runner, Bento-портал сервисов, интерактивный магазин-тренажёр с квестом «Дело №402» и API Playground.

Используйте стенд для учебных и локальных тестов. Он содержит демонстрационные учётные данные, по умолчанию привязывает порты к `127.0.0.1` и не предназначен для production-развёртывания.

<p align="center">
  <img src="promo.png" alt="QA Kit — главный экран портала сервисов" width="100%">
</p>

---

## Интерактивный тренажёр заказов («Дело №402»)

Отдельная страница [`http://localhost:8090/trainer.html`](http://localhost:8090/trainer.html) превращает стенд в интерактивный e-commerce полигон:

- витрина на 200 товаров из PostgreSQL 18 с категориями и корзиной;
- сюжетный квест **«Дело №402: Тайна идеального заказа»** из 5 глав (`+500 XP`);
- живая SVG-схема прохождения запроса и распределение статусов заказов;
- проверка кэша Redis (`X-Cache: HIT / MISS / BYPASS`), заглушек оплаты/доставки/фрода WireMock (`4242` / `0000`), событий Kafka и WebSocket;
- встроенный переключатель режима сбоев (Chaos) и быстрые переходы в Swagger, Redis UI, Kafka UI, Jaeger и Sentry.

<p align="center">
  <img src="trainer-preview.png" alt="QA Kit — интерактивный тренажёр заказов и квест Дело №402" width="100%">
</p>

---

## Быстрый старт

Клонируйте репозиторий и запустите стенд из его корня:

```powershell
git clone https://github.com/alekskobelev/qa_kit.git
cd qa_kit
docker compose up -d --build
docker compose ps
```

После запуска откройте:
- **Портал сервисов:** http://localhost:8090 (или через единый шлюз: http://localhost:8088)
- **Тренажёр заказов:** http://localhost:8090/trainer.html
- **API Playground:** http://localhost:8091

### Документация и руководства

- **HTML-версия в портале:** [Каталог инструкций](http://localhost:8090/docs/README.html)
- **Markdown-исходники (работают прямо на GitHub):** [docs/README.md](docs/README.md) · [Запуск](docs/guides/start.md) · [REST API](docs/guides/restapi.md) · [GraphQL](docs/guides/graphql.md) · [gRPC](docs/guides/grpc.md) · [SOAP](docs/guides/soap.md) · [WebSocket](docs/guides/websocket.md) · [Kafka](docs/guides/kafka.md) · [Gateway и Mock](docs/guides/gateway-mock.md) · [Load Runner (JMX)](docs/guides/jmeter.md) · [Playground](docs/guides/playground.md) · [Наблюдаемость](docs/guides/observability.md)

---

## Сервисы и локальные адреса

Все опубликованные порты по умолчанию привязаны к `BIND_HOST=127.0.0.1` (можно переопределить в `.env`).

| Компонент | Адрес |
|---|---|
| API Gateway (Nginx) | http://localhost:8088 (`/`, `/trainer.html`, `/api`, `/graphql`, `/ws`, `/ws-api`, `/soap`, `/mock`, `/jmeter`, `/grpcui`, `/playground`) |
| Портал и тренажёр заказов | http://localhost:8090 · http://localhost:8090/trainer.html |
| API Playground | http://localhost:8091 |
| REST API / Swagger / OpenAPI | http://localhost:8000 / http://localhost:8000/docs / http://localhost:8000/openapi.json |
| GraphQL / GraphiQL | http://localhost:8001/graphql |
| WebSocket Service | http://localhost:8002/docs · `ws://localhost:8002/ws?channel=general` |
| gRPC / gRPC UI | `localhost:50051` · http://localhost:8084 |
| SOAP WSDL | http://localhost:8082/?wsdl |
| Mock Service (WireMock) | http://localhost:8085 · Admin: http://localhost:8085/__admin/mappings |
| Python Load Runner (JMX-совместимый) | http://localhost:8086 · Отчёт: http://localhost:8086/report/ |
| Kafka UI / Redpanda API | http://localhost:8081 · `localhost:9092` |
| Redis / Redis Commander UI | `127.0.0.1:6379` · http://localhost:8089 |
| PostgreSQL 18 | `127.0.0.1:15432` |
| Metabase (профиль `analytics`) | http://localhost:3001 |
| Jaeger (Tracing UI) | http://localhost:16686 |
| Elasticsearch / Kibana | http://localhost:9200 · http://localhost:5601 |
| Prometheus / Grafana | http://localhost:9090 · http://localhost:3000 |
| Node Exporter / cAdvisor | http://localhost:9101/metrics · http://localhost:8083 |
| Sentry Local Tracker | http://localhost:9999 (`DSN: http://qa@sentry:9999/1`) |

### Демо-доступы (учебный стенд)

| Сервис | Логин / Пользователь | Пароль | Примечание |
|---|---|---|---|
| **Metabase UI** (`http://localhost:3001`) | `qa-admin@qa-kit.local` | `QaKitAdmin2026!` | Автонастройка `metabase-init` (`METABASE_ADMIN_EMAIL`, `METABASE_ADMIN_PASSWORD`) |
| **Metabase → PostgreSQL** | `metabase_reader` | `metabase_readonly` | Read-only роль; внутри сети Docker: `postgres:5432/qa_kit` (`METABASE_DB_PASSWORD`) |
| **PostgreSQL 18** (`127.0.0.1:15432`) | `qa` | `qa` | БД `qa_kit` (`POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`) |
| **Grafana** (`http://localhost:3000`) | `admin` | `admin` | `GRAFANA_ADMIN_USER`, `GRAFANA_ADMIN_PASSWORD` |

Metabase вынесен в Compose-профиль `analytics` и запускается командой `docker compose --profile analytics up -d metabase-init`. Все демо-пароли переопределяются в `.env` (см. [.env.example](.env.example)), а подробности по подключению — в [руководстве по запуску](docs/guides/start.md) и [README фронтенда](frontends/README.md). Фоновые `worker-kafka` и `filebeat` не имеют веб-интерфейса; их логи доступны в Kibana или через `docker compose logs -f <service>`.

---

## 🧩 Структура проекта

```text
qa_kit/
├── .github/workflows/ci.yml # Автоматические проверки (CI)
├── services/
│   ├── common/              # Общие модули БД, Kafka, моделей, lifecycle и трассировки
│   ├── gateway/             # Nginx reverse proxy / API Gateway (:8088)
│   ├── api-rest/            # FastAPI: REST, Redis cache (X-Cache), Chaos и legacy WS /ws/orders
│   ├── graphql-api/         # Strawberry GraphQL
│   ├── grpc-service/        # gRPC + Server Reflection
│   ├── soap-service/        # SOAP (Spyne)
│   ├── mock-service/        # WireMock заглушки оплаты, доставки и фрод-чека (:8085)
│   ├── jmeter/              # Python Load Runner (JMX-совместимый) и .jmx-планы (:8086)
│   ├── websocket-service/   # Каналы, broadcast и WS JSON-протокол
│   ├── worker-kafka/        # Kafka consumer, журнал order_events и DLQ
│   └── sentry-mock/         # Локальный Sentry-совместимый приёмник ошибок (:9999)
├── frontends/
│   ├── README.md            # Описание и правила пересборки интерфейсов
│   ├── portal/              # Bento-портал (index.html), тренажёр (trainer.html), assets/
│   └── playground/          # REST, GraphQL, WebSocket и встроенный gRPC UI
├── infra/
│   ├── postgres/migrations/ # Схема и демо-данные (200 товаров, заказы)
│   ├── redis/               # Конфигурация Redis
│   ├── kafka/               # Инициализация топиков (order_events, ws_events, order_events_dlq)
│   ├── jaeger/              # Sampling-конфиг Jaeger
│   ├── elasticsearch/       # Конфигурация Elasticsearch
│   ├── kibana/              # Конфигурация и автонастройка Kibana
│   ├── prometheus/          # Сбор метрик и правила алертов (alert_rules.yml)
│   ├── grafana/             # Провижининг и дашборды
│   └── filebeat/            # Сбор Docker-логов и шаблон ilm-policy.json
├── docs/guides/             # 11 практических руководств (Markdown + HTML)
├── tests/                   # Offline unit- и live smoke-тесты
├── promo.png                # Скриншот главного экрана портала для README
├── trainer-preview.png      # Скриншот тренажёра заказов для README
└── docker-compose.yml
```

---

## 🛠 Используемые технологии

| Категория | Технологии |
|---|---|
| Backend | Python 3.12, FastAPI, SQLAlchemy, Spyne 2.14.0 (SOAP) |
| Messaging & Cache | Redpanda `v24.1.9` (Kafka API), Kafka UI `v0.7.2`, Redis 7 (`redis:7-alpine`), Redis Commander |
| Database & BI | PostgreSQL 18, Metabase `v0.65.7` (профиль `analytics`) |
| API & Gateway | REST, GraphQL (Strawberry), gRPC (reflection + `grpcui v1.5.2`), SOAP, WebSocket, Nginx 1.29 Gateway, WireMock 3.13 |
| Load & Errors | Python Load Runner (JMX-совместимый), `sentry-mock` |
| Observability | Elasticsearch/Kibana/Filebeat `7.17.22`, Prometheus `v3.16.0`, Grafana `13.3.2`, Jaeger `1.62.0` (OTLP), cAdvisor `v0.61.1`, Node Exporter `v1.13.1` |
| Frontend | Статические HTML/CSS/JavaScript (без сборщика), Nginx `1.29-alpine` |

Kibana запускается в основном стеке и автоматически получает индекс-паттерн `filebeat-*` через `kibana-init`. По умолчанию Python-сервисы отправляют ошибки в локальный `sentry-mock` (`http://qa@sentry:9999/1`), при необходимости DSN переопределяется через `SENTRY_DSN` в `.env` (пустое значение `SENTRY_DSN=` отключает отправку). Python 3.12 работает внутри контейнеров — ставить его на хост для запуска стенда не нужно. Elasticsearch/Kibana/Filebeat закреплены на ветке `7.17.22` (переход на major-версию выше требует отдельной миграции данных).

---

## 📦 Возможности API и стенда

- **Заказы:** `POST /orders`, `GET /orders`, `GET /orders/{order_id}`, `GET /orders/{order_id}/events`
- **Жизненный цикл:** `POST /orders/{order_id}/pay|ship|deliver|cancel` (поддержка `Idempotency-Key` и расчёт/отказы через WireMock)
- **Каталог:** `GET /customers`, `GET /products` с пагинацией (`page`, `per_page` до `500`) и заголовками `X-Total-Count`, `X-Page`, `X-Per-Page`, `X-Total-Pages`
- **Кэш Redis:** заголовки `X-Cache` (`HIT` / `MISS` / `BYPASS`) на кэшируемых `GET`-маршрутах
- **Chaos-режим:** `GET /chaos`, `POST /chaos`, `POST /chaos/reset` (через Gateway: `/api/chaos`)
- **Трассировка и проверка здоровья:** `X-Request-ID`, W3C `traceparent` → Jaeger, `GET /health`
- **Событийная шина Kafka:** топики `order_events`, `ws_events` и `order_events_dlq`; `worker-kafka` сохраняет события заказов в PostgreSQL 18

---

## 🧪 Тесты

```powershell
# Офлайн unit-тесты (без запущенного Docker-стека)
python -m unittest tests/test_unit_offline.py -v

# Интеграционные smoke-тесты (требуют запущенного docker compose)
python -m unittest tests/test_project_smoke.py -v
```

---

## 🎓 Для кого этот проект

- Тестировщики уровня Junior+ / Middle
- QA Automation инженеры, расширяющие стек протоколов и инфраструктуры
- Руководители QA команд (для внутренних воркшопов и онбординга)
- Специалисты, изучающие API, брокеры сообщений, кэширование, трассировку и наблюдаемость
- Разработчики, прокачивающие QA-культуру

---

## Авторство и поддержка

**Автор и сопровождающий текущей редакции:** [alekskobelev](https://github.com/alekskobelev).

**Исходная версия проекта и учебные материалы:** [Юлия Горшкова / yugoru](https://github.com/yugoru/qa_kit). Исходная атрибуция сохранена; этот репозиторий содержит последующие изменения и документацию текущей редакции.

---

## ⭐ Поддержка

Если проект оказался вам полезен — поставьте ⭐ на [GitHub](https://github.com/alekskobelev/qa_kit). Это помогает другим находить проект и развивать его дальше.
