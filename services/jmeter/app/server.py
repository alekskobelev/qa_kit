from concurrent.futures import ThreadPoolExecutor
import csv
from datetime import datetime, timezone
import html
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.error
from urllib.parse import unquote, urlparse, urlsplit
import urllib.request
import xml.etree.ElementTree as ET

def _is_dir_writable(path: Path) -> bool:
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / f".write_probe_{os.getpid()}"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        return True
    except OSError:
        return False


def _resolve_data_dir() -> Path:
    preferred = Path(os.getenv("JMETER_DATA_DIR", "/data")).resolve()
    if _is_dir_writable(preferred / "results") and _is_dir_writable(
        preferred / "report"
    ):
        return preferred
    fallback = (Path(tempfile.gettempdir()) / "jmeter-data").resolve()
    (fallback / "results").mkdir(parents=True, exist_ok=True)
    (fallback / "report").mkdir(parents=True, exist_ok=True)
    print(
        f"[JMeter] Data directory '{preferred}' is not writable; falling back to '{fallback}'"
    )
    return fallback


PLANS_DIR = Path(os.getenv("JMETER_PLANS_DIR", "/app/plans")).resolve()
DATA_DIR = _resolve_data_dir()
RESULTS_DIR = DATA_DIR / "results"
REPORT_DIR = DATA_DIR / "report"
JTL_PATH = RESULTS_DIR / "latest.jtl"
LOG_PATH = RESULTS_DIR / "jmeter.log"
PORT = int(os.getenv("PORT", "8086"))
RUNNER_VERSION = "1.0"
RUNNER_ENGINE = "Python Load Runner (JMX-совместимый)"
MAX_RESPONSE_BYTES = int(os.getenv("JMETER_MAX_RESPONSE_BYTES", str(1024 * 1024)))
BUILTIN_PLANS = {"qa-kit-rest-load.jmx", "qa-kit-gateway-mixed.jmx"}
ALLOWED_TARGET_HOSTS = {
    "gateway",
    "api-rest",
    "graphql-api",
    "websocket-service",
    "mock-service",
    "soap-service",
    "portal",
    "playground",
    "localhost",
    "127.0.0.1",
}

_lock = threading.Lock()
_stop_event = threading.Event()
_state = {
    "status": "idle",  # idle | running | completed | failed | stopped
    "plan": None,
    "params": None,
    "started_at": None,
    "finished_at": None,
    "exit_code": None,
    "output": [],
    "error": None,
}
_proc: subprocess.Popen | None = None


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _append_log(line: str) -> None:
    with _lock:
        _state["output"].append(line)
        if len(_state["output"]) > 200:
            _state["output"] = _state["output"][-200:]


def _safe_plan_path(filename: str) -> Path | None:
    if not filename or "/" in filename or "\\" in filename or ".." in filename:
        return None
    if not filename.endswith(".jmx"):
        return None
    candidate = (PLANS_DIR / filename).resolve()
    try:
        candidate.relative_to(PLANS_DIR)
    except ValueError:
        return None
    return candidate


def _list_plans() -> list[dict]:
    items = []
    if PLANS_DIR.is_dir():
        for path in sorted(PLANS_DIR.glob("*.jmx")):
            items.append(
                {
                    "name": path.name,
                    "size_bytes": path.stat().st_size,
                }
            )
    return items


def _parse_jtl_summary(jtl_path: Path) -> dict | None:
    if not jtl_path.is_file():
        return None
    try:
        by_label: dict[str, list[tuple[int, bool, int]]] = {}
        min_ts: int | None = None
        max_end: int | None = None
        with jtl_path.open("r", encoding="utf-8", errors="replace", newline="") as fh:
            reader = csv.DictReader(fh)
            for row in reader:
                label = row.get("label") or "unknown"
                try:
                    elapsed = int(row.get("elapsed") or 0)
                    ts = int(row.get("timeStamp") or 0)
                except ValueError:
                    continue
                ok = str(row.get("success", "true")).lower() == "true"
                by_label.setdefault(label, []).append((elapsed, ok, ts))
                if ts > 0:
                    min_ts = ts if min_ts is None else min(min_ts, ts)
                    end_ts = ts + elapsed
                    max_end = end_ts if max_end is None else max(max_end, end_ts)

        if not by_label:
            return None

        def summarize(entries: list[tuple[int, bool, int]]) -> dict:
            latencies = sorted(e[0] for e in entries)
            total = len(entries)
            errors = sum(1 for e in entries if not e[1])
            avg = round(sum(latencies) / total, 1)
            p95_idx = min(total - 1, max(0, int(0.95 * total) - 1))
            return {
                "samples": total,
                "errors": errors,
                "error_pct": round((errors / total) * 100, 2),
                "avg_ms": avg,
                "p95_ms": latencies[p95_idx],
                "max_ms": latencies[-1],
            }

        all_entries = [item for group in by_label.values() for item in group]
        overall = summarize(all_entries)
        duration_sec = (
            max(0.1, (max_end - min_ts) / 1000.0)
            if min_ts is not None and max_end is not None and max_end >= min_ts
            else None
        )
        overall["throughput_rps"] = (
            round(overall["samples"] / duration_sec, 2) if duration_sec else None
        )

        labels = []
        for label, entries in by_label.items():
            row_summary = summarize(entries)
            row_summary["label"] = label
            labels.append(row_summary)

        return {"overall": overall, "labels": labels}
    except Exception:
        return None


