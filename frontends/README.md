# Фронтенды QA Kit

В `portal` и `playground` находятся статические HTML/CSS/JavaScript-интерфейсы. Сборщик и Node.js для их запуска не нужны: страницы отдаёт Nginx в Docker.

## Как начать

1. Из корня репозитория запустите `docker compose up -d --build`.
2. Убедитесь, что основные контейнеры работают: `docker compose ps`.
3. Откройте [Портал сервисов](http://localhost:8090) и перейдите в [API Playground](http://localhost:8091).
4. В Playground создайте заказ через REST (`POST /orders`) или GraphQL, затем откройте Kafka UI и проверьте событие в `order_events`. Worker Kafka записывает событие в PostgreSQL. Логи сервисов смотрите в Kibana, метрики — в Prometheus/Grafana.

Полная команда запускает все сервисы, включая Prometheus и Grafana. Если поднимаете только часть стенда, запустите мониторинг отдельно: `docker compose up -d prometheus grafana`.

## Каталог сервисов

| Сервис | Адрес | Как использовать |
|---|---|---|
| Портал | http://localhost:8090 | Каталог ссылок и порядок работы |
| API Playground | http://localhost:8091 | REST, GraphQL и WebSocket; DevTools → Network показывает трафик |
| REST API | http://localhost:8000/docs | Swagger UI; OpenAPI: `/openapi.json`; проверка: `/health`; legacy WS: `ws://localhost:8000/ws/orders` |
| GraphQL API | http://localhost:8001/graphql | GraphiQL и запросы/мутации |
| WebSocket API | http://localhost:8002/docs | Swagger, статистика `/stats`; WS: `ws://localhost:8002/ws?channel=general` |
| SOAP API | http://localhost:8082/?wsdl | WSDL для SOAP-клиента; проверка: `/health` |
| gRPC | `localhost:50051` | Веб-страницы нет; схема доступна локально по адресу http://localhost:8090/proto/grpc/order.proto |
| PostgreSQL 18 | `127.0.0.1:15432` | DBeaver или другой клиент; БД `qa_kit`, пользователь/пароль `qa` |
| Kafka API (Redpanda) | `localhost:9092` | Адрес внешнего Kafka-клиента; внутри Compose — `kafka:9092` |
| Redpanda Admin API | http://localhost:9644/v1/status/ready | Проверка готовности брокера |
| Kafka UI | http://localhost:8081 | Брокер, топики и сообщения |
| Elasticsearch | http://localhost:9200 | API; состояние кластера: `/_cluster/health?pretty` |
| Kibana | http://localhost:5601 | Поиск логов в Discover |
| Prometheus | http://localhost:9090 | Запросы метрик; цели сбора: `/targets` |
| Grafana | http://localhost:3000 | Дашборды; демо-учётные данные `admin` / `admin` |
| Node Exporter | http://localhost:9100/metrics | Текстовый endpoint метрик хоста |
| cAdvisor | http://localhost:8083 | Метрики Docker-контейнеров |

PostgreSQL 16 (`127.0.0.1:15433`) и профиль `pg16-migration` предназначены только для переноса старых данных и по умолчанию не запускаются.

Портал раздаёт руководства проекта из `/docs/guides/` и схему gRPC из `/proto/grpc/`, поэтому ссылки на инструкции и `.proto` работают локально без GitHub. После изменения документации или схемы пересоберите портал: `docker compose up -d --build portal`.

`worker-kafka` и Filebeat работают в фоне, отдельного веб-интерфейса у них нет. Worker читает события и сохраняет их в PostgreSQL; Filebeat собирает логи контейнеров в Elasticsearch. Логи можно открыть в Kibana либо получить командами `docker compose logs -f worker-kafka` и `docker compose logs -f filebeat`.

## Sentry

Python-сервисы отправляют ошибки в Sentry, если в корневом `.env` задан `SENTRY_DSN`. Начните с `.env.example`; оставьте DSN пустым, чтобы отключить отправку. SDK подключён, но Sentry UI/сервер в Compose не запускается: DSN должен указывать на уже созданный облачный или self-hosted проект. Не коммитьте личный DSN.

## Разработка интерфейсов

| Интерфейс | Основной файл |
|---|---|
| Портал | `portal/public/index.html` |
| API Playground | `playground/index.html` |

Измените соответствующий HTML-файл и пересоберите фронтенды из корня репозитория:

```powershell
docker compose up -d --build portal playground
```

Адреса API и WebSocket указаны в `playground/index.html`. Если интерфейс открыт не на том же компьютере, замените `localhost` на адрес Docker-хоста и проверьте настройки CORS сервисов. Интерфейсы поддерживают узкие экраны, клавиатурный фокус и системную настройку уменьшения анимации.
