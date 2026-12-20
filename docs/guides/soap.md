# SOAP API

SOAP-сервис предоставляет операцию `GetOrder` по адресу `http://localhost:8082/` (реализация на **Spyne 2.14.0** с патчем совместимости `six.moves` для Python 3.12 и поддержкой CORS/preflight для запросов из браузерного Playground). WSDL-описание доступно на `http://localhost:8082/?wsdl` — импортируйте его в SoapUI, Postman или другой SOAP-клиент.

## Получение заказа (`GetOrder`)

Пример XML-запроса (`POST http://localhost:8082/`, `Content-Type: text/xml; charset=utf-8`):

```xml
<soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/" xmlns:qa="qa.soap.orders">
   <soapenv:Header/>
   <soapenv:Body>
      <qa:GetOrder>
         <qa:id>1</qa:id>
      </qa:GetOrder>
   </soapenv:Body>
</soapenv:Envelope>
```

Ответ содержит поля `id`, `customer`, `status` и `error`. Если заказ не найден, сервис возвращает `error: "order not found"`.

## Healthcheck и проверка работы

- `GET http://localhost:8082/health` проверяет подключение к PostgreSQL (`SELECT 1`): возвращает `200 OK` (`{"status":"ok"}`) или `503 Service Unavailable` при недоступности базы.
- Доступ через API Gateway: `http://localhost:8088/soap/?wsdl`.

```powershell
docker compose ps soap-service
docker compose logs --tail 100 soap-service
```
