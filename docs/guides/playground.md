# API Playground

Open the local interface at `http://localhost:8091/`. It provides interactive REST, GraphQL, WebSocket, and gRPC tools for the QA Kit services.

## REST

Choose a request from the collection or set the HTTP method and path yourself. The **Parameters**, **Headers**, and **Body** tabs let you edit query parameters, a JSON headers object, and the request body. Send with the button or `Ctrl+Enter`.

The response panel shows the HTTP status, elapsed time, response size, body, and response headers. You can copy or download the response, copy a cURL command, cancel a long-running request, and restore recent HTTP or GraphQL requests from the local browser history.

## GraphQL

Choose a query or mutation template, edit the GraphQL document and variables, then run it. GraphQL errors are shown in the response even when the HTTP transport returns status 200.

## WebSocket

Set the endpoint, connect, and send a JSON object. The message templates match the `websocket-service` actions (`echo`, `triplet_demo`, `broadcast`, `list_orders`, and `get_order`). Incoming and outgoing frames appear in the event log. Use browser developer tools and **Network** to inspect HTTP requests and WebSocket frames.

## gRPC

The gRPC workspace embeds the local grpcui browser client at `http://localhost:8084/`. grpcui discovers `qa.OrderService` and its `GetOrder`, `CreateOrder`, and `ChangeStatus` methods through server reflection. If the embedded client does not load, use **Открыть UI** to open grpcui in a separate tab. The `.proto` contract is also linked from the gRPC workspace.

The service needs to be running before making calls. Start it with `docker compose up -d grpc-service grpcui`; the gRPC endpoint listens on port `50051`.

## Service events

To follow an order through the system, create it through REST or GraphQL, then inspect REST-published `order_events` in Kafka UI and the stored row in PostgreSQL. The Kafka worker is asynchronous, so allow a moment for the event record to appear.

Service URLs are configurable from **Среда запросов** and saved in this browser. The defaults use the hostname from the current page; check service CORS settings if the Playground is opened from another machine.

The Playground runs in a separate container. Check it with `docker compose ps playground`; its logs are available through `docker compose logs --tail 100 playground`.
