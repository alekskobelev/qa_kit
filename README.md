# QA Kit — локальная лаборатория для тестирования API

QA Kit — локальный Docker Compose стенд для практики тестирования API, очередей сообщений, баз данных и наблюдаемости. Стек включает Python-сервисы, PostgreSQL 18, Redpanda и два статических веб-интерфейса.

Используйте стенд для учебных и локальных тестов. Он содержит демонстрационные учётные данные и не предназначен для production-развёртывания.

<p align="center">
  <img src="promo.png" alt="QA Kit Promo" style="width:100%; max-width:980px; border-radius:12px;">
</p>
---

# Быстрый старт

[HTML-каталог инструкций](http://localhost:8090/docs/README.html) · [Запуск стенда](http://localhost:8090/docs/guides/start.html) · [REST](http://localhost:8090/docs/guides/restapi.html) · [GraphQL](http://localhost:8090/docs/guides/graphql.html) · [Kafka](http://localhost:8090/docs/guides/kafka.html) · [WebSocket](http://localhost:8090/docs/guides/websocket.html) · [Markdown-исходники](docs/README.md)

Клонируйте репозиторий и запустите стенд из его корня:

```powershell
git clone https://github.com/alekskobelev/qa_kit.git
cd qa_kit
docker compose up -d --build
docker compose ps
```

## Сервисы и локальные адреса

| Компонент | Адрес |
|---|---|
| API Gateway (Nginx) | http://localhost:8088 (`/`, `/trainer.html`, `/api`, `/graphql`, `/ws`, `/ws-api`, `/soap`, `/mock`, `/jmeter`, `/grpcui`, `/playground`) |
| Портал и тренажёр заказов | http://localhost:8090 · http://localhost:8090/trainer.html |
| Playground | http://localhost:8091 |
| REST API / Swagger | http://localhost:8000 / http://localhost:8000/docs |
| GraphQL / GraphiQL | http://localhost:8001/graphql |
| WebSocket service | http://localhost:8002/docs · `ws://localhost:8002/ws?channel=general` |
| gRPC | `localhost:50051` · UI: http://localhost:8084 |
| SOAP WSDL | http://localhost:8082/?wsdl |
| Mock Service (WireMock) | http://localhost:8085 · Admin: http://localhost:8085/__admin/mappings |
| Python Load Runner (JMX-совместимый) | http://localhost:8086 · Отчёт: http://localhost:8086/report/ |
| Kafka UI (Redpanda) | http://localhost:8081 |
| Kafka API (Redpanda) | `localhost:9092` |
| Redis | `127.0.0.1:6379` · UI (Redis Commander): http://localhost:8089 |
| Jaeger (Tracing UI) | http://localhost:16686 |
| Elasticsearch API | http://localhost:9200 |
| Kibana | http://localhost:5601 |
| Prometheus | http://localhost:9090 |
| Grafana | http://localhost:3000 |
| Node Exporter | http://localhost:9101/metrics |
| cAdvisor | http://localhost:8083 |
| PostgreSQL 18 | `127.0.0.1:15432` |
| Metabase (профиль `analytics`) | http://localhost:3001 |
| Sentry Local Tracker | http://localhost:9999 (`DSN: http://qa@sentry:9999/1`) |

Подробные параметры подключения к PostgreSQL приведены в [руководстве по запуску](docs/guides/start.md).
Metabase — дополнительный сервис Compose-профиля `analytics`, он запускается отдельно и подключается к PostgreSQL через read-only роль; инструкции по первичной настройке — в [README фронтенда](frontends/README.md). Фоновые Worker Kafka и Filebeat не имеют веб-интерфейса; их логи доступны в Kibana или через `docker compose logs -f <service>`. Полный каталог сервисов и порядок работы — в [README фронтенда](frontends/README.md).

# 🧩 Структура проекта

```
qa_kit/
├── services/
│   ├── gateway/             # Nginx reverse proxy / API Gateway (:8088)
│   ├── api-rest/            # FastAPI: REST, Redis cache (X-Cache) и legacy WS /ws/orders
│   ├── graphql-api/         # Strawberry GraphQL
│   ├── grpc-service/        # gRPC + Server Reflection
│   ├── soap-service/        # SOAP
│   ├── mock-service/        # WireMock заглушки внешних сервисов (:8085)
│   ├── jmeter/              # Python Load Runner (JMX-совместимый) и .jmx-планы (:8086)
│   ├── websocket-service/   # Каналы, broadcast и WS JSON-протокол
│   └── worker-kafka/        # Kafka consumer и журнал order_events
├── frontends/
│   ├── README.md            # Как устроены и обновляются интерфейсы
│   ├── portal/              # Каталог сервисов (index.html) и тренажёр заказов (trainer.html)
│   └── playground/          # REST, GraphQL и отдельный WebSocket UI
├── infra/
│   ├── postgres/migrations/ # Инициализация схемы и demo-данных
│   ├── redis/               # Конфигурация Redis (кэш API)
│   ├── kafka/               # Инициализация топиков Redpanda
│   ├── jaeger/              # Sampling-конфиг Jaeger
│   ├── elasticsearch/       # Конфигурация Elasticsearch
│   ├── kibana/              # Конфигурация Kibana
│   ├── prometheus/
│   ├── grafana/
│   └── filebeat/
├── docs/guides/             # Руководства по API и запуску
├── tests/                   # Smoke- и unit-тесты
└── docker-compose.yml
```

---

# 🛠 Используемые технологии

| Категория | Технологии |
|---|---|
| Backend | Python 3.12, FastAPI, SQLAlchemy |
| Messaging & Cache | Redpanda 24.1.9 (Kafka API), Kafka UI 0.7.2, Redis 7 |
| Database | PostgreSQL 18, Metabase 0.65.7 |
| API & Gateway | REST, GraphQL, gRPC, SOAP, WebSocket, Nginx Gateway, WireMock 3.13 |
| Observability | Elasticsearch/Kibana/Filebeat 7.17.22, Prometheus 3.16.0, Grafana 13.3.2, Jaeger 1.62 (OTLP), cAdvisor 0.61.1, node-exporter 1.13.1, Sentry SDK 3.0.2 + `sentry-mock` |
| Frontend | Статические HTML/CSS/JavaScript, Nginx 1.29 |

Kibana уже входит в Compose и доступна на http://localhost:5601 (индекс `filebeat-*` создаётся автоматически через `kibana-init`), Jaeger UI — на http://localhost:16686, локальный Sentry-совместимый трекер ошибок — на http://localhost:9999 (`http://qa@sentry:9999/1`, можно заменить через `SENTRY_DSN` в `.env`). Настройка описана в [README фронтенда](frontends/README.md). Python 3.12 — версия runtime для контейнеров Python-сервисов; устанавливать Python на хосте для обычного запуска не нужно. SOAP-сервис реализован на Spyne 2.14.0 (детали совместимости — в [SOAP-руководстве](docs/guides/soap.md)). gRPC UI доступен локально на http://localhost:8084 и получает схему через server reflection. Elasticsearch/Kibana/Filebeat пока остаются на 7.17.22: переход на новую major-версию требует отдельного сохранения и миграции данных Elasticsearch.

---

# 📦 Возможности API (на текущий момент)

* Создание заказа (`POST /orders`)
* Заказы: `POST/GET /orders`, `GET /orders/{order_id}`
* Переходы: `POST /orders/{order_id}/pay|ship|deliver|cancel`
* Каталог: `GET /customers`, `GET /products`
* Пагинация: `page`, `per_page` (до 500), pagination response headers
* REST-события заказов публикуются в `order_events`; worker записывает их в таблицу `order_events`

---

# 🎓 Для кого этот проект

* Тестировщики уровня Middle
* QA Automation инженеры, расширяющие кругозор
* Руководители QA команд
* Люди, изучающие API, брокеры сообщений, тестирование интеграций
* Разработчики, которые хотят прокачать QA-культуру

---

# Авторство и поддержка

**Автор и сопровождающий текущей редакции:** [alekskobelev](https://github.com/alekskobelev).

**Исходная версия проекта и учебные материалы:** [Юлия Горшкова / yugoru](https://github.com/yugoru/qa_kit). Исходная атрибуция сохранена; этот репозиторий содержит последующие изменения и документацию текущей редакции.

---

# ⭐ Поддержка

Если проект оказался вам полезен — поставьте ⭐ на [GitHub](https://github.com/alekskobelev/qa_kit). Это помогает другим находить проект и развивать его дальше.
