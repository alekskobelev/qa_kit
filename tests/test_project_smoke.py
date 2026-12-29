import base64
import hashlib
import json
import os
from pathlib import Path
import socket
import struct
import subprocess
import time
import unittest
import urllib.error
from urllib.parse import urlparse
import urllib.request
import uuid
import xml.etree.ElementTree as ET


REST = os.getenv("QA_REST_URL", "http://localhost:8000").rstrip("/")
GRAPHQL = os.getenv("QA_GRAPHQL_URL", "http://localhost:8001/graphql").rstrip("/")
WS_URL = os.getenv("QA_WS_URL", "http://localhost:8002").rstrip("/")
SOAP_URL = os.getenv("QA_SOAP_URL", "http://localhost:8082").rstrip("/")
GATEWAY = os.getenv("QA_GATEWAY_URL", "http://localhost:8087").rstrip("/")
MOCK = os.getenv("QA_MOCK_URL", "http://localhost:8085").rstrip("/")
JMETER = os.getenv("QA_JMETER_URL", "http://localhost:8086").rstrip("/")
PORTAL = os.getenv("QA_PORTAL_URL", "http://localhost:8090").rstrip("/")
JAEGER = os.getenv("QA_JAEGER_URL", "http://localhost:16686").rstrip("/")
ELASTICSEARCH = os.getenv("QA_ELASTICSEARCH_URL", "http://localhost:9200").rstrip("/")
KIBANA = os.getenv("QA_KIBANA_URL", "http://localhost:5601").rstrip("/")
PROMETHEUS = os.getenv("QA_PROMETHEUS_URL", "http://localhost:9090").rstrip("/")
GRAFANA = os.getenv("QA_GRAFANA_URL", "http://localhost:3000").rstrip("/")
SENTRY = os.getenv("QA_SENTRY_URL", "http://localhost:9999").rstrip("/")
REDIS_UI = os.getenv("QA_REDIS_UI_URL", "http://localhost:8089").rstrip("/")


def request_json(method, url, payload=None):
    data = None
    headers = {}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(request, timeout=10) as response:
        return response.status, dict(response.headers.items()), json.loads(
            response.read().decode("utf-8")
        )


