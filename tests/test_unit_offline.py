import ast
import gzip
import importlib.util
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import threading
import types
import unittest
from unittest.mock import patch
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET

try:
    import yaml  # type: ignore
except ImportError:
    yaml = None

ROOT = Path(__file__).resolve().parent.parent


def _validate_yaml_text(text: str, path_label: str) -> None:
    if yaml is not None:
        loaded = yaml.safe_load(text)
        if not isinstance(loaded, dict):
            raise AssertionError(f"{path_label} must parse to a YAML mapping")
        return

    stack: list[str] = []
    pairs = {"[": "]", "{": "}"}
    closers = {"]": "[", "}": "{"}
    for lineno, raw_line in enumerate(text.splitlines(), start=1):
        if "\t" in raw_line:
            raise AssertionError(f"Tab character in YAML {path_label}:{lineno}")
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        in_quote: str | None = None
        escaped = False
        for idx, ch in enumerate(raw_line):
            if escaped:
                escaped = False
                continue
            if in_quote == '"' and ch == "\\":
                escaped = True
                continue
            if ch in ('"', "'"):
                if in_quote is None:
                    in_quote = ch
                elif in_quote == ch:
                    in_quote = None
                continue
            if in_quote is not None:
                continue
            if ch == "#" and (idx == 0 or raw_line[idx - 1].isspace()):
                break
            if ch in pairs:
                stack.append(ch)
            elif ch in closers:
                if not stack or stack[-1] != closers[ch]:
                    raise AssertionError(
                        f"Unbalanced '{ch}' in YAML {path_label}:{lineno}"
                    )
                stack.pop()
        if in_quote is not None:
            raise AssertionError(
                f"Unclosed {in_quote} quote in YAML {path_label}:{lineno}"
            )
    if stack:
        raise AssertionError(f"Unclosed brackets {stack} in YAML {path_label}")


def _extract_compose_services(compose_text: str) -> set[str]:
    if yaml is not None:
        data = yaml.safe_load(compose_text)
        return set((data.get("services") or {}).keys())

    services: set[str] = set()
    in_services = False
    for raw_line in compose_text.splitlines():
        if re.match(r"^[A-Za-z0-9_-]+:\s*(#.*)?$", raw_line):
            in_services = raw_line.startswith("services:")
            continue
        if in_services:
            match = re.match(r"^  ([A-Za-z0-9_-]+):\s*(#.*)?$", raw_line)
            if match:
                services.add(match.group(1))
    return services


def _extract_prometheus_target_hosts(prom_text: str) -> set[str]:
    if yaml is not None:
        data = yaml.safe_load(prom_text)
        hosts: set[str] = set()
        for scrape in data.get("scrape_configs") or []:
            for sc in scrape.get("static_configs") or []:
                for target in sc.get("targets") or []:
                    hosts.add(str(target).split(":", 1)[0])
        return hosts

    hosts: set[str] = set()
    for match in re.finditer(r'targets:\s*\[([^\]]+)\]', prom_text):
        for item in match.group(1).split(","):
            cleaned = item.strip().strip('"').strip("'")
            if cleaned:
                hosts.add(cleaned.split(":", 1)[0])
    return hosts