def _read_header_manager(hdr_mgr: ET.Element) -> dict[str, str]:
    headers: dict[str, str] = {}
    if hdr_mgr.attrib.get("enabled", "true").lower() == "false":
        return headers
    for prop in hdr_mgr.findall(".//elementProp[@elementType='Header']"):
        name_el = prop.find("./stringProp[@name='Header.name']")
        val_el = prop.find("./stringProp[@name='Header.value']")
        if name_el is not None and name_el.text and val_el is not None:
            headers[name_el.text.strip()] = (val_el.text or "").strip()
    return headers


def _extract_samplers_from_jmx(plan_path: Path) -> tuple[dict[str, str], list[dict]]:
    root = ET.fromstring(plan_path.read_text(encoding="utf-8"))
    top_headers: dict[str, str] = {}
    samplers: list[dict] = []

    def walk_hashtree(tree: ET.Element, inherited_headers: dict[str, str]) -> None:
        children = list(tree)
        scope_headers = dict(inherited_headers)

        # First collect HeaderManagers defined directly in this hashTree scope.
        for child in children:
            if child.tag == "HeaderManager":
                mgr_headers = _read_header_manager(child)
                scope_headers.update(mgr_headers)
                if inherited_headers == {} and not samplers:
                    top_headers.update(mgr_headers)

        idx = 0
        while idx < len(children):
            node = children[idx]
            if node.tag == "hashTree":
                idx += 1
                continue
            sub_tree = (
                children[idx + 1]
                if idx + 1 < len(children) and children[idx + 1].tag == "hashTree"
                else None
            )
            if node.tag == "HTTPSamplerProxy":
                if node.attrib.get("enabled", "true").lower() != "false":
                    sampler_headers: dict[str, str] = {}
                    if sub_tree is not None:
                        for sub_child in sub_tree:
                            if sub_child.tag == "HeaderManager":
                                sampler_headers.update(_read_header_manager(sub_child))
                    label = node.attrib.get("testname") or "HTTP Request"
                    path_el = node.find("./stringProp[@name='HTTPSampler.path']")
                    method_el = node.find("./stringProp[@name='HTTPSampler.method']")
                    raw_body_el = node.find(
                        "./elementProp[@name='HTTPsampler.Arguments']//stringProp[@name='Argument.value']"
                    )
                    samplers.append(
                        {
                            "label": label,
                            "path": (
                                path_el.text if path_el is not None and path_el.text else "/"
                            ),
                            "method": (
                                method_el.text.upper()
                                if method_el is not None and method_el.text
                                else "GET"
                            ),
                            "body": (
                                raw_body_el.text
                                if raw_body_el is not None and raw_body_el.text
                                else None
                            ),
                            "headers": dict(scope_headers),
                            "sampler_headers": sampler_headers,
                        }
                    )
            elif sub_tree is not None and node.attrib.get("enabled", "true").lower() != "false":
                walk_hashtree(sub_tree, scope_headers)
            idx += 2 if sub_tree is not None else 1

    root_tree = root.find("./hashTree")
    if root_tree is not None:
        walk_hashtree(root_tree, {})
    return top_headers, samplers


_PROP_PATTERN = re.compile(r"\$\{__P\(([^,)}]+)(?:,([^)}]*))?\)\}")


def _resolve_jmx_vars(text: str, params: dict, thread_idx: int) -> str:
    resolved = text.replace("${__threadNum}", str(thread_idx + 1))

    def _replace_prop(match: re.Match) -> str:
        key = match.group(1).strip()
        default = match.group(2) if match.group(2) is not None else ""
        if key in params and params[key] is not None:
            return str(params[key])
        return default

    return _PROP_PATTERN.sub(_replace_prop, resolved)


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(
            req.full_url, code, "HTTP redirects are disabled", headers, fp
        )


_NO_REDIRECT_OPENER = urllib.request.build_opener(_NoRedirectHandler)


def _build_safe_sampler_url(base_url: str, path_str: str) -> str:
    candidate = (path_str or "").strip()
    if (
        not candidate
        or not candidate.startswith("/")
        or candidate.startswith("//")
        or "@" in candidate
        or "\\" in candidate
        or any(ch in candidate for ch in ("\r", "\n", "\x00"))
    ):
        raise ValueError(f"Unsafe sampler path rejected: {path_str!r}")
    full_url = base_url + candidate
    parts = urlsplit(full_url)
    hostname = (parts.hostname or "").lower()
    if (
        parts.scheme not in ("http", "https")
        or parts.username is not None
        or parts.password is not None
        or hostname not in ALLOWED_TARGET_HOSTS
    ):
        raise ValueError(f"Unsafe sampler URL rejected: {full_url!r}")
    return full_url


def _validate_plan_samplers(samplers: list[dict], params: dict) -> None:
    base_url = f"{params['protocol']}://{params['host']}:{params['port']}"
    for sampler in samplers:
        resolved_path = _resolve_jmx_vars(sampler["path"], params, 0)
        _build_safe_sampler_url(base_url, resolved_path)


