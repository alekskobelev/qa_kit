# Фронтенды QA Kit

В `portal` и `playground` находятся статические HTML/CSS/JavaScript-интерфейсы. Сборщик и Node.js для их запуска не нужны: страницы отдаёт Nginx в Docker.

## Как начать

1. Из корня репозитория запустите `docker compose up -d --build`.
2. Убедитесь, что основные контейнеры работают: `docker compose ps`.
3. Откройте [Портал сервисов](http://localhost:8090) и перейдите в [API Playground](http://localhost:8091).
4. В Playground создайте заказ через REST (`POST /orders`) или GraphQL, затем откройте Kafka UI и проверьте событие в `order_events`. Worker Kafka записывает событие в PostgreSQL. Логи сервисов смотрите в Kibana, метрики — в Prometheus/Grafana.

Полная команда запускает основной стенд, включая Prometheus и Grafana. Metabase вынесен в дополнительный профиль `analytics`, чтобы его большой образ не задерживал запуск остальных сервисов.

## Каталог сервисов

| Сервис | Адрес | Как использовать |
|---|---|---|
| Портал | http://localhost:8090 | Каталог ссылок и порядок работы |
| API Playground | http://localhost:8091 | REST, GraphQL, WebSocket и встроенный gRPC UI; DevTools → Network показывает трафик |
| REST API | http://localhost:8000/docs | Swagger UI; OpenAPI: `/openapi.json`; проверка: `/health`; legacy WS: `ws://localhost:8000/ws/orders` |
| GraphQL API | http://localhost:8001/graphql | GraphiQL и запросы/мутации |
| WebSocket API | http://localhost:8002/docs | Swagger описывает только HTTP health/stats/broadcast; протокол WS: `ws://localhost:8002/ws?channel=general`, см. отдельную WebSocket-инструкцию |
| SOAP API | http://localhost:8082/?wsdl | WSDL для SOAP-клиента; проверка: `/health` |
| gRPC UI | http://localhost:8084 | Браузерный клиент для `OrderService`; schema discovery через server reflection |
| gRPC API | `localhost:50051` | Методы `GetOrder`, `CreateOrder`, `ChangeStatus`; схема: http://localhost:8090/proto/grpc/order.proto |
| PostgreSQL 18 | `127.0.0.1:15432` | DBeaver или другой клиент; БД `qa_kit`, пользователь/пароль `qa` |
| Metabase | http://localhost:3001 | BI-интерфейс; при первом запуске создайте администратора, затем добавьте PostgreSQL |
| Kafka API (Redpanda) | `localhost:9092` | Адрес внешнего Kafka-клиента; внутри Compose — `kafka:9092` |
| Redpanda Admin API | http://localhost:9644/v1/status/ready | Проверка готовности брокера |
| Kafka UI | http://localhost:8081 | Брокер, топики и сообщения |
| Elasticsearch | http://localhost:9200 | API; состояние кластера: `/_cluster/health?pretty` |
| Kibana | http://localhost:5601 | Поиск логов в Discover |
| Prometheus | http://localhost:9090 | Запросы метрик; цели сбора: `/targets` |
| Grafana | http://localhost:3000 | Дашборды; демо-учётные данные `admin` / `admin` |
| Node Exporter | http://localhost:9101/metrics | Текстовый endpoint метрик хоста |
| cAdvisor | http://localhost:8083 | Метрики Docker-контейнеров |

PostgreSQL 16 (`127.0.0.1:15433`) и профиль `pg16-migration` предназначены только для переноса старых данных и по умолчанию не запускаются.

Портал показывает отдельные HTML-инструкции для REST, GraphQL, WebSocket, gRPC, SOAP, API Playground и наблюдаемости. Для чтения открывайте HTML-страницы; Markdown остаётся источником текста для редактирования. Общий каталог HTML-инструкций и правила обновления находятся в [каталоге документации](../docs/README.md). Страницы доступны под `/docs/guides/*.html`, исходники — в `docs/guides/*.md`. Схема gRPC доступна локально в `/proto/grpc/`. После изменения документации или схемы пересоберите портал: `docker compose up -d --build portal`.

### Настройка подключения Metabase

Чтобы запустить Metabase вместе с зависимостями и обновлённым порталом, выполните из корня проекта `docker compose --profile analytics up -d --build portal metabase`.

Metabase работает на `http://localhost:3001` (порт 3000 занят Grafana). Для текущего локального экземпляра создан администратор `QA Admin` (`qa-admin@qa-kit.local`, команда `QA Kit`). При настройке нового экземпляра создайте локального администратора. Пароль администратора задаётся при первичной настройке: сохраните его в локальном менеджере паролей, но не добавляйте в README или репозиторий. Затем выберите добавление базы PostgreSQL и введите:

| Поле | Значение |
|---|---|
| Host | `postgres` |
| Port | `5432` |
| Database name | `qa_kit` |
| Username | `metabase_reader` |
| Password | `metabase_readonly` по умолчанию |

Это read-only учётная запись: она может читать таблицы и последовательности, но не изменять данные. Чтобы изменить пароль, задайте `METABASE_DB_PASSWORD` в корневом `.env` (создайте его из `.env.example`), затем примените его командами `docker compose --profile analytics up -d --force-recreate metabase-db-setup metabase`. Учётная запись и права создаются повторно при запуске, включая уже существующий том PostgreSQL. Состояние Metabase (дашборды, вопросы и учётная запись администратора) сохраняется в отдельном Docker-томе `metabase_data`.

`worker-kafka` и Filebeat работают в фоне, отдельного веб-интерфейса у них нет. Worker читает события и сохраняет их в PostgreSQL; Filebeat собирает логи контейнеров в Elasticsearch. Логи можно открыть в Kibana либо получить командами `docker compose logs -f worker-kafka` и `docker compose logs -f filebeat`.

## Sentry

Python-сервисы отправляют исключения и логи уровня `ERROR` в Sentry, если в корневом `.env` задан `SENTRY_DSN`. Логи `WARNING` и выше добавляются к событиям как breadcrumbs; обычные `INFO`-логи не отправляются. Если DSN пуст, отправка выключена, а при старте сервиса появляется предупреждение.

Чтобы включить отправку, скопируйте `.env.example` в `.env`, задайте `SENTRY_DSN` проекта и пересоздайте Python-сервисы:

```powershell
docker compose up -d --build api-rest graphql-api grpc-service soap-service websocket-service worker-kafka
```

Sentry UI/сервер в Compose не запускается: DSN должен указывать на уже настроенный облачный или self-hosted проект. Не коммитьте DSN и не записывайте в логи пароли, токены или персональные данные.

## Разработка интерфейсов

| Интерфейс | Основной файл |
|---|---|
| Портал | `portal/public/index.html` |
| API Playground | `playground/index.html` |

Измените соответствующий HTML-файл и пересоберите фронтенды из корня репозитория:

```powershell
docker compose up -d --build portal playground
```

Playground содержит REST-конструктор с методами, query-параметрами, headers и JSON body; панель ответа показывает статус, длительность, размер и заголовки. Доступны копирование ответа, скачивание, cURL, отмена долгого запроса, история в браузере и готовые примеры. Для GraphQL есть шаблоны query/mutation и variables, для WebSocket — шаблоны сообщений и журнал событий. gRPC UI встроен через сервис `grpcui` на порту 8084 и использует server reflection; при необходимости его можно открыть отдельно.

Адреса сервисов настраиваются в меню «Среда запросов» и сохраняются в браузере. По умолчанию hostname берётся из адреса, с которого открыт Playground. При доступе с другого компьютера укажите адрес Docker-хоста и проверьте настройки CORS сервисов. Интерфейсы поддерживают узкие экраны, клавиатурный фокус и системную настройку уменьшения анимации.
