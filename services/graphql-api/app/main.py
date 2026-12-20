from contextlib import asynccontextmanager
import os

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from prometheus_fastapi_instrumentator import Instrumentator
from sqlalchemy import text
from strawberry.fastapi import GraphQLRouter

from common.lifecycle import ping_redis
from common.tracing import init_sentry

from .db import SessionLocal
from .schema import DEFAULT_REDIS_URL, init_db, schema
from .tracing import setup_fastapi_tracing

init_sentry(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    yield


app = FastAPI(
    title="QA Kit GraphQL API",
    version="0.1.0",
    lifespan=lifespan,
)

origins = os.getenv(
    "CORS_ALLOW_ORIGINS",
    "http://localhost:8090,http://localhost:8091,http://localhost:8088,http://127.0.0.1:8090,http://127.0.0.1:8091,http://127.0.0.1:8088",
).split(",")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in origins if o.strip()],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

setup_fastapi_tracing(app, "graphql-api")
Instrumentator(
    excluded_handlers=["/health", "/metrics"],
    should_group_status_codes=False,
).instrument(app).expose(app)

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
    return {
        "status": "ok",
        "postgres": "ok",
        "redis": ping_redis(DEFAULT_REDIS_URL),
    }