def _generate_html_report(plan_name: str, params: dict, summary: dict | None) -> None:
    ov = (summary or {}).get("overall") or {}
    labels = (summary or {}).get("labels") or []
    rows_html = "".join(
        f"<tr><td>{html.escape(r['label'])}</td><td>{r['samples']}</td>"
        f"<td>{r['errors']} ({r['error_pct']}%)</td><td>{r['avg_ms']} ms</td>"
        f"<td>{r['p95_ms']} ms</td><td>{r['max_ms']} ms</td></tr>"
        for r in labels
    )
    report_html = f"""<!doctype html>
<html lang="ru">
<head>
<meta charset="utf-8">
<title>Python Load Runner Report — {html.escape(plan_name)}</title>
<style>
  body {{ font-family: system-ui, -apple-system, sans-serif; margin: 28px auto; max-width: 1000px; padding: 0 20px; background: #f4f6f7; color: #13222b; }}
  .card {{ background: #fff; border: 1px solid #d9e1e5; border-radius: 12px; padding: 18px 22px; margin-bottom: 18px; }}
  .kpis {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 12px; }}
  .kpi {{ background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 8px; padding: 12px; }}
  .v {{ font-size: 22px; font-weight: 700; }}
  .k {{ font-size: 12px; color: #5a6b75; }}
  table {{ width: 100%; border-collapse: collapse; }}
  th, td {{ text-align: left; padding: 10px 12px; border-bottom: 1px solid #e2e8f0; font-size: 14px; }}
  th {{ color: #5a6b75; }}
</style>
</head>
<body>
  <div class="card">
    <h1 style="margin:0 0 6px;font-size:20px;">Отчёт нагрузочного тестирования (Python Load Runner) · {html.escape(plan_name)}</h1>
    <p style="margin:0;color:#5a6b75;font-size:13px;">
      Цель: {html.escape(params['protocol'])}://{html.escape(params['host'])}:{params['port']} ·
      Потоки: {params['threads']} · Разгон: {params['rampup']}с · Итерации: {params['loops']} ·
      Сформирован: {html.escape(_utc_now())}
    </p>
  </div>
  <div class="card kpis">
    <div class="kpi"><div class="v">{ov.get('samples', 0)}</div><div class="k">Всего запросов</div></div>
    <div class="kpi"><div class="v">{ov.get('error_pct', 0)}%</div><div class="k">Доля ошибок</div></div>
    <div class="kpi"><div class="v">{ov.get('avg_ms', 0)} мс</div><div class="k">Среднее время</div></div>
    <div class="kpi"><div class="v">{ov.get('p95_ms', 0)} мс</div><div class="k">95-й перцентиль</div></div>
    <div class="kpi"><div class="v">{ov.get('throughput_rps', 0)} запр/с</div><div class="k">Пропускная способность</div></div>
  </div>
  <div class="card">
    <h2 style="margin:0 0 12px;font-size:16px;">Статистика по запросам</h2>
    <table>
      <thead><tr><th>Запрос</th><th>Количество</th><th>Ошибки</th><th>Среднее</th><th>p95</th><th>Макс.</th></tr></thead>
      <tbody>{rows_html}</tbody>
    </table>
  </div>
</body>
</html>"""
    (REPORT_DIR / "index.html").write_text(report_html, encoding="utf-8")


