from collections import deque
from datetime import datetime, timezone
import gzip
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import logging
import os
from pathlib import Path
import threading
from typing import Optional, Union
from urllib.parse import urlparse
import uuid
import zlib

logger = logging.getLogger(__name__)

PORT = int(os.getenv("PORT", "9999"))
MAX_EVENTS = int(os.getenv("SENTRY_MAX_EVENTS", "200"))
MAX_BODY_BYTES = int(os.getenv("SENTRY_MAX_BODY_BYTES", str(1024 * 1024)))
STORE_PATH = os.getenv("SENTRY_STORE_PATH", "").strip()

_lock = threading.Lock()
_events: deque[dict] = deque(maxlen=MAX_EVENTS)
_store_path: Optional[Path] = None


def _init_store(store_path: Optional[str] = None) -> Optional[Path]:
    raw_path = (store_path if store_path is not None else STORE_PATH).strip()
    if not raw_path:
        return None
    candidate = Path(raw_path).resolve()
    try:
        candidate.parent.mkdir(parents=True, exist_ok=True)
        if candidate.exists():
            lines = candidate.read_text(encoding="utf-8", errors="replace").splitlines()
            loaded: list[dict] = []
            for line in lines[-MAX_EVENTS:]:
                line = line.strip()
                if not line:
                    continue
                try:
                    item = json.loads(line)
                    if isinstance(item, dict):
                        loaded.append(item)
                except Exception:
                    continue
            with _lock:
                _events.clear()
                for item in loaded:
                    _events.appendleft(item)
        else:
            with candidate.open("a", encoding="utf-8"):
                pass
        return candidate
    except OSError as exc:
        logger.warning("Sentry store path '%s' is not writable, falling back to memory-only: %s", candidate, exc)
        return None


def _persist_events(events_to_save: list[dict], path_override: Optional[Path] = None) -> None:
    global _store_path
    target = path_override if path_override is not None else _store_path
    if target is None or not events_to_save:
        return
    try:
        with target.open("a", encoding="utf-8") as fh:
            for ev in events_to_save:
                fh.write(json.dumps(ev, ensure_ascii=False) + "\n")
        # Rotate/trim JSONL when it exceeds 2 * MAX_EVENTS lines.
        lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
        if len(lines) > MAX_EVENTS * 2:
            trimmed = "\n".join(lines[-MAX_EVENTS:]) + "\n"
            tmp = target.with_suffix(target.suffix + ".tmp")
            tmp.write_text(trimmed, encoding="utf-8")
            tmp.replace(target)
    except OSError as exc:
        logger.warning("Failed writing Sentry events to '%s', falling back to memory-only: %s", target, exc)
        if path_override is None:
            _store_path = None


def _clear_store(path_override: Optional[Path] = None) -> None:
    global _store_path
    target = path_override if path_override is not None else _store_path
    if target is None:
        return
    try:
        target.write_text("", encoding="utf-8")
    except OSError as exc:
        logger.warning("Failed clearing Sentry store '%s': %s", target, exc)
        if path_override is None:
            _store_path = None


def _record_events(parsed: list[dict], path_override: Optional[Path] = None) -> None:
    if not parsed:
        return
    with _lock:
        for ev in parsed:
            _events.appendleft(ev)
        _persist_events(parsed, path_override=path_override)


_store_path = _init_store()


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class PayloadTooLargeError(Exception):
    pass


def _read_bounded_stream(stream, max_bytes: int) -> bytes:
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = stream.read(65536)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise PayloadTooLargeError(f"decompressed payload exceeds {max_bytes} bytes")
        chunks.append(chunk)
    return b"".join(chunks)


def _decompress_body(raw: bytes, encoding: str, max_bytes: int = MAX_BODY_BYTES) -> bytes:
    enc = (encoding or "").lower()
    if "gzip" in enc or raw[:2] == b"\x1f\x8b":
        with gzip.GzipFile(fileobj=io.BytesIO(raw)) as gz:
            return _read_bounded_stream(gz, max_bytes)
    if "deflate" in enc:
        decomp = zlib.decompressobj()
        out = decomp.decompress(raw, max_bytes + 1)
        if len(out) > max_bytes or decomp.unconsumed_tail:
            raise PayloadTooLargeError(f"decompressed payload exceeds {max_bytes} bytes")
        tail = decomp.flush(max_bytes - len(out) + 1)
        if len(out) + len(tail) > max_bytes:
            raise PayloadTooLargeError(f"decompressed payload exceeds {max_bytes} bytes")
        return out + tail
    if len(raw) > max_bytes:
        raise PayloadTooLargeError(f"payload exceeds {max_bytes} bytes")
    return raw


