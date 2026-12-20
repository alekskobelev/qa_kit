# Python Load Runner (JMX-совместимый) — нагрузочное тестирование

В QA Kit встроен веб-сервис **Python Load Runner (JMX-совместимый)** на базе Python: он парсит JMX-планы (`.jmx`), выполняет нагрузочный прогон из браузера или по API и формирует отчёт.

- **Load Runner UI:** `http://localhost:8086/` (или `http://localhost:8088/jmeter/` через API Gateway)
- **HTML-отчёт последнего прогона:** `http://localhost:8086/report/`
- **Скачать готовые планы для десктопного JMeter:**
  - [qa-kit-rest-load.jmx](/jmeter/plans/qa-kit-rest-load.jmx) — нагрузка на REST API (`GET /health`, `GET /products`, `GET /orders`, `POST /orders`)
  - [qa-kit-gateway-mixed.jmx](/jmeter/plans/qa-kit-gateway-mixed.jmx) — смешанная нагрузка через API Gateway (REST + GraphQL + WireMock)

## Быстрый старт в браузере

1. Откройте [JMeter UI](http://localhost:8086/).
2. Выберите план (`qa-kit-rest-load.jmx` или `qa-kit-gateway-mixed.jmx`), либо загрузите свой `.jmx`-файл.
3. Укажите параметры нагрузки:
   - **Потоки (`threads`)** — число виртуальных пользователей (по умолчанию `5`).
   - **Ramp-up (`rampup`)** — время плавного разгона в секундах (по умолчанию `3`).
   - **Итерации (`loops`)** — число повторов сценария на каждый поток (по умолчанию `10`).
   - **Цель (`host` / `port`)** — внутри Docker-сети используйте имена сервисов Compose (`api-rest:8000`, `gateway:8080`, `graphql-api:8000`, `mock-service:8080`).
4. Нажмите **Запустить тест**.
5. После завершения посмотрите таблицу метрик (`Avg`, `p95`, `RPS`, `Errors %`) и нажмите **Открыть HTML-отчёт JMeter**.

Во время теста нагрузка отражается в реальном времени в [Grafana](http://localhost:3000/), [Prometheus](http://localhost:9090/) и [Jaeger](http://localhost:16686/), а созданные заказы попадают в Kafka (`order_events`) и PostgreSQL.

## Как устроен контейнер и хранение отчётов

Контейнер `jmeter` запускает собственный веб-сервис `services/jmeter/app/server.py` под непривилегированным пользователем `appuser` (JVM и бинарный CLI `jmeter` внутри образа не устанавливаются).

- Готовые `.jmx`-планы лежат в `/app/plans` и подходят как для встроенного раннера, так и для открытия в настольном Apache JMeter.
- Результаты запусков и отчёты сохраняются в `/data` (при отсутствии прав на запись в bind-mount автоматически используется fallback `/tmp/jmeter-data`).
- Посмотреть логи и перезапустить сервис можно командами:

```powershell
docker compose logs --tail 100 jmeter
docker compose up -d --build jmeter
```

Если контейнер ещё не запущен:

```powershell
docker compose up -d --build jmeter
```