def _run_docker_compose(*args):
    result = subprocess.run(
        ["docker", "compose", *args],
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        err = result.stderr or ""
        if (
            "unknown command: docker compose" in err
            or ("Access is denied" in err and ".docker" in err)
        ):
            raise unittest.SkipTest(
                "Docker Compose CLI is unavailable in the current sandbox"
            )
    return result


def _ws_send_frame(sock: socket.socket, opcode: int, data: bytes) -> None:
    mask_key = os.urandom(4)
    length = len(data)
    header = bytearray([0x80 | opcode])
    if length < 126:
        header.append(0x80 | length)
    elif length < 65536:
        header.append(0x80 | 126)
        header.extend(struct.pack("!H", length))
    else:
        header.append(0x80 | 127)
        header.extend(struct.pack("!Q", length))
    header.extend(mask_key)
    masked = bytes(b ^ mask_key[i % 4] for i, b in enumerate(data))
    sock.sendall(bytes(header) + masked)


def _ws_recv_exact(sock: socket.socket, size: int) -> bytes:
    buf = bytearray()
    while len(buf) < size:
        chunk = sock.recv(size - len(buf))
        if not chunk:
            raise EOFError("WebSocket connection closed unexpectedly")
        buf.extend(chunk)
    return bytes(buf)


def _ws_recv_frame(sock: socket.socket) -> tuple[int, bytes]:
    b1, b2 = _ws_recv_exact(sock, 2)
    opcode = b1 & 0x0F
    masked = bool(b2 & 0x80)
    length = b2 & 0x7F
    if length == 126:
        (length,) = struct.unpack("!H", _ws_recv_exact(sock, 2))
    elif length == 127:
        (length,) = struct.unpack("!Q", _ws_recv_exact(sock, 8))
    mask_key = _ws_recv_exact(sock, 4) if masked else b""
    payload = _ws_recv_exact(sock, length)
    if masked:
        payload = bytes(b ^ mask_key[i % 4] for i, b in enumerate(payload))
    return opcode, payload


class ProjectSmokeTests(unittest.TestCase):
    def test_compose_configuration(self):
        result = _run_docker_compose("config", "--quiet")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_kafka_host_listener_is_advertised(self):
        result = _run_docker_compose("config", "--format", "json")
        self.assertEqual(result.returncode, 0, result.stderr)

        kafka = json.loads(result.stdout)["services"]["kafka"]
        command = kafka["command"]
        self.assertIn(
            "--advertise-kafka-addr=internal://kafka:9092,external://localhost:9092",
            command,
        )
        host_port = next(
            port for port in kafka["ports"] if port["published"] == "9092"
        )
        self.assertEqual(host_port["target"], 19092)

    def test_rest_health(self):
        status, _, body = request_json("GET", REST + "/health")
        self.assertEqual(status, 200)
        self.assertEqual(body["status"], "ok")
        self.assertEqual(body.get("postgres"), "ok")

    def test_rest_pagination_headers(self):
        status, headers, body = request_json(
            "GET", REST + "/orders?page=1&per_page=1"
        )
        self.assertEqual(status, 200)
        self.assertIsInstance(body, list)
        header_names = {name.lower(): value for name, value in headers.items()}
        self.assertIn("x-total-count", header_names)
        self.assertIn("x-total-pages", header_names)

    def test_rest_redis_cache_headers(self):
        _, _, created = request_json(
            "POST",
            REST + "/orders",
            {"customer": f"Cache Smoke {uuid.uuid4().hex[:6]}"},
        )
        order_id = created["id"]
        _, headers1, _ = request_json("GET", f"{REST}/orders/{order_id}")
        _, headers2, _ = request_json("GET", f"{REST}/orders/{order_id}")
        h1 = {k.lower(): v for k, v in headers1.items()}
        h2 = {k.lower(): v for k, v in headers2.items()}
        self.assertEqual(h1.get("x-cache"), "MISS")
        self.assertEqual(h2.get("x-cache"), "HIT")

    def test_openapi_snapshot_matches_live(self):
        snapshot_path = (
            Path(__file__).resolve().parent.parent / "services/api-rest/openapi.json"
        )
        snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
        status, _, live = request_json("GET", REST + "/openapi.json")
        self.assertEqual(status, 200)
        self.assertEqual(live.get("paths"), snapshot.get("paths"))
        self.assertEqual(live.get("components"), snapshot.get("components"))

    def test_graphql_mutation_name(self):
        status, _, body = request_json(
            "POST",
            GRAPHQL,
            {
                "query": (
                    'mutation { createOrder(customer: "Smoke Test") '
                    "{ id customer status } }"
                )
            },
        )
        self.assertEqual(status, 200)
        self.assertNotIn("errors", body)
        self.assertEqual(body["data"]["createOrder"]["status"], "created")

    def test_websocket_service_health_and_echo_protocol(self):
        status, _, body = request_json("GET", WS_URL + "/health")
        self.assertEqual(status, 200)
        self.assertEqual(body["status"], "ok")

        parsed = urlparse(WS_URL)
        host = parsed.hostname or "localhost"
        port = parsed.port or 8002
        ws_key = base64.b64encode(os.urandom(16)).decode("ascii")
        expected_accept = base64.b64encode(
            hashlib.sha1(
                (ws_key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode("ascii")
            ).digest()
        ).decode("ascii")

        with socket.create_connection((host, port), timeout=10) as sock:
            sock.settimeout(10)
            req = (
                f"GET /ws?channel=general HTTP/1.1\r\n"
                f"Host: {host}:{port}\r\n"
                f"Upgrade: websocket\r\n"
                f"Connection: Upgrade\r\n"
                f"Sec-WebSocket-Key: {ws_key}\r\n"
                f"Sec-WebSocket-Version: 13\r\n\r\n"
            ).encode("ascii")
            sock.sendall(req)

            raw_hdr = b""
            while b"\r\n\r\n" not in raw_hdr:
                chunk = sock.recv(1024)
                if not chunk:
                    break
                raw_hdr += chunk
            hdr_text = raw_hdr.decode("utf-8", errors="replace")
            self.assertIn("101", hdr_text.splitlines()[0])
            self.assertIn(expected_accept, hdr_text)

            opcode, hello_raw = _ws_recv_frame(sock)
            self.assertEqual(opcode, 1)
            hello = json.loads(hello_raw.decode("utf-8"))
            self.assertEqual(hello["type"], "system")

            req_id = f"smoke-{uuid.uuid4().hex[:8]}"
            _ws_send_frame(
                sock,
                1,
                json.dumps(
                    {
                        "action": "echo",
                        "request_id": req_id,
                        "payload": {"msg": "ping"},
                    }
                ).encode("utf-8"),
            )

            seen_types = set()
            for _ in range(5):
                op, frame = _ws_recv_frame(sock)
                if op != 1:
                    continue
                msg = json.loads(frame.decode("utf-8"))
                if msg.get("request_id") == req_id:
                    seen_types.add(msg.get("type"))
                if {"ack", "echo"}.issubset(seen_types):
                    break
            self.assertIn("ack", seen_types)
            self.assertIn("echo", seen_types)
            _ws_send_frame(sock, 8, b"")

    def test_soap_wsdl_and_get_order(self):
        with urllib.request.urlopen(SOAP_URL + "/?wsdl", timeout=10) as response:
            self.assertEqual(response.status, 200)
            wsdl = ET.fromstring(response.read())
        self.assertEqual(
            wsdl.tag,
            "{http://schemas.xmlsoap.org/wsdl/}definitions",
        )

        envelope = (
            '<?xml version="1.0" encoding="utf-8"?>'
            '<soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/" '
            'xmlns:qa="qa.soap.orders">'
            "<soapenv:Header/>"
            "<soapenv:Body><qa:GetOrder><qa:id>1</qa:id></qa:GetOrder></soapenv:Body>"
            "</soapenv:Envelope>"
        ).encode("utf-8")
        req = urllib.request.Request(
            SOAP_URL + "/",
            data=envelope,
            headers={
                "Content-Type": "text/xml; charset=utf-8",
                "SOAPAction": '"GetOrder"',
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=10) as response:
            self.assertEqual(response.status, 200)
            resp_xml = ET.fromstring(response.read())
        text_nodes = [
            el.text for el in resp_xml.iter() if el.tag.endswith("}id") and el.text
        ]
        self.assertTrue(len(text_nodes) >= 1)

    def test_gateway_health_and_routing(self):
        status, headers, body = request_json("GET", GATEWAY + "/health")
        self.assertEqual(status, 200)
        self.assertEqual(body["service"], "gateway")
        h = {k.lower(): v for k, v in headers.items()}
        self.assertEqual(h.get("x-gateway"), "qa-kit-gateway")

        api_status, _, api_body = request_json("GET", GATEWAY + "/api/health")
        self.assertEqual(api_status, 200)
        self.assertEqual(api_body["status"], "ok")

        gql_status, _, gql_body = request_json(
            "POST", GATEWAY + "/graphql", {"query": "{ ordersCount }"}
        )
        self.assertEqual(gql_status, 200)
        self.assertNotIn("errors", gql_body)
        self.assertIsInstance(gql_body["data"]["ordersCount"], int)

        with urllib.request.urlopen(GATEWAY + "/soap/?wsdl", timeout=10) as resp:
            self.assertEqual(resp.status, 200)
            wsdl = ET.fromstring(resp.read())
            self.assertEqual(wsdl.tag, "{http://schemas.xmlsoap.org/wsdl/}definitions")

        mock_status, _, mock_body = request_json(
            "GET", GATEWAY + "/mock/shipping/quote?city=Moscow"
        )
        self.assertEqual(mock_status, 200)
        self.assertEqual(mock_body["city"], "Moscow")

        with self.assertRaises(urllib.error.HTTPError) as admin_ctx:
            request_json("GET", GATEWAY + "/mock/__admin/mappings")
        self.assertEqual(admin_ctx.exception.code, 403)
        admin_ctx.exception.close()

    def test_mock_service_endpoints(self):
        status, _, body = request_json(
            "POST",
            MOCK + "/payments/authorize",
            {"order_id": 1, "amount": 500, "card_last4": "4242"},
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["status"], "authorized")

        with self.assertRaises(urllib.error.HTTPError) as ctx:
            request_json(
                "POST",
                MOCK + "/payments/authorize",
                {"order_id": 1, "amount": 500, "card_last4": "0000"},
            )
        self.assertEqual(ctx.exception.code, 402)
        ctx.exception.close()

    def test_jaeger_ui_and_services(self):
        with urllib.request.urlopen(JAEGER + "/", timeout=10) as response:
            self.assertEqual(response.status, 200)

        status, _, body = request_json("GET", JAEGER + "/api/services")
        self.assertEqual(status, 200)
        self.assertIn("api-rest", body.get("data") or [])

    def test_jmeter_ui_run_and_portal_assets(self):
        status, _, body = request_json("GET", JMETER + "/health")
        self.assertEqual(status, 200)
        self.assertEqual(body["status"], "ok")
        self.assertEqual(body["service"], "jmeter")

        plans_status, _, plans_body = request_json("GET", JMETER + "/api/plans")
        self.assertEqual(plans_status, 200)
        plan_names = [p["name"] for p in plans_body.get("plans", [])]
        self.assertIn("qa-kit-rest-load.jmx", plan_names)

        try:
            run_status, _, run_body = request_json(
                "POST",
                JMETER + "/api/run",
                {
                    "plan": "qa-kit-rest-load.jmx",
                    "host": "api-rest",
                    "port": 8000,
                    "protocol": "http",
                    "threads": 1,
                    "rampup": 0,
                    "loops": 1,
                },
            )
            self.assertEqual(run_status, 202)
            self.assertEqual(run_body["status"], "running")
        except urllib.error.HTTPError as exc:
            if exc.code != 409:
                raise
            exc.close()

        deadline = time.time() + 15
        final_status = None
        while time.time() < deadline:
            _, _, st = request_json("GET", JMETER + "/api/status")
            if st.get("status") != "running":
                final_status = st
                break
            time.sleep(0.5)
        self.assertIsNotNone(final_status, "JMeter run did not finish in time")
        self.assertEqual(final_status["status"], "completed")
        self.assertGreaterEqual(
            (final_status.get("summary") or {}).get("overall", {}).get("samples", 0), 1
        )

        with self.assertRaises(urllib.error.HTTPError) as ssrf_ctx:
            request_json(
                "POST",
                JMETER + "/api/upload",
                {
                    "filename": "smoke-ssrf.jmx",
                    "content": (
                        '<jmeterTestPlan version="1.2"><hashTree>'
                        '<HTTPSamplerProxy testname="Bad">'
                        '<stringProp name="HTTPSampler.path">/@evil.example/</stringProp>'
                        '<stringProp name="HTTPSampler.method">GET</stringProp>'
                        "</HTTPSamplerProxy><hashTree/></hashTree></jmeterTestPlan>"
                    ),
                },
            )
        self.assertEqual(ssrf_ctx.exception.code, 400)
        ssrf_ctx.exception.close()

        gw_status, _, gw_body = request_json("GET", GATEWAY + "/jmeter/health")
        self.assertEqual(gw_status, 200)
        self.assertEqual(gw_body["service"], "jmeter")

        with urllib.request.urlopen(
            PORTAL + "/jmeter/plans/qa-kit-rest-load.jmx", timeout=10
        ) as resp:
            self.assertEqual(resp.status, 200)
            jmx = ET.fromstring(resp.read())
            self.assertEqual(jmx.tag, "jmeterTestPlan")

        with urllib.request.urlopen(PORTAL + "/", timeout=10) as resp:
            self.assertEqual(resp.status, 200)
            index_html = resp.read().decode("utf-8")
            self.assertIn("Каталог сервисов", index_html)
            self.assertEqual(resp.headers.get("X-Content-Type-Options"), "nosniff")

        for asset_path in ("/assets/common.css", "/assets/common.js", "/favicon.svg"):
            with urllib.request.urlopen(PORTAL + asset_path, timeout=10) as resp:
                self.assertEqual(resp.status, 200)
                self.assertGreater(len(resp.read()), 0)

        for gw_path in ("/", "/trainer.html", "/api/health", "/graphql-health", "/playground/", "/jmeter/"):
            with urllib.request.urlopen(GATEWAY + gw_path, timeout=10) as resp:
                self.assertEqual(resp.status, 200, f"Gateway route {gw_path} failed")

        with urllib.request.urlopen(PORTAL + "/trainer.html", timeout=10) as resp:
            self.assertEqual(resp.status, 200)
            html = resp.read().decode("utf-8")
            self.assertIn("Тренажёр заказов", html)

        for img_path in ("/assets/img/hero-lab.jpg", "/assets/img/quest-detective.jpg"):
            with urllib.request.urlopen(PORTAL + img_path, timeout=10) as resp:
                self.assertEqual(resp.status, 200)
                self.assertGreater(len(resp.read()), 0)

    def test_observability_stack_configured_and_healthy(self):
        es_status, _, es_body = request_json(
            "GET", ELASTICSEARCH + "/_cluster/health"
        )
        self.assertEqual(es_status, 200)
        self.assertEqual(es_body["status"], "green")
        self.assertEqual(es_body["unassigned_shards"], 0)

        status, _, body = request_json(
            "GET", KIBANA + "/api/saved_objects/index-pattern/qa-kit-filebeat"
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["attributes"]["title"], "filebeat-*")

        p_status, _, p_body = request_json("GET", PROMETHEUS + "/api/v1/targets")
        self.assertEqual(p_status, 200)
        self.assertEqual(p_body["status"], "success")
        active = p_body["data"]["activeTargets"]
        self.assertGreaterEqual(len(active), 6)
        down = [t["labels"].get("job") for t in active if t.get("health") != "up"]
        self.assertEqual(down, [], f"Prometheus targets down: {down}")

        g_status, _, g_body = request_json(
            "GET", GRAFANA + "/api/dashboards/uid/qa-kit-overview"
        )
        self.assertEqual(g_status, 200)
        titles = [p["title"] for p in g_body["dashboard"]["panels"]]
        self.assertTrue(any("400" in t or "4xx" in t for t in titles))
        self.assertTrue(any("500" in t or "5xx" in t for t in titles))

    def test_sentry_local_tracker_health_and_ingestion(self):
        status, _, body = request_json("GET", SENTRY + "/health")
        self.assertEqual(status, 200)
        self.assertEqual(body["status"], "ok")

        marker = f"smoke-sentry-{uuid.uuid4().hex[:8]}"
        store_status, _, store_body = request_json(
            "POST",
            SENTRY + "/api/1/store/",
            {
                "event_id": uuid.uuid4().hex,
                "level": "error",
                "server_name": "smoke-test",
                "environment": "local",
                "message": marker,
            },
        )
        self.assertEqual(store_status, 200)
        self.assertIn("id", store_body)

        ev_status, _, ev_body = request_json("GET", SENTRY + "/api/events")
        self.assertEqual(ev_status, 200)
        messages = [ev.get("message") for ev in ev_body.get("events", [])]
        self.assertIn(marker, messages)

    def test_redis_commander_ui(self):
        with urllib.request.urlopen(REDIS_UI + "/", timeout=10) as resp:
            self.assertEqual(resp.status, 200)

    def test_worker_kafka_persists_order_events(self):
        status, _, created = request_json(
            "POST",
            REST + "/orders",
            {"customer": "Kafka Worker Smoke"},
        )
        self.assertEqual(status, 200)
        order_id = created["id"]

        deadline = time.time() + 12
        events = []
        while time.time() < deadline:
            _, _, events = request_json("GET", f"{REST}/orders/{order_id}/events")
            if any(ev.get("type") == "order_created" for ev in events):
                break
            time.sleep(0.5)
        self.assertTrue(
            any(ev.get("type") == "order_created" for ev in events),
            f"worker-kafka did not persist order_created for order {order_id}: {events}",
        )

    def test_e2e_order_items_payment_and_chaos(self):
        try:
            _, _, reset_body = request_json("POST", REST + "/chaos/reset", {})
            self.assertFalse(reset_body["force_payment_503"])

            with self.assertRaises(urllib.error.HTTPError) as not_found_ctx:
                request_json("GET", f"{REST}/orders/999999999")
            self.assertEqual(not_found_ctx.exception.code, 404)
            not_found_ctx.exception.close()

            with self.assertRaises(urllib.error.HTTPError) as blank_ctx:
                request_json("POST", REST + "/orders", {"customer": "   "})
            self.assertEqual(blank_ctx.exception.code, 422)
            blank_ctx.exception.close()

            _, _, products = request_json("GET", REST + "/products?page=1&per_page=1")
            self.assertGreaterEqual(len(products), 1)
            product_id = products[0]["id"]

            status, _, created = request_json(
                "POST",
                REST + "/orders",
                {
                    "customer": "E2E Smoke",
                    "city": "Moscow",
                    "items": [{"product_id": product_id, "quantity": 2}],
                },
            )
            self.assertEqual(status, 200)
            self.assertGreater(float(created["total_amount"]), 0)
            order_id = created["id"]

            chaos_status, _, chaos_body = request_json(
                "POST",
                REST + "/chaos",
                {
                    "slow_payment_ms": 0,
                    "force_payment_503": True,
                    "allow_invalid_transition": False,
                    "skip_cache_invalidation": False,
                },
            )
            self.assertEqual(chaos_status, 200)
            self.assertTrue(chaos_body["force_payment_503"])

            with self.assertRaises(urllib.error.HTTPError) as chaos_ctx:
                request_json(
                    "POST",
                    f"{REST}/orders/{order_id}/pay",
                    {"method": "card", "card_last4": "4242"},
                )
            self.assertEqual(chaos_ctx.exception.code, 503)
            chaos_ctx.exception.close()

            _, _, reset_mid = request_json("POST", REST + "/chaos/reset", {})
            self.assertFalse(reset_mid["force_payment_503"])

            with self.assertRaises(urllib.error.HTTPError) as ctx:
                request_json(
                    "POST",
                    f"{REST}/orders/{order_id}/pay",
                    {"method": "card", "card_last4": "0000"},
                )
            self.assertEqual(ctx.exception.code, 402)
            ctx.exception.close()

            pay_status, _, paid = request_json(
                "POST",
                f"{REST}/orders/{order_id}/pay",
                {"method": "card", "card_last4": "4242"},
            )
            self.assertEqual(pay_status, 200)
            self.assertEqual(paid["status"], "paid")
            self.assertGreaterEqual(len(paid["payments"]), 2)

            with self.assertRaises(urllib.error.HTTPError) as bad_tr_ctx:
                request_json("POST", f"{REST}/orders/{order_id}/deliver", {})
            self.assertEqual(bad_tr_ctx.exception.code, 400)
            bad_tr_ctx.exception.close()

            ship_status, _, shipped = request_json(
                "POST", f"{REST}/orders/{order_id}/ship", {}
            )
            self.assertEqual(ship_status, 200)
            self.assertEqual(shipped["status"], "shipped")

            deliv_status, _, delivered = request_json(
                "POST", f"{REST}/orders/{order_id}/deliver", {}
            )
            self.assertEqual(deliv_status, 200)
            self.assertEqual(delivered["status"], "delivered")
        finally:
            _, _, reset_after = request_json("POST", REST + "/chaos/reset", {})
            self.assertFalse(reset_after["force_payment_503"])


if __name__ == "__main__":
    unittest.main()
