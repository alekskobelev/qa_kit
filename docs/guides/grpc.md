# gRPC API

Сервис доступен по адресу `localhost:50051`. Браузерный UI находится на `http://localhost:8084/`: он обнаруживает `OrderService` через gRPC server reflection и отправляет запросы локальному сервису.

Запустите сервис и UI из корня проекта:

```powershell
docker compose up -d --build grpc-service grpcui
```

## Методы

| Метод | Поля запроса | Назначение |
|---|---|---|
| `GetOrder` | `id` | Получить заказ по ID |
| `CreateOrder` | `customer` | Создать заказ со статусом `created` |
| `ChangeStatus` | `id`, `status` | Выполнить допустимый переход статуса |

Выберите метод в gRPC UI, заполните поля запроса и нажмите **Invoke**. Ответ содержит `id`, `customer`, `status` и `error`. Если заказ не найден или переход статуса недопустим, описание ошибки возвращается в поле `error`.

Методы `CreateOrder` и `ChangeStatus` также публикуют события `order_created` и `order_status_changed` в Kafka (`order_events`) и отправляют спаны в Jaeger.

Файл схемы `.proto`: `http://localhost:8090/proto/grpc/order.proto`. Для gRPC-клиента на хосте используйте `localhost:50051`; из другого Compose-контейнера — `grpc-service:50051`.

Если UI не показывает методы, проверьте состояние `grpc-service` и его логи:

```powershell
docker compose ps grpc-service grpcui
docker compose logs --tail 100 grpc-service grpcui
```
