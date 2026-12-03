# Документация QA Kit

Этот файл — единый каталог документации проекта. Для чтения открывайте HTML-страницы из портала; Markdown-файлы остаются исходниками, которые удобно редактировать в репозитории. Каталог портала: `/docs/README.html`. Краткое описание и быстрый старт находятся в корневом `README.md`, сведения об интерфейсах — в [README фронтендов](../frontends/README.md).

## Руководства

| Тема | HTML-инструкция | Исходник Markdown |
|---|---|---|
| Запуск стенда, подключение к PostgreSQL и миграция данных | [Открыть HTML](guides/start.html) | `start.md` |
| REST API | [Открыть HTML](guides/restapi.html) | `restapi.md` |
| GraphQL API | [Открыть HTML](guides/graphql.html) | `graphql.md` |
| gRPC API | [Открыть HTML](guides/grpc.html) | `grpc.md` |
| SOAP API | [Открыть HTML](guides/soap.html) | `soap.md` |
| WebSocket | [Открыть HTML](guides/websocket.html) | `websocket.md` |
| API Playground | [Открыть HTML](guides/playground.html) | `playground.md` |
| Kafka и обработка событий | [Открыть HTML](guides/kafka.html) | `kafka.md` |
| Логи и метрики | [Открыть HTML](guides/observability.html) | `observability.md` |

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
