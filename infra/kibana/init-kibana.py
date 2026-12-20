import json
import os
import time
import urllib.error
import urllib.request

KIBANA_URL = os.getenv("KIBANA_URL", "http://kibana:5601").rstrip("/")
ELASTICSEARCH_URL = os.getenv("ELASTICSEARCH_URL", "http://elasticsearch:9200").rstrip("/")


def req(method: str, path: str, body: dict | None = None, base_url: str = KIBANA_URL) -> tuple[int, dict]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"kbn-xsrf": "true"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(
        base_url + path, data=data, headers=headers, method=method
    )
    with urllib.request.urlopen(request, timeout=10) as resp:
        raw = resp.read().decode("utf-8")
        return resp.status, json.loads(raw) if raw else {}


def configure_elasticsearch() -> None:
    ilm_policy = {
        "policy": {
            "phases": {
                "hot": {
                    "min_age": "0ms",
                    "actions": {
                        "rollover": {
                            "max_size": "5gb",
                            "max_age": "1d",
                        }
                    },
                },
                "delete": {
                    "min_age": "7d",
                    "actions": {
                        "delete": {},
                    },
                },
            }
        }
    }
    req("PUT", "/_ilm/policy/filebeat", ilm_policy, base_url=ELASTICSEARCH_URL)
    try:
        req(
            "PUT",
            "/filebeat-*/_settings",
            {"index": {"number_of_replicas": 0}},
            base_url=ELASTICSEARCH_URL,
        )
    except urllib.error.HTTPError as exc:
        if exc.code != 404:
            raise
    print("Elasticsearch Filebeat ILM policy (7d) and single-node replica settings configured.")


def wait_for_kibana() -> None:
    for attempt in range(60):
        try:
            status, payload = req("GET", "/api/status")
            overall = payload.get("status", {}).get("overall", {}).get("state")
            if status == 200 and overall in ("green", "yellow"):
                print(f"Kibana ready (state={overall})")
                return
        except Exception as exc:
            if attempt % 6 == 0:
                print(f"Waiting for Kibana ({attempt + 1}/60): {exc}")
        time.sleep(3)
    raise RuntimeError("Kibana did not become ready in time")


def main() -> None:
    wait_for_kibana()
    configure_elasticsearch()

    req(
        "POST",
        "/api/saved_objects/index-pattern/qa-kit-filebeat?overwrite=true",
        {
            "attributes": {
                "title": "filebeat-*",
                "timeFieldName": "@timestamp",
            }
        },
    )
    req(
        "POST",
        "/api/kibana/settings/defaultIndex",
        {"value": "qa-kit-filebeat"},
    )

    searches = [
        (
            "qa-kit-all-logs",
            "QA Kit — Все логи контейнеров",
            "",
        ),
        (
            "qa-kit-error-logs",
            "QA Kit — Ошибки и исключения",
            "ERROR OR Exception OR Traceback OR error",
        ),
    ]
    for obj_id, title, query_str in searches:
        search_source = {
            "indexRefName": "kibanaSavedObjectMeta.searchSourceJSON.index",
            "query": {"query": query_str, "language": "kuery"},
            "filter": [],
        }
        req(
            "POST",
            f"/api/saved_objects/search/{obj_id}?overwrite=true",
            {
                "attributes": {
                    "title": title,
                    "columns": ["container.name", "message"],
                    "sort": [["@timestamp", "desc"]],
                    "kibanaSavedObjectMeta": {
                        "searchSourceJSON": json.dumps(search_source)
                    },
                },
                "references": [
                    {
                        "name": "kibanaSavedObjectMeta.searchSourceJSON.index",
                        "type": "index-pattern",
                        "id": "qa-kit-filebeat",
                    }
                ],
            },
        )
    print("Kibana index pattern and saved searches configured.")


if __name__ == "__main__":
    main()
