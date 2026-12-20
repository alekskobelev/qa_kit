FROM python:3.12-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

RUN addgroup --system appgroup \
    && adduser --system --ingroup appgroup --no-create-home appuser

COPY app ./app
RUN chown -R appuser:appgroup /app

USER appuser

EXPOSE 9999

CMD ["python", "/app/app/server.py"]
