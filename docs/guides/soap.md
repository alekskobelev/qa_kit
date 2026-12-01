# SOAP API

The SOAP service provides the `GetOrder` operation. Its endpoint is `http://localhost:8082/`, and the WSDL is available at `http://localhost:8082/?wsdl`. The WSDL describes the service; to invoke it interactively, import that URL into a SOAP client such as SoapUI.

## Get an order

In the SOAP client, select `GetOrder`, provide the order `id`, and send the request. The response contains `id`, `customer`, `status`, and `error`. If no order exists, the response reports `order not found`.

The health endpoint is `http://localhost:8082/health`. SOAP service startup requires PostgreSQL to be available. Check the container status and logs from the repository root:

```powershell
docker compose ps soap-service
docker compose logs --tail 100 soap-service
```