def _run_python_jmx_engine(plan_path: Path, params: dict) -> int:
    headers, samplers = _extract_samplers_from_jmx(plan_path)
    if not samplers:
        raise RuntimeError("No enabled HTTPSamplerProxy found in .jmx plan")

    base_url = f"{params['protocol']}://{params['host']}:{params['port']}"
    _validate_plan_samplers(samplers, params)
    threads = params["threads"]
    rampup = params["rampup"]
    loops = params["loops"]
    jtl_lock = threading.Lock()
    sample_count = 0

    _append_log(
        f"[{RUNNER_ENGINE}] Loaded {len(samplers)} HTTP samplers from {plan_path.name} -> {base_url}"
    )

    with JTL_PATH.open("w", encoding="utf-8", newline="") as jtl_fh:
        writer = csv.writer(jtl_fh)
        writer.writerow(
            [
                "timeStamp",
                "elapsed",
                "label",
                "responseCode",
                "responseMessage",
                "threadName",
                "dataType",
                "success",
                "failureMessage",
                "bytes",
                "sentBytes",
                "grpThreads",
                "allThreads",
                "URL",
                "Latency",
                "IdleTime",
                "Connect",
            ]
        )
        jtl_fh.flush()

        def run_thread(thread_idx: int) -> None:
            nonlocal sample_count
            if rampup > 0 and threads > 1:
                delay = (rampup / float(threads)) * thread_idx
                if _stop_event.wait(delay):
                    return
            thread_name = f"QA Kit Users 1-{thread_idx + 1}"
            for loop_idx in range(loops):
                if _stop_event.is_set():
                    return
                for sampler in samplers:
                    if _stop_event.is_set():
                        return
                    path_str = _resolve_jmx_vars(sampler["path"], params, thread_idx)
                    url = _build_safe_sampler_url(base_url, path_str)
                    body_str = sampler["body"]
                    if body_str:
                        body_str = _resolve_jmx_vars(body_str, params, thread_idx)
                    data = body_str.encode("utf-8") if body_str is not None else None
                    scope_hdrs = {
                        k: _resolve_jmx_vars(v, params, thread_idx)
                        for k, v in (sampler.get("headers") or headers).items()
                    }
                    sampler_hdrs = {
                        k: _resolve_jmx_vars(v, params, thread_idx)
                        for k, v in (sampler.get("sampler_headers") or {}).items()
                    }
                    if data is None and sampler["method"] in ("GET", "HEAD", "DELETE"):
                        scope_hdrs = {
                            k: v for k, v in scope_hdrs.items() if k.lower() != "content-type"
                        }
                    req_headers = {**scope_hdrs, **sampler_hdrs}
                    has_ct = any(k.lower() == "content-type" for k in req_headers)
                    if data is not None and not has_ct:
                        req_headers["Content-Type"] = "application/json"
                    req = urllib.request.Request(
                        url, data=data, headers=req_headers, method=sampler["method"]
                    )
                    ts_ms = int(time.time() * 1000)
                    t0 = time.perf_counter()
                    code = 0
                    msg = "OK"
                    ok = True
                    failure = ""
                    resp_bytes = 0
                    try:
                        with _NO_REDIRECT_OPENER.open(req, timeout=15) as resp:
                            code = resp.status
                            msg = resp.reason or "OK"
                            resp_bytes = len(resp.read(MAX_RESPONSE_BYTES))
                    except urllib.error.HTTPError as err:
                        code = err.code
                        msg = str(err.reason or "HTTP Error")
                        ok = False
                        failure = f"HTTP {code}"
                        resp_bytes = len(err.read(MAX_RESPONSE_BYTES) or b"")
                    except Exception as exc:
                        msg = str(exc)
                        ok = False
                        failure = msg
                    elapsed_ms = max(1, int((time.perf_counter() - t0) * 1000))
                    row = [
                        ts_ms,
                        elapsed_ms,
                        sampler["label"],
                        code,
                        msg,
                        thread_name,
                        "text",
                        "true" if ok else "false",
                        failure,
                        resp_bytes,
                        len(data or b""),
                        threads,
                        threads,
                        url,
                        elapsed_ms,
                        0,
                        1,
                    ]
                    with jtl_lock:
                        writer.writerow(row)
                        sample_count += 1
                        if sample_count % 25 == 0:
                            jtl_fh.flush()
                if loop_idx == loops - 1:
                    _append_log(f"[{thread_name}] completed {loops} loops")

        with ThreadPoolExecutor(max_workers=threads) as pool:
            futures = [pool.submit(run_thread, idx) for idx in range(threads)]
            for f in futures:
                f.result()
        jtl_fh.flush()

    summary = _parse_jtl_summary(JTL_PATH)
    _generate_html_report(plan_path.name, params, summary)
    _append_log(
        f"[JMX Runner] Finished {sample_count} samples -> JTL & HTML report generated."
    )
    return 0


def _run_jmeter_worker(plan_path: Path, params: dict) -> None:
    global _proc
    try:
        if REPORT_DIR.exists():
            shutil.rmtree(REPORT_DIR, ignore_errors=True)
        REPORT_DIR.mkdir(parents=True, exist_ok=True)
        for f in (JTL_PATH, LOG_PATH):
            if f.exists():
                f.unlink()

        jmeter_bin = shutil.which("jmeter")
        if not jmeter_bin:
            rc = _run_python_jmx_engine(plan_path, params)
            with _lock:
                _state["exit_code"] = rc
                _state["finished_at"] = _utc_now()
                if _state["status"] != "stopped":
                    _state["status"] = "completed" if rc == 0 else "failed"
            return

        cmd = [
            jmeter_bin,
            "-n",
            "-t",
            str(plan_path),
            f"-Jhost={params['host']}",
            f"-Jport={params['port']}",
            f"-Jprotocol={params['protocol']}",
            f"-Jthreads={params['threads']}",
            f"-Jrampup={params['rampup']}",
            f"-Jloops={params['loops']}",
            "-l",
            str(JTL_PATH),
            "-j",
            str(LOG_PATH),
            "-e",
            "-o",
            str(REPORT_DIR),
        ]

        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )
        with _lock:
            _proc = proc

        assert proc.stdout is not None
        for line in proc.stdout:
            _append_log(line.rstrip("\r\n"))

        rc = proc.wait()
        with _lock:
            _proc = None
            _state["exit_code"] = rc
            _state["finished_at"] = _utc_now()
            if _state["status"] == "stopped":
                pass
            elif rc == 0:
                _state["status"] = "completed"
            else:
                _state["status"] = "failed"
                _state["error"] = f"JMeter exited with code {rc}"
    except Exception as exc:
        _append_log(f"[ERROR] {exc}")
        with _lock:
            _proc = None
            _state["status"] = "failed"
            _state["finished_at"] = _utc_now()
            _state["error"] = str(exc)