def _extract_event_summary(
    payload: dict, project_id: str, event_kind: str = "event"
) -> dict:
    message = ""
    if isinstance(payload.get("logentry"), dict):
        message = payload["logentry"].get("formatted") or payload["logentry"].get("message") or ""
    if not message and isinstance(payload.get("message"), str):
        message = payload["message"]

    exc_type = ""
    exc_value = ""
    stack_frames = []
    exc_block = payload.get("exception")
    if isinstance(exc_block, dict):
        values = exc_block.get("values") or []
        if values and isinstance(values[0], dict):
            first = values[0]
            exc_type = first.get("type") or ""
            exc_value = first.get("value") or ""
            frames = (first.get("stacktrace") or {}).get("frames") or []
            for f in frames[-8:]:
                stack_frames.append(
                    f"{f.get('filename') or f.get('abs_path')}:{f.get('lineno')} in {f.get('function')}"
                )
    if not message and (exc_type or exc_value):
        message = f"{exc_type}: {exc_value}".strip(": ")
    if not message and event_kind == "transaction":
        tx_name = payload.get("transaction") or "transaction"
        message = f"transaction: {tx_name}"

    tags = payload.get("tags") if isinstance(payload.get("tags"), dict) else {}
    return {
        "event_id": payload.get("event_id") or uuid.uuid4().hex,
        "received_at": _now_iso(),
        "project_id": project_id,
        "item_type": event_kind,
        "level": payload.get("level") or ("error" if exc_type else "info"),
        "logger": payload.get("logger") or "",
        "environment": payload.get("environment") or "local",
        "release": payload.get("release") or "",
        "server_name": payload.get("server_name") or tags.get("server_name") or "unknown",
        "message": message or "(no message)",
        "exception_type": exc_type,
        "stack": stack_frames,
        "tags": tags,
        "extra": payload.get("extra") or {},
    }


def _read_line_bytes(buf: bytes, pos: int) -> tuple[bytes, int]:
    nl = buf.find(b"\n", pos)
    if nl == -1:
        return buf[pos:].rstrip(b"\r"), len(buf)
    return buf[pos:nl].rstrip(b"\r"), nl + 1


def _parse_envelope(raw_data: Union[bytes, str], project_id: str) -> list[dict]:
    buf = raw_data.encode("utf-8") if isinstance(raw_data, str) else raw_data
    if not buf:
        return []
    results: list[dict] = []
    # Skip envelope header line (terminated by \n).
    _, pos = _read_line_bytes(buf, 0)

    while pos < len(buf):
        while pos < len(buf) and buf[pos : pos + 1] in (b"\n", b"\r"):
            pos += 1
        if pos >= len(buf):
            break

        hdr_bytes, pos = _read_line_bytes(buf, pos)
        if not hdr_bytes:
            continue
        try:
            item_hdr = json.loads(hdr_bytes.decode("utf-8", errors="replace"))
        except Exception:
            break
        if not isinstance(item_hdr, dict):
            break

        item_type = item_hdr.get("type")
        item_len = item_hdr.get("length")
        if isinstance(item_len, int) and not isinstance(item_len, bool) and item_len >= 0:
            end = min(len(buf), pos + item_len)
            item_bytes = buf[pos:end]
            pos = end
            if pos < len(buf) and buf[pos : pos + 1] == b"\r":
                pos += 1
            if pos < len(buf) and buf[pos : pos + 1] == b"\n":
                pos += 1
        else:
            item_bytes, pos = _read_line_bytes(buf, pos)

        if item_type in ("event", "transaction"):
            try:
                item_body = json.loads(item_bytes.decode("utf-8", errors="replace"))
            except Exception:
                continue
            if isinstance(item_body, dict):
                results.append(
                    _extract_event_summary(item_body, project_id, event_kind=item_type)
                )
    return results


