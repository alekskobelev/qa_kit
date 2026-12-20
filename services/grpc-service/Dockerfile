FROM python:3.12-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

COPY services/grpc-service/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && addgroup --system appgroup \
    && adduser --system --ingroup appgroup --no-create-home appuser

COPY services/grpc-service/proto ./proto
COPY services/common ./common
COPY services/grpc-service/app ./app

RUN python -m grpc_tools.protoc \
    -I./proto \
    --python_out=./app \
    --grpc_python_out=./app \
    ./proto/order.proto \
    && chown -R appuser:appgroup /app

USER appuser

CMD ["python", "-m", "app.server"]