UI_HTML = """<!doctype html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Python Load Runner (JMX-совместимый) — QA Kit</title>
<style>
  :root {
    --bg: #f4f6f7; --surface: #ffffff; --ink: #13222b; --muted: #5a6b75;
    --line: #d9e1e5; --brand: #102c3b; --accent: #0f766e; --accent-soft: #e6f4f1;
    --danger: #b91c1c; --warn: #b45309;
  }
  * { box-sizing: border-box; }
  body { margin: 0; font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif; background: var(--bg); color: var(--ink); }
  header { background: var(--brand); color: #fff; padding: 14px 24px; display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 12px; }
  header .title { font-size: 18px; font-weight: 700; display: flex; align-items: center; gap: 10px; color: #fff; text-decoration: none; }
  header .badge { background: rgba(255,255,255,.15); font-size: 12px; padding: 3px 8px; border-radius: 999px; font-weight: 600; }
  header nav a { color: #d8e7ee; text-decoration: none; margin-left: 16px; font-size: 14px; }
  header nav a:hover { color: #fff; text-decoration: underline; }
  main { max-width: 1120px; margin: 24px auto; padding: 0 20px; display: grid; gap: 20px; }
  .grid { display: grid; grid-template-columns: 360px 1fr; gap: 20px; align-items: start; }
  @media (max-width: 900px) { .grid { grid-template-columns: 1fr; } }
  .card { background: var(--surface); border: 1px solid var(--line); border-radius: 12px; padding: 18px 20px; }
  h2 { margin: 0 0 14px; font-size: 16px; }
  label { display: block; font-size: 13px; color: var(--muted); margin-bottom: 5px; font-weight: 600; }
  input, select { width: 100%; padding: 8px 10px; border: 1px solid var(--line); border-radius: 8px; font-size: 14px; background: #fff; color: var(--ink); }
  .field { margin-bottom: 12px; }
  .row-2 { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
  .row-3 { display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 10px; }
  .presets { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 12px; }
  .chip { background: var(--accent-soft); color: var(--accent); border: 1px solid #bde3dc; border-radius: 999px; padding: 4px 10px; font-size: 12px; cursor: pointer; font-weight: 600; }
  .chip:hover { filter: brightness(0.96); }
  .actions { display: flex; gap: 10px; flex-wrap: wrap; margin-top: 14px; }
  button, a.btn { display: inline-flex; align-items: center; justify-content: center; gap: 6px; padding: 9px 14px; border-radius: 8px; font-size: 14px; font-weight: 600; cursor: pointer; border: 1px solid transparent; text-decoration: none; }
  .btn-primary { background: var(--accent); color: #fff; }
  .btn-primary:disabled { opacity: .55; cursor: not-allowed; }
  .btn-danger { background: var(--danger); color: #fff; }
  .btn-secondary { background: #fff; color: var(--ink); border-color: var(--line); }
  .status-pill { display: inline-block; padding: 3px 10px; border-radius: 999px; font-size: 12px; font-weight: 700; text-transform: uppercase; }
  .st-idle { background: #e5e7eb; color: #374151; }
  .st-running { background: #fef3c7; color: #92400e; }
  .st-completed { background: #d1fae5; color: #065f46; }
  .st-failed, .st-stopped { background: #fee2e2; color: #991b1b; }
  .kpis { display: grid; grid-template-columns: repeat(auto-fit, minmax(120px, 1fr)); gap: 10px; margin: 14px 0; }
  .kpi { background: var(--bg); border: 1px solid var(--line); border-radius: 8px; padding: 10px 12px; }
  .kpi .v { font-size: 20px; font-weight: 700; }
  .kpi .k { font-size: 12px; color: var(--muted); }
  table { width: 100%; border-collapse: collapse; font-size: 13px; margin-top: 10px; }
  th, td { text-align: left; padding: 8px 10px; border-bottom: 1px solid var(--line); }
  th { color: var(--muted); font-weight: 600; }
  pre { background: #0f172a; color: #e2e8f0; padding: 12px; border-radius: 8px; font-size: 12px; max-height: 280px; overflow: auto; margin: 12px 0 0; }
  .upload-box { margin-top: 14px; padding-top: 14px; border-top: 1px dashed var(--line); }
</style>
</head>
<body>
<header>
  <a class="title" href="http://localhost:8090/" title="На главную страницу QA Kit">JMX Runner <span class="badge">Python Load Runner (JMX-совместимый)</span></a>
  <nav>
    <a href="report/" target="_blank">HTML-отчёт JMeter</a>
    <a href="results/latest.jtl" target="_blank">Скачать JTL</a>
    <a href="http://localhost:8090" target="_blank">Портал</a>
    <a href="http://localhost:3000" target="_blank">Grafana</a>
    <a href="http://localhost:16686" target="_blank">Jaeger</a>
  </nav>
</header>
<main>
  <div class="grid">
    <section class="card">
      <h2>Параметры запуска</h2>
      <div class="field">
        <label for="plan">План тестирования (.jmx)</label>
        <select id="plan"></select>
      </div>
      <label>Быстрая цель (внутри Docker-сети)</label>
      <div class="presets">
        <button type="button" class="chip" onclick="setTarget('api-rest', 8000, 'http')">api-rest:8000</button>
        <button type="button" class="chip" onclick="setTarget('gateway', 8080, 'http')">gateway:8080</button>
        <button type="button" class="chip" onclick="setTarget('graphql-api', 8000, 'http')">graphql-api:8000</button>
        <button type="button" class="chip" onclick="setTarget('mock-service', 8080, 'http')">mock-service:8080</button>
      </div>
      <div class="row-3 field">
        <div><label for="protocol">Протокол</label><input id="protocol" value="http"></div>
        <div><label for="host">Сервер</label><input id="host" value="api-rest"></div>
        <div><label for="port">Порт</label><input id="port" type="number" value="8000"></div>
      </div>
      <div class="row-3 field">
        <div><label for="threads">Потоки</label><input id="threads" type="number" min="1" max="200" value="5"></div>
        <div><label for="rampup">Ramp-up (с)</label><input id="rampup" type="number" min="0" max="120" value="3"></div>
        <div><label for="loops">Итерации</label><input id="loops" type="number" min="1" max="500" value="10"></div>
      </div>
      <div class="actions">
        <button id="btn-run" type="button" class="btn-primary" onclick="runTest()">Запустить тест</button>
        <button id="btn-stop" type="button" class="btn-danger" onclick="stopTest()" style="display:none">Остановить</button>
        <a id="btn-download-jmx" class="btn btn-secondary" href="#" download>Скачать .jmx</a>
      </div>
      <div class="upload-box">
        <label for="jmx-file">Загрузить свой .jmx-план</label>
        <div class="row-2">
          <input id="jmx-file" type="file" accept=".jmx">
          <button type="button" class="btn-secondary" onclick="uploadJmx()">Загрузить</button>
        </div>
      </div>
    </section>

    <section class="card">
      <div style="display:flex; justify-content:space-between; align-items:center; gap:10px; flex-wrap:wrap;">
        <h2 style="margin:0">Состояние и результаты</h2>
        <span id="status-pill" class="status-pill st-idle">ожидание</span>
      </div>
      <div class="kpis" id="kpis">
        <div class="kpi"><div class="v" id="k-samples">—</div><div class="k">Запросов</div></div>
        <div class="kpi"><div class="v" id="k-err">—</div><div class="k">Ошибки %</div></div>
        <div class="kpi"><div class="v" id="k-avg">—</div><div class="k">Avg (мс)</div></div>
        <div class="kpi"><div class="v" id="k-p95">—</div><div class="k">p95 (мс)</div></div>
        <div class="kpi"><div class="v" id="k-rps">—</div><div class="k">RPS</div></div>
      </div>
      <div class="actions">
        <a id="btn-report" class="btn btn-primary" href="report/" target="_blank" style="display:none">Открыть HTML-отчёт JMeter ↗</a>
        <a id="btn-jtl" class="btn btn-secondary" href="results/latest.jtl" download style="display:none">Скачать latest.jtl</a>
      </div>
      <div id="table-wrap"></div>
      <pre id="log-box">Готов к запуску. Выберите план и нажмите «Запустить тест».</pre>
    </section>
  </div>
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

function setTarget(host, port, protocol) {
  document.getElementById("host").value = host;
  document.getElementById("port").value = port;
  document.getElementById("protocol").value = protocol;
}

function updateDownloadLink() {
  const plan = document.getElementById("plan").value;
  const link = document.getElementById("btn-download-jmx");
  link.href = plan ? ("plans/" + encodeURIComponent(plan)) : "#";
}

async function loadPlans() {
  const res = await fetch("api/plans");
  const data = await res.json();
  const sel = document.getElementById("plan");
  const prev = sel.value;
  sel.innerHTML = "";
  for (const p of data.plans || []) {
    const opt = document.createElement("option");
    opt.value = p.name;
    opt.textContent = p.name;
    sel.appendChild(opt);
  }
  if (prev) sel.value = prev;
  updateDownloadLink();
}
document.getElementById("plan").addEventListener("change", () => {
  updateDownloadLink();
  if (document.getElementById("plan").value.includes("gateway")) {
    setTarget("gateway", 8080, "http");
  } else if (document.getElementById("plan").value.includes("rest")) {
    setTarget("api-rest", 8000, "http");
  }
});

async function runTest() {
  const payload = {
    plan: document.getElementById("plan").value,
    protocol: document.getElementById("protocol").value.trim() || "http",
    host: document.getElementById("host").value.trim() || "api-rest",
    port: Number(document.getElementById("port").value || 8000),
    threads: Number(document.getElementById("threads").value || 5),
    rampup: Number(document.getElementById("rampup").value || 3),
    loops: Number(document.getElementById("loops").value || 10),
  };
  const res = await fetch("api/run", {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    alert(err.error || "Ошибка запуска JMeter");
  }
  await refreshStatus();
}

async function stopTest() {
  await fetch("api/stop", {method: "POST"});
  await refreshStatus();
}

async function uploadJmx() {
  const fileInput = document.getElementById("jmx-file");
  if (!fileInput.files.length) return alert("Выберите .jmx файл");
  const file = fileInput.files[0];
  const text = await file.text();
  const res = await fetch("api/upload", {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify({filename: file.name, content: text}),
  });
  const data = await res.json();
  if (!res.ok) return alert(data.error || "Ошибка загрузки");
  await loadPlans();
  document.getElementById("plan").value = data.filename;
  updateDownloadLink();
}

function escapeHtml(s) {
  return String(s ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

const STATUS_LABELS = { idle: "ожидание", running: "выполняется", completed: "завершён", failed: "ошибка", stopped: "остановлен" };
async function refreshStatus() {
  const res = await fetch("api/status");
  const s = await res.json();
  const pill = document.getElementById("status-pill");
  const safeStatus = Object.prototype.hasOwnProperty.call(STATUS_LABELS, s.status) ? s.status : "idle";
  pill.textContent = STATUS_LABELS[s.status] || s.status;
  pill.className = "status-pill st-" + safeStatus;

  const running = s.status === "running";
  document.getElementById("btn-run").disabled = running;
  document.getElementById("btn-stop").style.display = running ? "inline-flex" : "none";
  document.getElementById("btn-report").style.display = s.report_ready ? "inline-flex" : "none";
  document.getElementById("btn-jtl").style.display = s.jtl_ready ? "inline-flex" : "none";

  const ov = s.summary && s.summary.overall;
  document.getElementById("k-samples").textContent = ov ? ov.samples : "—";
  document.getElementById("k-err").textContent = ov ? ov.error_pct + "%" : "—";
  document.getElementById("k-avg").textContent = ov ? ov.avg_ms : "—";
  document.getElementById("k-p95").textContent = ov ? ov.p95_ms : "—";
  document.getElementById("k-rps").textContent = ov && ov.throughput_rps != null ? ov.throughput_rps : "—";

  const wrap = document.getElementById("table-wrap");
  if (s.summary && s.summary.labels && s.summary.labels.length) {
    let rows = s.summary.labels.map(r =>
      `<tr><td>${escapeHtml(r.label)}</td><td>${escapeHtml(r.samples)}</td><td>${escapeHtml(r.error_pct)}%</td><td>${escapeHtml(r.avg_ms)} мс</td><td>${escapeHtml(r.p95_ms)} мс</td><td>${escapeHtml(r.max_ms)} мс</td></tr>`
    ).join("");
    wrap.innerHTML = `<table><thead><tr><th>Запрос</th><th>Запросы</th><th>Ошибки</th><th>Среднее</th><th>p95</th><th>Макс.</th></tr></thead><tbody>${rows}</tbody></table>`;
  } else {
    wrap.innerHTML = "";
  }

  const logBox = document.getElementById("log-box");
  if (s.output && s.output.length) {
    logBox.textContent = s.output.join("\\n");
    logBox.scrollTop = logBox.scrollHeight;
  } else if (s.error) {
    logBox.textContent = s.error;
  }
}

loadPlans().then(refreshStatus);
setInterval(refreshStatus, 2000);
</script>
</body>
</html>
"""


