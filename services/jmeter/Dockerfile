FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

RUN addgroup --system appgroup \
    && adduser --system --ingroup appgroup --no-create-home appuser \
    && mkdir -p /app/plans /data/results /data/report \
    && chown -R appuser:appgroup /app /data

WORKDIR /app

COPY plans /app/plans
COPY app /app/app
RUN chown -R appuser:appgroup /app

USER appuser

EXPOSE 8086

CMD ["python3", "/app/app/server.py"]
