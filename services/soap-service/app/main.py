import collections.abc
import http.cookies
import logging
import os
import sys
import time
import urllib
import urllib.error
import urllib.parse
import urllib.request
from types import ModuleType

# Spyne 2.14's bundled six importer cannot resolve these dotted modules here.
_spyne_moves = ModuleType("spyne.util.six.moves")
_spyne_moves.__path__ = []
_spyne_moves.collections_abc = collections.abc
_spyne_moves.http_cookies = http.cookies
_spyne_moves.urllib = urllib
sys.modules.setdefault("spyne.util.six.moves", _spyne_moves)
for _module_name, _module in (
    ("collections_abc", collections.abc),
    ("http_cookies", http.cookies),
    ("urllib", urllib),
    ("urllib.error", urllib.error),
    ("urllib.parse", urllib.parse),
    ("urllib.request", urllib.request),
):
    sys.modules.setdefault(f"spyne.util.six.moves.{_module_name}", _module)

import sentry_sdk
from sentry_sdk.integrations.logging import LoggingIntegration
from sentry_sdk.integrations.wsgi import SentryWsgiMiddleware

from wsgiref.simple_server import make_server

from spyne import Application, rpc, ServiceBase, Integer, Unicode
from spyne.protocol.soap import Soap11
from spyne.model.complex import ComplexModel
from spyne.server.wsgi import WsgiApplication

from sqlalchemy import create_engine, Column, Integer as SAInteger, String
from sqlalchemy.orm import declarative_base, sessionmaker
from sqlalchemy.exc import OperationalError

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


database_url = os.getenv("DATABASE_URL")

engine = create_engine(database_url, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

Base = declarative_base()


class Order(Base):
    __tablename__ = "orders"

    id = Column(SAInteger, primary_key=True, index=True)
    customer = Column(String, nullable=False)
    status = Column(String, nullable=False)


class OrderType(ComplexModel):
    id = Integer
    customer = Unicode
    status = Unicode
    error = Unicode


class OrderSoapService(ServiceBase):
    @rpc(Integer, _returns=OrderType)
    def GetOrder(ctx, id):
        session = SessionLocal()
        try:
            order = session.query(Order).filter(Order.id == id).first()
            if not order:
                return OrderType(
                    id=0,
                    customer=u"",
                    status=u"",
                    error=u"order not found",
                )
            return OrderType(
                id=order.id,
                customer=order.customer,
                status=order.status,
                error=u"",
            )
        finally:
            session.close()


last_database_error = None
for _ in range(10):
    try:
        Base.metadata.create_all(bind=engine)
        break
    except OperationalError as exc:
        last_database_error = exc
        time.sleep(2)
else:
    raise RuntimeError(
        "PostgreSQL is unavailable after 10 startup attempts"
    ) from last_database_error


soap_app = Application(
    [OrderSoapService],
    tns="qa.soap.orders",
    in_protocol=Soap11(validator="lxml"),
    out_protocol=Soap11(),
)

wsgi_app = SentryWsgiMiddleware(WsgiApplication(soap_app))


class HealthAwareWSGI:
    def __init__(self, application):
        self.application = application

    def __call__(self, environ, start_response):
        if environ.get("PATH_INFO") == "/health" and environ.get("REQUEST_METHOD") == "GET":
            body = b'{"status":"ok"}'
            start_response(
                "200 OK",
                [
                    ("Content-Type", "application/json"),
                    ("Content-Length", str(len(body))),
                ],
            )
            return [body]
        return self.application(environ, start_response)


health_aware_wsgi_app = HealthAwareWSGI(wsgi_app)


if __name__ == "__main__":
    server = make_server("0.0.0.0", 8080, health_aware_wsgi_app)
    print("SOAP service started on :8080 (/)")
    server.serve_forever()