class JMeterHandler(BaseHTTPRequestHandler):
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

    def _send_file(self, path: Path, content_type: str | None = None) -> None:
        if not path.is_file():
            self._send_json(404, {"error": "not found"})
            return
        data = path.read_bytes()
        ctype = content_type or mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _read_json_body(self) -> dict | None:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return None
        if length <= 0 or length > 2 * 1024 * 1024:
            return None
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except Exception:
            return None
        return data if isinstance(data, dict) else None

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = unquote(parsed.path)

        if path == "/" or path == "/index.html":
            raw = UI_HTML.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return

        if path == "/health":
            self._send_json(
                200,
                {
                    "status": "ok",
                    "service": "jmeter",
                    "engine": RUNNER_ENGINE,
                    "runner_version": RUNNER_VERSION,
                },
            )
            return

        if path == "/api/plans":
            self._send_json(200, {"plans": _list_plans()})
            return

        if path == "/api/status":
            with _lock:
                snapshot = dict(_state)
                snapshot["output"] = list(_state["output"])
            snapshot["engine"] = RUNNER_ENGINE
            snapshot["runner_version"] = RUNNER_VERSION
            snapshot["report_ready"] = (REPORT_DIR / "index.html").is_file()
            snapshot["jtl_ready"] = JTL_PATH.is_file()
            snapshot["summary"] = _parse_jtl_summary(JTL_PATH)
            self._send_json(200, snapshot)
            return

        if path.startswith("/plans/"):
            filename = path[len("/plans/") :]
            plan_path = _safe_plan_path(filename)
            if plan_path is None:
                self._send_json(404, {"error": "plan not found"})
                return
            self._send_file(plan_path, "application/xml; charset=utf-8")
            return

        if path == "/results/latest.jtl":
            self._send_file(JTL_PATH, "text/csv; charset=utf-8")
            return

        if path == "/report" or path.startswith("/report/"):
            rel = path[len("/report") :].lstrip("/")
            if not rel:
                rel = "index.html"
            target = (REPORT_DIR / rel).resolve()
            try:
                target.relative_to(REPORT_DIR)
            except ValueError:
                self._send_json(403, {"error": "forbidden"})
                return
            if target.is_dir():
                target = target / "index.html"
            if not target.is_file():
                msg = (
                    "<h2>HTML-отчёт JMeter ещё не сформирован</h2>"
                    "<p>Запустите тест на главной странице JMeter UI.</p>"
                ).encode("utf-8")
                self.send_response(404)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(msg)))
                self.end_headers()
                self.wfile.write(msg)
                return
            self._send_file(target)
            return

        self._send_json(404, {"error": f"not found: {html.escape(path)}"})

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        path = unquote(parsed.path)

        if path == "/api/run":
            body = self._read_json_body()
            if body is None:
                self._send_json(400, {"error": "invalid JSON body"})
                return

            plan_name = str(body.get("plan") or "qa-kit-rest-load.jmx")
            plan_path = _safe_plan_path(plan_name)
            if plan_path is None or not plan_path.is_file():
                self._send_json(404, {"error": f"plan '{plan_name}' not found"})
                return

            try:
                threads = max(1, min(200, int(body.get("threads", 5))))
                rampup = max(0, min(120, int(body.get("rampup", 3))))
                loops = max(1, min(500, int(body.get("loops", 10))))
                port = max(1, min(65535, int(body.get("port", 8000))))
            except (TypeError, ValueError):
                self._send_json(400, {"error": "numeric parameters invalid"})
                return

            host = str(body.get("host") or "api-rest").strip().lower()
            protocol = str(body.get("protocol") or "http").strip().lower()
            if protocol not in ("http", "https") or not host:
                self._send_json(400, {"error": "invalid host or protocol"})
                return
            if host not in ALLOWED_TARGET_HOSTS:
                self._send_json(
                    400,
                    {"error": f"host '{host}' is not allowed; permitted hosts: {sorted(ALLOWED_TARGET_HOSTS)}"},
                )
                return

            params = {
                "host": host,
                "port": port,
                "protocol": protocol,
                "threads": threads,
                "rampup": rampup,
                "loops": loops,
            }

            try:
                _, samplers = _extract_samplers_from_jmx(plan_path)
                if not samplers:
                    self._send_json(400, {"error": "no enabled HTTPSamplerProxy found in plan"})
                    return
                _validate_plan_samplers(samplers, params)
            except (ET.ParseError, ValueError) as exc:
                self._send_json(400, {"error": str(exc)})
                return

            with _lock:
                if _state["status"] == "running":
                    self._send_json(409, {"error": "JMeter test is already running"})
                    return
                _stop_event.clear()
                _state.update(
                    {
                        "status": "running",
                        "plan": plan_name,
                        "params": params,
                        "started_at": _utc_now(),
                        "finished_at": None,
                        "exit_code": None,
                        "output": [f"Starting {plan_name} -> {protocol}://{host}:{port} ..."],
                        "error": None,
                    }
                )

            thread = threading.Thread(
                target=_run_jmeter_worker, args=(plan_path, params), daemon=True
            )
            thread.start()
            self._send_json(202, {"status": "running", "plan": plan_name, "params": params})
            return

        if path == "/api/stop":
            _stop_event.set()
            with _lock:
                proc = _proc
                if _state["status"] == "running":
                    _state["status"] = "stopped"
                    _state["finished_at"] = _utc_now()
                    if proc is not None:
                        proc.terminate()
                current_status = _state["status"]
            self._send_json(200, {"status": current_status})
            return

        if path == "/api/upload":
            body = self._read_json_body()
            if body is None:
                self._send_json(400, {"error": "invalid JSON body"})
                return
            filename = Path(str(body.get("filename") or "")).name
            content = body.get("content")
            if not filename.endswith(".jmx"):
                filename = f"{filename}.jmx" if filename else "custom-plan.jmx"
            if filename in BUILTIN_PLANS:
                self._send_json(403, {"error": f"cannot overwrite built-in plan '{filename}'"})
                return
            target = _safe_plan_path(filename)
            if target is None or not isinstance(content, str) or "<jmeterTestPlan" not in content:
                self._send_json(400, {"error": "invalid JMeter .jmx file"})
                return
            if re.search(r"<!\s*(DOCTYPE|ENTITY)\b", content, re.IGNORECASE):
                self._send_json(400, {"error": "DOCTYPE and ENTITY declarations are forbidden in .jmx"})
                return
            try:
                root = ET.fromstring(content)
            except ET.ParseError as exc:
                self._send_json(400, {"error": f"invalid XML in .jmx: {exc}"})
                return
            if root.tag != "jmeterTestPlan":
                self._send_json(400, {"error": "root XML element must be jmeterTestPlan"})
                return
            target.write_text(content, encoding="utf-8")
            try:
                _, samplers = _extract_samplers_from_jmx(target)
                _validate_plan_samplers(
                    samplers,
                    {"protocol": "http", "host": "api-rest", "port": 8000, "threads": 1, "rampup": 0, "loops": 1},
                )
            except ValueError as exc:
                target.unlink(missing_ok=True)
                self._send_json(400, {"error": str(exc)})
                return
            self._send_json(201, {"ok": True, "filename": filename})
            return

        self._send_json(404, {"error": "not found"})


if __name__ == "__main__":
    server = ThreadingHTTPServer(("0.0.0.0", PORT), JMeterHandler)
    print(f"JMeter UI server listening on :{PORT}")
    server.serve_forever()