class OfflineProjectTests(unittest.TestCase):
    def test_all_python_files_syntax(self):
        py_files = [
            path
            for path in ROOT.rglob("*.py")
            if ".venv" not in path.parts and "__pycache__" not in path.parts
        ]
        self.assertGreater(len(py_files), 15)
        for path in py_files:
            source = path.read_text(encoding="utf-8")
            try:
                ast.parse(source, filename=str(path))
            except SyntaxError as exc:
                self.fail(f"Syntax error in {path}: {exc}")

    def test_all_json_configs_valid(self):
        json_files = [
            ROOT / "services/api-rest/openapi.json",
            ROOT / "infra/jaeger/sampling.json",
            ROOT / "infra/filebeat/ilm-policy.json",
            ROOT / "infra/grafana/dashboards/qa-kit-overview.json",
            *sorted((ROOT / "services/mock-service/mappings").glob("*.json")),
        ]
        for path in json_files:
            with self.subTest(path=str(path.relative_to(ROOT))):
                data = json.loads(path.read_text(encoding="utf-8"))
                self.assertIsInstance(data, dict)

    def test_all_yaml_configs_valid_and_prometheus_targets_match_compose(self):
        yaml_files = [
            ROOT / "docker-compose.yml",
            ROOT / ".github/workflows/ci.yml",
            ROOT / "infra/prometheus/prometheus.yml",
            ROOT / "infra/prometheus/alert_rules.yml",
            ROOT / "infra/filebeat/filebeat.yml",
            ROOT / "infra/kibana/kibana.yml",
            ROOT / "infra/elasticsearch/elasticsearch.yml",
        ]
        for path in yaml_files:
            with self.subTest(path=str(path.relative_to(ROOT))):
                self.assertTrue(path.is_file(), f"Missing YAML file {path}")
                _validate_yaml_text(
                    path.read_text(encoding="utf-8"), str(path.relative_to(ROOT))
                )

        compose_services = _extract_compose_services(
            (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
        )
        prom_text = (ROOT / "infra/prometheus/prometheus.yml").read_text(
            encoding="utf-8"
        )
        prom_hosts = _extract_prometheus_target_hosts(prom_text)
        self.assertGreaterEqual(len(prom_hosts), 6)
        for host in prom_hosts:
            self.assertIn(
                host,
                compose_services,
                f"Prometheus target host '{host}' not found in docker-compose.yml services",
            )
        self.assertIn("alert_rules.yml", prom_text)

    def test_jaeger_sampling_covers_core_services(self):
        sampling = json.loads(
            (ROOT / "infra/jaeger/sampling.json").read_text(encoding="utf-8")
        )
        services = {
            item.get("service") for item in sampling.get("service_strategies", [])
        }
        for name in (
            "api-rest",
            "graphql-api",
            "grpc-service",
            "soap-service",
            "websocket-service",
            "worker-kafka",
        ):
            self.assertIn(name, services)

    def test_mock_mappings_structure(self):
        mappings = sorted((ROOT / "services/mock-service/mappings").glob("*.json"))
        self.assertGreaterEqual(len(mappings), 6)
        for path in mappings:
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertIn("request", data, f"Missing request in {path.name}")
            self.assertIn("response", data, f"Missing response in {path.name}")
            self.assertIn("status", data["response"], f"Missing status in {path.name}")

    def test_gateway_configured(self):
        dockerfile = ROOT / "services/gateway/Dockerfile"
        nginx_conf = ROOT / "services/gateway/config/nginx.conf"
        self.assertGreater(dockerfile.stat().st_size, 0)
        conf_text = nginx_conf.read_text(encoding="utf-8")
        for route in (
            "/health",
            "/nginx_status",
            "/api/",
            "/api/ws/orders",
            "/graphql",
            "/ws",
            "/ws-api/",
            "/soap",
            "/mock/",
            "/jmeter/",
            "/grpcui/",
            "/playground/",
            "proxy_read_timeout 3600s",
            "traceparent",
        ):
            self.assertIn(route, conf_text)

        compose_services = _extract_compose_services(
            (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
        )
        upstream_hosts = set(re.findall(r"http://([a-z0-9-]+):\d+", conf_text))
        self.assertGreaterEqual(len(upstream_hosts), 8)
        for host in upstream_hosts:
            self.assertIn(
                host,
                compose_services,
                f"Gateway upstream '{host}' not found in docker-compose.yml",
            )

    def test_portal_local_links_resolve_to_real_files(self):
        portal_root = ROOT / "frontends/portal/public"
        expected_images = (
            "hero-lab.jpg",
            "trainer-store.jpg",
            "quest-detective.jpg",
            "cat-electronics.jpg",
            "cat-books.jpg",
            "cat-clothes.jpg",
            "cat-sport.jpg",
            "cat-home.jpg",
        )
        for img_name in expected_images:
            img_path = portal_root / "assets/img" / img_name
            self.assertTrue(img_path.is_file(), f"Missing portal image {img_path}")
            self.assertGreater(img_path.stat().st_size, 0)

        mount_map = [
            ("/docs/", ROOT / "docs"),
            ("/proto/grpc/", ROOT / "services/grpc-service/proto"),
            ("/jmeter/plans/", ROOT / "services/jmeter/plans"),
        ]
        for page in (portal_root / "index.html", portal_root / "trainer.html"):
            raw = page.read_text(encoding="utf-8")
            # Keep <script src="..."> tags while stripping inline JS bodies.
            html_only = re.sub(
                r"(?is)(<script\b[^>]*>).*?(</script>)", r"\1\2", raw
            )
            links = set(
                re.findall(r"""(?:href|src)=["'](/[^"'?#]+)""", html_only)
            )
            links.update(
                re.findall(r"""["'`](/assets/img/[^"'`?#]+)["'`]""", raw)
            )
            self.assertIn("/assets/common.css", links)
            self.assertIn("/assets/common.js", links)
            self.assertIn("/favicon.svg", links)
            for link in sorted(links):
                if link == "/":
                    target = portal_root / "index.html"
                elif link == "/frontends/README.md":
                    target = ROOT / "frontends/README.md"
                else:
                    matched = None
                    for prefix, base_dir in mount_map:
                        if link.startswith(prefix):
                            matched = base_dir / link[len(prefix) :]
                            break
                    target = matched or (portal_root / link.lstrip("/"))
                with self.subTest(page=page.name, link=link):
                    self.assertTrue(
                        target.is_file(),
                        f"Broken local link '{link}' in {page.name}: expected {target}",
                    )

    def test_infra_directories_have_real_configs(self):
        expected = [
            ROOT / "infra/elasticsearch/elasticsearch.yml",
            ROOT / "infra/kibana/kibana.yml",
            ROOT / "infra/kibana/init-kibana.py",
            ROOT / "infra/redis/redis.conf",
            ROOT / "infra/kafka/init-topics.sh",
            ROOT / "infra/jaeger/sampling.json",
            ROOT / "infra/prometheus/prometheus.yml",
            ROOT / "infra/prometheus/alert_rules.yml",
            ROOT / "infra/filebeat/filebeat.yml",
            ROOT / "infra/filebeat/ilm-policy.json",
        ]
        for path in expected:
            self.assertTrue(path.is_file(), f"Missing config file {path}")
            self.assertGreater(path.stat().st_size, 0)
        self.assertFalse((ROOT / "inf").exists(), "Unused root file 'inf' should be removed")

    def test_jmeter_configured_and_plans_valid_xml(self):
        self.assertTrue((ROOT / "services/jmeter/Dockerfile").is_file())
        self.assertTrue((ROOT / "services/jmeter/app/server.py").is_file())
        self.assertTrue((ROOT / "docs/guides/jmeter.md").is_file())
        self.assertTrue((ROOT / "docs/guides/jmeter.html").is_file())
        plans = sorted((ROOT / "services/jmeter/plans").glob("*.jmx"))
        self.assertGreaterEqual(len(plans), 2)
        for plan in plans:
            root = ET.fromstring(plan.read_text(encoding="utf-8"))
            self.assertEqual(root.tag, "jmeterTestPlan")

    def test_grafana_dashboard_has_error_panels_and_period_filter(self):
        dash = json.loads(
            (ROOT / "infra/grafana/dashboards/qa-kit-overview.json").read_text(
                encoding="utf-8"
            )
        )
        var_names = [v["name"] for v in dash.get("templating", {}).get("list", [])]
        self.assertIn("period", var_names)
        self.assertIn("service", var_names)
        titles = [p["title"] for p in dash.get("panels", [])]
        self.assertTrue(any("400" in t or "4xx" in t for t in titles))
        self.assertTrue(any("500" in t or "5xx" in t for t in titles))

    def test_docs_are_in_russian(self):
        for name in ("playground.md", "soap.md", "gateway-mock.md", "jmeter.md"):
            text = (ROOT / "docs/guides" / name).read_text(encoding="utf-8")
            self.assertRegex(text, r"[А-Яа-яЁё]{4,}", f"{name} should be in Russian")

    def test_portal_links_and_ports(self):
        portal_html = (ROOT / "frontends/portal/public/index.html").read_text(
            encoding="utf-8"
        )
        self.assertNotIn("localhost:9100/metrics", portal_html)
        self.assertIn("localhost:9101/metrics", portal_html)
        self.assertIn("localhost:8087", portal_html)
        self.assertIn("localhost:8085", portal_html)
        self.assertIn("localhost:8086", portal_html)
        self.assertIn("localhost:8089", portal_html)
        self.assertIn("localhost:9999", portal_html)
        self.assertIn("localhost:16686", portal_html)
        self.assertIn("интерактивный магазин", portal_html)
        self.assertIn("/trainer.html", portal_html)

        trainer_html = (ROOT / "frontends/portal/public/trainer.html").read_text(
            encoding="utf-8"
        )
        self.assertIn("Тренажёр заказов", trainer_html)
        self.assertIn("arch-svg", trainer_html)
        self.assertIn("fsm-svg", trainer_html)
        self.assertIn("latency-sparkline", trainer_html)
        self.assertNotIn("оффлайн", portal_html)
        self.assertNotIn("экспорта cURL", portal_html)
        self.assertIn("5</span>", portal_html)

    def test_portal_nginx_and_audit_regressions(self):
        portal_nginx = (ROOT / "frontends/portal/nginx.conf").read_text(encoding="utf-8")
        for token in (
            "server_tokens off;",
            "gzip on;",
            "X-Content-Type-Options",
            "X-Frame-Options",
            "Referrer-Policy",
            "Cache-Control",
        ):
            self.assertIn(token, portal_nginx)

        gw_nginx = (ROOT / "services/gateway/config/nginx.conf").read_text(encoding="utf-8")
        self.assertIn("gzip on;", gw_nginx)
        self.assertIn("/graphql-health", gw_nginx)
        self.assertIn("X-Forwarded-Prefix", gw_nginx)
        self.assertIn("allow ::1;", gw_nginx)

        common_js = (ROOT / "frontends/portal/public/assets/common.js").read_text(encoding="utf-8")
        self.assertIn("isGatewayOrigin", common_js)
        self.assertIn("redisOk", common_js)
        self.assertIn("pulse-warn", common_js)
        self.assertIn("options.timeoutMs ?? 15000", common_js)

        playground = (ROOT / "frontends/playground/index.html").read_text(encoding="utf-8")
        self.assertIn('href="./favicon.svg"', playground)
        self.assertIn('rawPath.replace(/^\\/+/, "")', playground)

        docs_readme = (ROOT / "docs/README.md").read_text(encoding="utf-8")
        self.assertNotIn("<details>", docs_readme)
        self.assertNotIn("<code>", docs_readme)

        # Verify internal #anchor links resolve to real id attributes on each portal page.
        for page_name in ("index.html", "trainer.html"):
            raw = (ROOT / "frontends/portal/public" / page_name).read_text(encoding="utf-8")
            html_only = re.sub(r"(?is)<script\b[^>]*>.*?</script>", "", raw)
            ids = set(re.findall(r'\bid=["\']([^"\']+)["\']', html_only))
            hash_refs = set(re.findall(r'\bhref=["\']#([^"\']+)["\']', html_only))
            for ref in sorted(hash_refs):
                with self.subTest(page=page_name, anchor=ref):
                    self.assertIn(ref, ids, f"Broken anchor '#{ref}' in {page_name}")

    def test_compose_services_and_sentry_profile(self):
        compose_text = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
        for service in (
            "postgres:",
            "redis:",
            "redis-commander:",
            "kafka:",
            "kafka-init:",
            "jaeger:",
            "api-rest:",
            "worker-kafka:",
            "grpc-service:",
            "soap-service:",
            "mock-service:",
            "jmeter:",
            "sentry:",
            "graphql-api:",
            "websocket-service:",
            "gateway:",
            "elasticsearch:",
            "kibana:",
            "kibana-init:",
            "prometheus:",
            "grafana:",
        ):
            self.assertIn(service, compose_text)

        sentry_block = re.search(
            r"(?ms)^  sentry:\n.*?(?=^  \S|\Z)", compose_text
        )
        self.assertIsNotNone(sentry_block)
        self.assertIn("./services/sentry-mock", sentry_block.group(0))
        self.assertIn("9999:9999", sentry_block.group(0))
        self.assertNotIn("postgres16-migration", compose_text)
        self.assertNotIn("pg16-migration", compose_text)
        self.assertNotIn("getsentry/sentry", compose_text)
        self.assertTrue((ROOT / "services/sentry-mock/app/server.py").is_file())


def _load_module(name: str, file_path: Path):
    spec = importlib.util.spec_from_file_location(name, str(file_path))
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class RuntimeServiceUnitTests(unittest.TestCase):
    def test_allowed_transitions_lifecycle(self):
        fake_redis = types.ModuleType("redis")
        fake_redis.Redis = object
        with patch.dict(sys.modules, {"redis": fake_redis}):
            lifecycle = _load_module(
                "qa_common_lifecycle_test", ROOT / "services/common/lifecycle.py"
            )
        self.assertEqual(lifecycle.ALLOWED_TRANSITIONS["created"], {"paid", "cancelled"})
        self.assertEqual(lifecycle.ALLOWED_TRANSITIONS["paid"], {"shipped", "cancelled"})
        self.assertEqual(lifecycle.ALLOWED_TRANSITIONS["shipped"], {"delivered"})
        self.assertEqual(lifecycle.ALLOWED_TRANSITIONS["delivered"], set())
        self.assertEqual(lifecycle.ALLOWED_TRANSITIONS["cancelled"], set())

    def test_is_risk_rejected_variants(self):
        otel = types.ModuleType("opentelemetry")
        otel_trace = types.ModuleType("opentelemetry.trace")
        otel_trace.SpanKind = types.SimpleNamespace(CLIENT="client")
        otel_trace.Status = lambda *a, **kw: None
        otel_trace.StatusCode = types.SimpleNamespace(ERROR="error")
        otel.trace = otel_trace

        common_pkg = types.ModuleType("common")
        common_tracing = types.ModuleType("common.tracing")
        common_tracing.get_tracer = lambda *a, **kw: types.SimpleNamespace(
            start_as_current_span=lambda *a, **kw: None
        )
        common_tracing.inject_traceparent = lambda *a, **kw: None
        common_pkg.tracing = common_tracing

        with patch.dict(
            sys.modules,
            {
                "opentelemetry": otel,
                "opentelemetry.trace": otel_trace,
                "common": common_pkg,
                "common.tracing": common_tracing,
            },
        ):
            mock_client = _load_module(
                "qa_api_mock_client_test", ROOT / "services/api-rest/app/mock_client.py"
            )

        self.assertIsNone(
            mock_client._is_risk_rejected(200, {"risk_level": "low", "approved": True})
        )
        self.assertIsNotNone(
            mock_client._is_risk_rejected(200, {"risk_level": "high", "approved": False})
        )
        self.assertEqual(
            mock_client._is_risk_rejected(200, {"allowed": False, "reason": "blocked"}),
            "blocked",
        )
        self.assertEqual(
            mock_client._is_risk_rejected(403, {"error": "forbidden"}),
            "forbidden",
        )

    def test_normalize_pagination_bounds(self):
        fastapi_mod = types.ModuleType("fastapi")
        fastapi_mod.Response = object
        with patch.dict(sys.modules, {"fastapi": fastapi_mod}):
            pagination = _load_module(
                "qa_api_pagination_test", ROOT / "services/api-rest/app/pagination.py"
            )
        self.assertEqual(pagination.normalize_pagination(0, 0), (1, 100))
        self.assertEqual(pagination.normalize_pagination(3, 9999), (3, 500))
        self.assertEqual(pagination.normalize_pagination(2, 200), (2, 200))

    def test_jmeter_samplers_ssrf_and_xxe(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            env_patch = {
                "JMETER_PLANS_DIR": str(ROOT / "services/jmeter/plans"),
                "JMETER_DATA_DIR": tmpdir,
            }
            with patch.dict(os.environ, env_patch):
                jmeter = _load_module(
                    "qa_jmeter_server_test", ROOT / "services/jmeter/app/server.py"
                )

                top_headers, samplers = jmeter._extract_samplers_from_jmx(
                    ROOT / "services/jmeter/plans/qa-kit-rest-load.jmx"
                )
                self.assertIsInstance(top_headers, dict)
                self.assertGreaterEqual(len(samplers), 1)

                self.assertEqual(
                    jmeter._build_safe_sampler_url("http://api-rest:8000", "/health"),
                    "http://api-rest:8000/health",
                )
                for bad_path in ("/@evil.com/steal", "//evil.com/", "http://evil.com/", "/a\\b"):
                    with self.assertRaises(ValueError):
                        jmeter._build_safe_sampler_url("http://api-rest:8000", bad_path)
                with self.assertRaises(ValueError):
                    jmeter._validate_plan_samplers(
                        [{"path": "/@evil.com"}],
                        {"protocol": "http", "host": "api-rest", "port": 8000},
                    )

                srv = jmeter.ThreadingHTTPServer(("127.0.0.1", 0), jmeter.JMeterHandler)
                port = srv.server_address[1]
                thread = threading.Thread(target=srv.serve_forever, daemon=True)
                thread.start()
                try:
                    xxe_payload = json.dumps(
                        {
                            "filename": "xxe-test.jmx",
                            "content": '<?xml version="1.0"?><!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><jmeterTestPlan/>',
                        }
                    ).encode("utf-8")
                    req = urllib.request.Request(
                        f"http://127.0.0.1:{port}/api/upload",
                        data=xxe_payload,
                        headers={"Content-Type": "application/json"},
                        method="POST",
                    )
                    with self.assertRaises(urllib.error.HTTPError) as ctx:
                        urllib.request.urlopen(req, timeout=5)
                    self.assertEqual(ctx.exception.code, 400)
                    ctx.exception.close()

                    builtin_payload = json.dumps(
                        {
                            "filename": "qa-kit-rest-load.jmx",
                            "content": "<jmeterTestPlan/>",
                        }
                    ).encode("utf-8")
                    req2 = urllib.request.Request(
                        f"http://127.0.0.1:{port}/api/upload",
                        data=builtin_payload,
                        headers={"Content-Type": "application/json"},
                        method="POST",
                    )
                    with self.assertRaises(urllib.error.HTTPError) as ctx2:
                        urllib.request.urlopen(req2, timeout=5)
                    self.assertEqual(ctx2.exception.code, 403)
                    ctx2.exception.close()
                finally:
                    srv.shutdown()
                    srv.server_close()

    def test_sentry_mock_envelope_bytes_and_gzip_bomb(self):
        with patch.dict(os.environ, {"SENTRY_STORE_PATH": ""}):
            sentry_srv = _load_module(
                "qa_sentry_server_test", ROOT / "services/sentry-mock/app/server.py"
            )

        ev_body = json.dumps(
            {
                "event_id": "abc123",
                "level": "error",
                "message": "Ошибка заказа №42",
                "server_name": "api-rest",
            },
            ensure_ascii=False,
        ).encode("utf-8")
        item_hdr = json.dumps({"type": "event", "length": len(ev_body)}).encode("utf-8")
        tx_body = json.dumps({"transaction": "POST /orders"}).encode("utf-8")
        tx_hdr = json.dumps({"type": "transaction", "length": len(tx_body)}).encode("utf-8")
        envelope = b"\n".join([b'{"event_id":"abc123"}', item_hdr, ev_body, tx_hdr, tx_body])

        parsed = sentry_srv._parse_envelope(envelope, "1")
        self.assertEqual(len(parsed), 2)
        self.assertEqual(parsed[0]["message"], "Ошибка заказа №42")
        self.assertEqual(parsed[0]["item_type"], "event")
        self.assertEqual(parsed[1]["item_type"], "transaction")

        bomb = gzip.compress(b"A" * 4096)
        with self.assertRaises(sentry_srv.PayloadTooLargeError):
            sentry_srv._decompress_body(bomb, "gzip", max_bytes=1024)


if __name__ == "__main__":
    unittest.main()
