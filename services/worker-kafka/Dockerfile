FROM python:3.12-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

COPY services/worker-kafka/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && addgroup --system appgroup \
    && adduser --system --ingroup appgroup --no-create-home appuser

COPY services/common ./common
COPY services/worker-kafka/app ./app
RUN chown -R appuser:appgroup /app

USER appuser

CMD ["python", "-m", "app.main"]
