import json
import subprocess
import unittest
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET


REST = "http://localhost:8000"
GRAPHQL = "http://localhost:8001/graphql"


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


class ProjectSmokeTests(unittest.TestCase):
    def test_compose_configuration(self):
        result = subprocess.run(
            ["docker", "compose", "config", "--quiet"],
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_kafka_host_listener_is_advertised(self):
        result = subprocess.run(
            ["docker", "compose", "config", "--format", "json"],
            check=False,
            capture_output=True,
            text=True,
        )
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

    def test_rest_pagination_headers(self):
        status, headers, body = request_json(
            "GET", REST + "/orders?page=1&per_page=1"
        )
        self.assertEqual(status, 200)
        self.assertIsInstance(body, list)
        header_names = {name.lower(): value for name, value in headers.items()}
        self.assertIn("x-total-count", header_names)
        self.assertIn("x-total-pages", header_names)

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

    def test_websocket_service_health(self):
        status, _, body = request_json("GET", "http://localhost:8002/health")
        self.assertEqual(status, 200)
        self.assertEqual(body["status"], "ok")

    def test_soap_wsdl(self):
        with urllib.request.urlopen("http://localhost:8082/?wsdl", timeout=10) as response:
            self.assertEqual(response.status, 200)
            wsdl = ET.fromstring(response.read())
        self.assertEqual(
            wsdl.tag,
            "{http://schemas.xmlsoap.org/wsdl/}definitions",
        )


if __name__ == "__main__":
    unittest.main()
