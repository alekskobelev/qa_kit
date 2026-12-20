import json
import os
import time
import urllib.error
import urllib.request

METABASE_URL = os.getenv("METABASE_URL", "http://metabase:3000").rstrip("/")
ADMIN_EMAIL = os.getenv("METABASE_ADMIN_EMAIL", "qa-admin@qa-kit.local")
ADMIN_PASSWORD = os.getenv("METABASE_ADMIN_PASSWORD", "QaKitAdmin2026!")
ADMIN_FIRST_NAME = os.getenv("METABASE_ADMIN_FIRST_NAME", "QA")
ADMIN_LAST_NAME = os.getenv("METABASE_ADMIN_LAST_NAME", "Admin")
SITE_NAME = os.getenv("METABASE_SITE_NAME", "QA Kit BI")
SITE_LOCALE = os.getenv("METABASE_SITE_LOCALE", "ru")

DB_DISPLAY_NAME = os.getenv("METABASE_DB_NAME", "QA Kit PostgreSQL")
DB_HOST = os.getenv("METABASE_DB_HOST", "postgres")
DB_PORT = int(os.getenv("METABASE_DB_PORT", "5432"))
DB_NAME = os.getenv("POSTGRES_DB", "qa_kit")
DB_USER = os.getenv("METABASE_DB_USER", "metabase_reader")
DB_PASSWORD = os.getenv("METABASE_DB_PASSWORD", "metabase_readonly")


def req(
    method: str,
    path: str,
    body: dict | None = None,
    session_id: str | None = None,
    timeout: int = 30,
) -> tuple[int, dict | list]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers: dict[str, str] = {}
    if data is not None:
        headers["Content-Type"] = "application/json"
    if session_id:
        headers["X-Metabase-Session"] = session_id
    request = urllib.request.Request(
        METABASE_URL + path,
        data=data,
        headers=headers,
        method=method,
    )
    with urllib.request.urlopen(request, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8")
        return resp.status, json.loads(raw) if raw else {}


def wait_for_metabase() -> None:
    for attempt in range(90):
        try:
            status, payload = req("GET", "/api/health", timeout=5)
            if status == 200 and isinstance(payload, dict) and payload.get("status") == "ok":
                print("Metabase healthcheck is ok.")
                return
        except Exception as exc:
            if attempt % 6 == 0:
                print(f"Waiting for Metabase ({attempt + 1}/90): {exc}")
        time.sleep(2)
    raise RuntimeError("Metabase did not become ready in time")


def build_database_payload() -> dict:
    return {
        "engine": "postgres",
        "name": DB_DISPLAY_NAME,
        "details": {
            "host": DB_HOST,
            "port": DB_PORT,
            "dbname": DB_NAME,
            "user": DB_USER,
            "password": DB_PASSWORD,
            "ssl": False,
        },
        "auto_run_queries": True,
        "is_full_sync": True,
        "schedules": {},
    }


def list_databases(session_id: str) -> list[dict]:
    _, payload = req("GET", "/api/database", session_id=session_id)
    if isinstance(payload, dict) and isinstance(payload.get("data"), list):
        return payload["data"]
    if isinstance(payload, list):
        return payload
    return []


def ensure_database(session_id: str) -> int:
    dbs = list_databases(session_id)
    target = next(
        (
            db
            for db in dbs
            if db.get("engine") == "postgres"
            and (
                db.get("name") == DB_DISPLAY_NAME
                or (
                    isinstance(db.get("details"), dict)
                    and db["details"].get("host") == DB_HOST
                    and db["details"].get("dbname") == DB_NAME
                )
            )
        ),
        None,
    )
    if target is None:
        print(f"Adding PostgreSQL database '{DB_DISPLAY_NAME}' ({DB_HOST}:{DB_PORT}/{DB_NAME})...")
        _, created = req("POST", "/api/database", build_database_payload(), session_id=session_id)
        if not isinstance(created, dict) or "id" not in created:
            raise RuntimeError(f"Unexpected response while creating database: {created}")
        db_id = int(created["id"])
        print(f"Created Metabase database id={db_id}.")
    else:
        db_id = int(target["id"])
        print(f"PostgreSQL database '{target.get('name')}' already configured (id={db_id}).")

    req("POST", f"/api/database/{db_id}/sync_schema", session_id=session_id)
    print(f"Triggered schema sync for database id={db_id}.")
    return db_id


def ensure_settings(session_id: str) -> None:
    desired = {
        "site-name": SITE_NAME,
        "site-locale": SITE_LOCALE,
        "anon-tracking-enabled": False,
    }
    for key, value in desired.items():
        try:
            req("PUT", f"/api/setting/{key}", {"value": value}, session_id=session_id)
        except urllib.error.HTTPError as exc:
            print(f"Warning: could not update setting '{key}' (HTTP {exc.code}).")


def main() -> None:
    wait_for_metabase()
    _, props = req("GET", "/api/session/properties")
    if not isinstance(props, dict):
        raise RuntimeError("Unexpected /api/session/properties response")

    has_setup = bool(props.get("has-user-setup"))
    setup_token = props.get("setup-token")
    session_id: str | None = None

    if not has_setup:
        if not setup_token:
            raise RuntimeError("Metabase reports has-user-setup=false but no setup-token was provided")
        print(f"Running initial Metabase setup for '{ADMIN_EMAIL}'...")
        setup_payload = {
            "token": setup_token,
            "user": {
                "first_name": ADMIN_FIRST_NAME,
                "last_name": ADMIN_LAST_NAME,
                "email": ADMIN_EMAIL,
                "password": ADMIN_PASSWORD,
                "password_confirm": ADMIN_PASSWORD,
                "site_name": SITE_NAME,
            },
            "database": build_database_payload(),
            "prefs": {
                "site_name": SITE_NAME,
                "site_locale": SITE_LOCALE,
                "allow_tracking": False,
            },
        }
        try:
            _, setup_resp = req("POST", "/api/setup", setup_payload, timeout=60)
            if isinstance(setup_resp, dict):
                session_id = setup_resp.get("id")
            print("Initial Metabase setup completed.")
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"POST /api/setup failed (HTTP {exc.code}): {err_body}") from exc
    else:
        print("Metabase initial setup already completed; verifying configuration...")

    if not session_id:
        try:
            _, login_resp = req(
                "POST",
                "/api/session",
                {"username": ADMIN_EMAIL, "password": ADMIN_PASSWORD},
            )
            if isinstance(login_resp, dict):
                session_id = login_resp.get("id")
        except urllib.error.HTTPError as exc:
            if exc.code == 401:
                print(
                    "Note: Metabase is already configured with custom admin credentials "
                    f"(cannot log in as '{ADMIN_EMAIL}' with configured password). Skipping further changes."
                )
                return
            raise

    if not session_id:
        raise RuntimeError("Failed to obtain Metabase session id")

    ensure_settings(session_id)
    ensure_database(session_id)
    print("Metabase initialization finished successfully.")


if __name__ == "__main__":
    main()
