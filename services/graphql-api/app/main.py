import os
import logging
import sentry_sdk
from sentry_sdk.integrations.logging import LoggingIntegration

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from strawberry.fastapi import GraphQLRouter
from prometheus_fastapi_instrumentator import Instrumentator

from .schema import schema
from .db import SessionLocal
from sqlalchemy import text

sentry_dsn = os.getenv("SENTRY_DSN")
if not sentry_dsn:
    logging.getLogger(__name__).warning(
        "Sentry is disabled because SENTRY_DSN is not configured."
    )

sentry_sdk.init(
    dsn=sentry_dsn or None,
    environment=os.getenv("SENTRY_ENVIRONMENT", "local"),
    integrations=[
        LoggingIntegration(level=logging.WARNING, event_level=logging.ERROR)
    ],
)

app = FastAPI(
    title="QA Kit GraphQL API",
    version="0.1.0",
)

origins = os.getenv(
    "CORS_ALLOW_ORIGINS",
    "http://localhost:8090,http://localhost:8091,http://127.0.0.1:8090,http://127.0.0.1:8091",
).split(",")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in origins if o.strip()],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

Instrumentator().instrument(app).expose(app)

graphql_app = GraphQLRouter(schema)

app.include_router(graphql_app, prefix="/graphql")


@app.get("/health")
async def health():
    db = SessionLocal()
    try:
        db.execute(text("SELECT 1"))
    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail="PostgreSQL is unavailable",
        ) from exc
    finally:
        db.close()
    return {"status": "ok"}
