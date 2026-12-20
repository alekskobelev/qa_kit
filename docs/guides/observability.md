# Логи и метрики

В QA Kit логи собираются через Filebeat в Elasticsearch и просматриваются в Kibana. Метрики собирает Prometheus; Grafana предоставляет панели. Node Exporter и cAdvisor отдают метрики хоста и контейнеров.

## Логи

1. Проверьте состояние Elasticsearch: `http://localhost:9200/_cluster/health?pretty`.
2. Откройте Kibana: `http://localhost:5601/`.
3. Индексный паттерн `filebeat-*` и сохранённые поиски создаются автоматически контейнером `kibana-init`; сразу откройте **Discover**: `http://localhost:5601/app/discover`.
4. Если новые записи не появляются, проверьте логи Filebeat и Elasticsearch:

```powershell
docker compose logs --tail 100 filebeat elasticsearch
```

## Метрики

- Prometheus: `http://localhost:9090/`; цели сбора: `http://localhost:9090/targets`, правила алертов (`alert_rules.yml`: `ServiceDown`, `HighHttp5xxRate`, `HighApiLatency`): `http://localhost:9090/alerts`. Убедитесь, что ожидаемые цели имеют состояние `UP`.
- Grafana: `http://localhost:3000/`; анонимный просмотр дашбордов включён с ролью **Viewer**, а для редактирования используйте учётные данные стенда `admin` / `admin`. Дашборд **QA Kit — Overview** показывает **400-е (`4xx`)** и **500-е (`5xx`)** ошибки, а также конкретные коды (`400`, `402`, `403`, `404`, `422`, `503`) без агрегации; в шапке доступны фильтры по периоду (`Период`) и сервису (`Сервис`).
- Node Exporter: `http://localhost:9101/metrics`.
- cAdvisor: `http://localhost:8083/`.
- Jaeger (трассировка OpenTelemetry): `http://localhost:16686/`.

Если Prometheus, Grafana или Jaeger не запущены, включите их командой `docker compose up -d prometheus grafana jaeger`. Состояние контейнеров и логи можно проверить через `docker compose ps` и `docker compose logs --tail 100 prometheus grafana node-exporter cadvisor jaeger`.

## Sentry

В Compose запущен локальный Sentry-совместимый приёмник ошибок (`services/sentry-mock`) на `http://localhost:9999/` с DSN `http://qa@sentry:9999/1` (его можно переопределить на внешний проект через `SENTRY_DSN` в `.env`).

Исключения и логи уровня `ERROR` отправляются в Sentry, а логи `WARNING` и выше прикладываются к событиям как breadcrumbs. Обычные `INFO`-логи не отправляются. Не включайте секреты или персональные данные в сообщения логов.
