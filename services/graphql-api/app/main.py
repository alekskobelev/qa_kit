import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from strawberry.fastapi import GraphQLRouter
from prometheus_fastapi_instrumentator import Instrumentator

from .schema import schema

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
    return {"status": "ok"}
