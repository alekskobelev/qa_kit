from decimal import Decimal
import json
import logging
import os
import time
from typing import Any, Dict, Optional, Tuple, Union
import urllib.error
import urllib.parse
import urllib.request

from opentelemetry.trace import SpanKind, Status, StatusCode

from common.tracing import get_tracer, inject_traceparent

logger = logging.getLogger(__name__)
tracer = get_tracer("api-rest.mock-client")

MOCK_SERVICE_URL = os.getenv("MOCK_SERVICE_URL", "").strip().rstrip("/")


def _http_json(
    method: str,
    url: str,
    payload: Optional[Dict[str, Any]] = None,
    timeout: float = 3.0,
    span_name: Optional[str] = None,
) -> Tuple[int, Dict[str, Any]]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers: Dict[str, str] = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"

    parsed_path = urllib.parse.urlparse(url).path or "/"
    op_name = span_name or f"http.client {method} {parsed_path}"
    with tracer.start_as_current_span(
        op_name,
        kind=SpanKind.CLIENT,
        attributes={
            "http.method": method,
            "http.url": url,
            "peer.service": "mock-service",
        },
    ) as span:
        inject_traceparent(headers)
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8")
                span.set_attribute("http.status_code", resp.status)
                return resp.status, json.loads(raw) if raw else {}
        except urllib.error.HTTPError as err:
            span.set_attribute("http.status_code", err.code)
            if err.code >= 500:
                span.set_status(Status(StatusCode.ERROR, str(err.reason)))
            raw = err.read().decode("utf-8", errors="replace")
            try:
                body = json.loads(raw) if raw else {"error": err.reason}
            except Exception:
                body = {"error": raw or str(err.reason)}
            return err.code, body
        except Exception as exc:
            span.record_exception(exc)
            span.set_status(Status(StatusCode.ERROR, str(exc)))
            raise


def fetch_shipping_quote(city: str) -> Optional[Dict[str, Any]]:
    if not MOCK_SERVICE_URL or not city:
        return None
    query = urllib.parse.urlencode({"city": city})
    try:
        code, body = _http_json(
            "GET", f"{MOCK_SERVICE_URL}/shipping/quote?{query}", timeout=2.0
        )
        if code == 200 and isinstance(body, dict):
            return body
    except Exception as exc:
        logger.warning("Mock shipping quote failed: %s", exc)
    return None


def _is_risk_rejected(code: int, body: Dict[str, Any]) -> Optional[str]:
    if code >= 400:
        return body.get("reason") or body.get("error") or f"risk_http_{code}"
    if body.get("approved") is False or body.get("allowed") is False:
        return body.get("reason") or "risk_check_rejected"
    risk_level = str(body.get("risk_level") or "").strip().lower()
    if risk_level in {"high", "blocked", "rejected"}:
        return body.get("reason") or f"risk_level_{risk_level}"
    return None


def authorize_payment(
    order_id: int,
    amount: Union[Decimal, float, int, str],
    card_last4: str,
    chaos_cfg: Dict[str, Any],
) -> Tuple[bool, int, Dict[str, Any]]:
    amount_num = float(Decimal(str(amount)).quantize(Decimal("0.01")))
    slow_ms = int(chaos_cfg.get("slow_payment_ms") or 0)
    if slow_ms > 0:
        time.sleep(min(slow_ms, 5000) / 1000.0)

    if chaos_cfg.get("force_payment_503"):
        if MOCK_SERVICE_URL:
            try:
                code, body = _http_json("GET", f"{MOCK_SERVICE_URL}/unstable", timeout=2.0)
                return False, (code if code >= 400 else 503), body
            except Exception:
                pass
        return False, 503, {"error": "payment_gateway_unavailable"}

    if not MOCK_SERVICE_URL:
        if card_last4 == "0000":
            return False, 402, {"status": "declined", "reason": "insufficient_funds"}
        return True, 200, {"status": "authorized", "provider": "local-fallback"}

    try:
        risk_code, risk_body = _http_json(
            "POST",
            f"{MOCK_SERVICE_URL}/risk/check",
            {"order_id": order_id, "amount": amount_num},
            timeout=2.5,
        )
        if risk_code >= 500:
            return False, 503, risk_body
        risk_reason = _is_risk_rejected(risk_code, risk_body)
        if risk_reason is not None:
            return (
                False,
                403 if risk_code == 403 else 402,
                {"status": "declined", "reason": risk_reason, "risk": risk_body},
            )
        code, body = _http_json(
            "POST",
            f"{MOCK_SERVICE_URL}/payments/authorize",
            {"order_id": order_id, "amount": amount_num, "card_last4": card_last4},
            timeout=3.0,
        )
        return code == 200, code, body
    except Exception as exc:
        logger.error("Mock payment service unreachable (fail-closed): %s", exc)
        return False, 503, {"error": "payment_gateway_unavailable", "detail": str(exc)}