UI_HTML = """<!doctype html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Локальный трекер ошибок (Sentry) — QA Kit</title>
<style>
  :root { --bg:#f4f6f7; --surface:#fff; --ink:#13222b; --muted:#5a6b75; --line:#d9e1e5; --brand:#102c3b; --accent:#0f766e; --danger:#b91c1c; }
  * { box-sizing:border-box; }
  body { margin:0; font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif; background:var(--bg); color:var(--ink); }
  header { background:var(--brand); color:#fff; padding:14px 24px; display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:12px; }
  .brand { color:#fff; text-decoration:none; font-weight:700; font-size:18px; display:flex; align-items:center; gap:10px; }
  .badge { background:rgba(255,255,255,.16); font-size:12px; padding:3px 8px; border-radius:999px; }
  nav a { color:#d8e7ee; text-decoration:none; margin-left:14px; font-size:14px; }
  nav a:hover { color:#fff; text-decoration:underline; }
  main { max-width:1100px; margin:22px auto; padding:0 20px; display:grid; gap:16px; }
  .card { background:var(--surface); border:1px solid var(--line); border-radius:12px; padding:16px 20px; }
  .toolbar { display:flex; justify-content:space-between; align-items:center; gap:12px; flex-wrap:wrap; }
  code { background:#eef2f4; padding:3px 7px; border-radius:6px; font-size:13px; }
  button { padding:8px 14px; border-radius:8px; border:1px solid var(--line); background:#fff; cursor:pointer; font-weight:600; font-size:13px; }
  .btn-primary { background:var(--accent); color:#fff; border-color:transparent; }
  .btn-danger { background:#fee2e2; color:var(--danger); border-color:#fecaca; }
  .event { border:1px solid var(--line); border-radius:10px; padding:12px 14px; margin-top:10px; background:#fff; }
  .event-head { display:flex; justify-content:space-between; gap:10px; flex-wrap:wrap; font-size:13px; }
  .lvl { padding:2px 8px; border-radius:999px; font-size:11px; font-weight:700; text-transform:uppercase; }
  .lvl-error, .lvl-fatal { background:#fee2e2; color:#991b1b; }
  .lvl-warning { background:#fef3c7; color:#92400e; }
  .lvl-info { background:#e0f2fe; color:#075985; }
  .msg { margin:8px 0 4px; font-weight:650; }
  pre { background:#0f172a; color:#e2e8f0; padding:10px; border-radius:8px; font-size:12px; overflow:auto; margin:8px 0 0; }
</style>
</head>
<body>
<header>
  <a class="brand" href="http://localhost:8090/" title="На главную страницу QA Kit">Локальный трекер ошибок (Sentry) <span class="badge">QA Kit · :9999</span></a>
  <nav>
    <a href="http://localhost:8090/">Портал</a>
    <a href="http://localhost:8091/">Playground</a>
    <a href="http://localhost:3000/">Grafana</a>
    <a href="http://localhost:5601/">Kibana</a>
  </nav>
</header>
<main>
  <section class="card">
    <div class="toolbar">
      <div>
        <strong>DSN для сервисов:</strong> <code>http://qa@sentry:9999/1</code>
        <span style="color:var(--muted); font-size:13px; margin-left:8px;">(с хоста: <code>http://qa@localhost:9999/1</code>)</span>
      </div>
      <div style="display:flex; gap:8px;">
        <button class="btn-primary" onclick="sendDemo()">Отправить тестовое событие</button>
        <button onclick="loadEvents()">Обновить</button>
        <button class="btn-danger" onclick="clearEvents()">Очистить</button>
      </div>
    </div>
  </section>
  <section class="card">
    <h2 style="margin:0 0 8px; font-size:16px;">Пойманные ошибки и события (<span id="cnt">0</span>)</h2>
    <div id="list"><p style="color:var(--muted)">Событий пока нет. Ошибки сервисов (500 / ERROR) появятся здесь автоматически.</p></div>
  </section>
</main>
<script>
(function rewriteHostLinks() {
  const host = window.location.hostname || "localhost";
  if (host === "localhost" || host === "127.0.0.1") return;
  document.querySelectorAll('a[href^="http://localhost:"]').forEach((a) => {
    try {
      const u = new URL(a.href);
      u.hostname = host;
      a.href = u.toString();
    } catch (_) {}
  });
})();

async function loadEvents() {
  const res = await fetch("/api/events");
  const data = await res.json();
  const items = data.events || [];
  document.getElementById("cnt").textContent = items.length;
  const list = document.getElementById("list");
  if (!items.length) {
    list.innerHTML = '<p style="color:var(--muted)">Событий пока нет. Ошибки сервисов (500 / ERROR) появятся здесь автоматически.</p>';
    return;
  }
  list.innerHTML = items.map(e => {
    const lvlRaw = String(e.level || "info").toLowerCase();
    const lvlClass = ["error", "fatal", "warning", "info"].includes(lvlRaw) ? lvlRaw : "info";
    const rel = e.release ? ` · release=${escapeHtml(e.release)}` : "";
    return `
    <div class="event">
      <div class="event-head">
        <span><span class="lvl lvl-${lvlClass}">${escapeHtml(lvlRaw)}</span> <strong>${escapeHtml(e.server_name)}</strong> · среда=${escapeHtml(e.environment)}${rel}</span>
        <span style="color:var(--muted)">${escapeHtml(e.received_at)}</span>
      </div>
      <div class="msg">${escapeHtml(e.message)}</div>
      ${e.stack && e.stack.length ? '<pre>' + escapeHtml(e.stack.join('\\n')) + '</pre>' : ''}
    </div>
  `;
  }).join("");
}
function escapeHtml(s) {
  return String(s ?? "")
    .replace(/&/g,"&amp;")
    .replace(/</g,"&lt;")
    .replace(/>/g,"&gt;")
    .replace(/"/g,"&quot;")
    .replace(/'/g,"&#39;");
}
async function sendDemo() {
  await fetch("/api/1/store/", {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify({
      event_id: crypto.randomUUID().replace(/-/g,""),
      level: "error",
      server_name: "qa-kit-ui",
      environment: "local",
      message: "Тестовое событие ошибки из интерфейса трекера"
    })
  });
  await loadEvents();
}
async function clearEvents() {
  await fetch("/api/clear", {method: "POST"});
  await loadEvents();
}
loadEvents();
setInterval(loadEvents, 4000);
</script>
</body>
</html>
"""


class SentryMockHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args) -> None:
        return

    def _send_json(self, code: int, payload: dict) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(raw)

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Sentry-Auth")
        self.end_headers()

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path in ("/", "/index.html"):
            raw = UI_HTML.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return
        if path == "/health":
            self._send_json(200, {"status": "ok", "service": "sentry-local"})
            return
        if path == "/api/events":
            with _lock:
                items = list(_events)
            self._send_json(200, {"events": items})
            return
        self._send_json(404, {"error": "not found"})

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        if path == "/api/clear":
            with _lock:
                _events.clear()
                _clear_store()
            self._send_json(200, {"ok": True})
            return

        raw_length = self.headers.get("Content-Length")
        transfer_encoding = (self.headers.get("Transfer-Encoding") or "").lower()
        if raw_length is None:
            if "chunked" in transfer_encoding:
                self._send_json(411, {"error": "Length Required: chunked Transfer-Encoding is not supported"})
                return
            length = 0
        else:
            try:
                length = int(raw_length)
            except (TypeError, ValueError):
                self._send_json(400, {"error": "invalid Content-Length header"})
                return
            if length < 0:
                self._send_json(400, {"error": "negative Content-Length header"})
                return
        if length > MAX_BODY_BYTES:
            self._send_json(413, {"error": "payload too large", "max_bytes": MAX_BODY_BYTES})
            return
        raw = self.rfile.read(length) if length > 0 else b""
        try:
            raw_bytes = _decompress_body(
                raw, self.headers.get("Content-Encoding", ""), MAX_BODY_BYTES
            )
        except PayloadTooLargeError:
            self._send_json(413, {"error": "decompressed payload too large", "max_bytes": MAX_BODY_BYTES})
            return
        except (OSError, EOFError, zlib.error):
            self._send_json(400, {"error": "invalid compressed payload"})
            return

        parts = [p for p in path.split("/") if p]
        project_id = parts[1] if len(parts) >= 3 and parts[0] == "api" else "1"

        if path.endswith("/envelope/") or path.endswith("/envelope"):
            parsed = _parse_envelope(raw_bytes, project_id)
            _record_events(parsed)
            self._send_json(200, {"id": parsed[0]["event_id"] if parsed else uuid.uuid4().hex})
            return

        if path.endswith("/store/") or path.endswith("/store"):
            try:
                body = json.loads(raw_bytes.decode("utf-8", errors="replace"))
            except Exception:
                self._send_json(400, {"error": "invalid json"})
                return
            if not isinstance(body, dict):
                self._send_json(400, {"error": "JSON payload must be an object"})
                return
            ev = _extract_event_summary(body, project_id)
            _record_events([ev])
            self._send_json(200, {"id": ev["event_id"]})
            return

        self._send_json(404, {"error": "not found"})


if __name__ == "__main__":
    server = ThreadingHTTPServer(("0.0.0.0", PORT), SentryMockHandler)
    print(f"Sentry Local Tracker listening on :{PORT}")
    server.serve_forever()
