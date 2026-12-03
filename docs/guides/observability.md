# Логи и метрики

В QA Kit логи собираются через Filebeat в Elasticsearch и просматриваются в Kibana. Метрики собирает Prometheus; Grafana предоставляет панели. Node Exporter и cAdvisor отдают метрики хоста и контейнеров.

## Логи

1. Проверьте состояние Elasticsearch: `http://localhost:9200/_cluster/health?pretty`.
2. Откройте Kibana: `http://localhost:5601/`.
3. В Kibana создайте data view для индексов Filebeat, затем откройте **Discover**: `http://localhost:5601/app/discover`.
4. Если новые записи не появляются, проверьте логи Filebeat и Elasticsearch:

```powershell
docker compose logs --tail 100 filebeat elasticsearch
```

## Метрики

- Prometheus: `http://localhost:9090/`; цели сбора: `http://localhost:9090/targets`. Убедитесь, что ожидаемые цели имеют состояние `UP`.
- Grafana: `http://localhost:3000/`; демо-учётные данные стенда — `admin` / `admin`.
- Node Exporter: `http://localhost:9101/metrics`.
- cAdvisor: `http://localhost:8083/`.

Если Prometheus или Grafana не запущены, включите их командой `docker compose up -d prometheus grafana`. Состояние контейнеров и логи можно проверить через `docker compose ps` и `docker compose logs --tail 100 prometheus grafana node-exporter cadvisor`.

## Sentry

Sentry SDK в Python-сервисах опционален. Локального сервера Sentry в Compose нет; для отправки нужен DSN существующего облачного или self-hosted проекта. При пустом `SENTRY_DSN` отправка выключена, и сервис выводит предупреждение при старте.

При настроенном DSN исключения и логи уровня `ERROR` отправляются в Sentry, а логи `WARNING` и выше прикладываются к событиям как breadcrumbs. Обычные `INFO`-логи не отправляются. После изменения `.env` пересоздайте Python-сервисы командой из [руководства по фронтендам](/frontends/README.html). Не коммитьте DSN и не включайте секреты или персональные данные в сообщения логов.
