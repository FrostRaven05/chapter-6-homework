"""Run from the Compose directory with Python 3.10+."""
import base64
import json
import os
import subprocess
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, build_opener, ProxyHandler

local = build_opener(ProxyHandler({}))
config = {}
for line in Path(".env").read_text(encoding="utf-8-sig").splitlines():
    if line.strip() and not line.lstrip().startswith("#"):
        key, value = line.split("=", 1)
        config[key.strip()] = value.strip()
config.update(os.environ)
ports = {name: config.get(name.upper() + "_PORT", port) for name, port in
         dict(gateway=4000, agent=8080, prometheus=9090, grafana=8765).items()}
master = config["LITELLM_MASTER_KEY"]
bearer = {"Authorization": "Bearer " + master}
auth = base64.b64encode(("admin:" + config["GRAFANA_ADMIN_PASSWORD"]).encode()).decode()
grafana_auth = {"Authorization": "Basic " + auth}


def fetch_response(service, path, headers=None, data=None):
    request = Request(f"http://127.0.0.1:{ports[service]}{path}", headers=dict(headers or {}))
    if data is not None:
        request.add_header("Content-Type", "application/json")
        request.data = json.dumps(data).encode()
    with local.open(request, timeout=100) as response:
        return response.status, response.read().decode()


def fetch(service, path, headers=None, data=None):
    return fetch_response(service, path, headers, data)[1]


def query(expr):
    # One scrape interval plus jitter. Exclude old process counters after a rebuild.
    args = urlencode({"query": expr, "lookback_delta": "20s"})
    result = json.loads(fetch("prometheus", "/api/v1/query?" + args))["data"]["result"]
    return float(result[0]["value"][1]) if result else None


def wait(check):
    deadline = time.monotonic() + 60
    while True:
        value = check()
        if value:
            return value
        if time.monotonic() >= deadline:
            raise TimeoutError("60s without expected data")
        time.sleep(2)


def main():
    rows = subprocess.check_output(["docker","compose","ps","--format","json"], encoding="utf-8")
    health = {r["Service"]: r["Health"] for r in map(json.loads, rows.splitlines())}
    assert len(health) == 4 and set(health.values()) == {"healthy"}, health
    probes = {}
    for name, path in dict(gateway="/health/liveliness", agent="/health",
                           prometheus="/-/healthy", grafana="/api/health").items():
        status, body = fetch_response(name, path)
        assert status == 200, (name, status)
        probes[name] = {"status": status, "body": body.strip()}
    assert json.loads(probes["grafana"]["body"])["database"] == "ok"
    assert json.loads(probes["agent"]["body"])["status"] == "ok"
    assert fetch("grafana", "/")
    prompt = "用一句话说明什么是幂等。"
    direct = json.loads(fetch("gateway", "/v1/chat/completions", bearer, {
        "model": "deepseek-flash", "max_tokens": 2048, "messages": [{"role":"user","content":prompt}]}))
    answer = direct["choices"][0]["message"]["content"]
    assert answer.strip()
    assert "litellm_" in fetch("gateway", "/metrics/", bearer)
    assert "agent_runs_total" in fetch("agent", "/metrics")

    def targets():
        raw = json.loads(fetch("prometheus", "/api/v1/targets"))["data"]["activeTargets"]
        values = {t["labels"]["job"]: t["health"] for t in raw}
        return values if values == {n:"up" for n in ("gateway","agent","prometheus")} else None

    up = wait(targets)
    dashboard = json.loads(fetch("grafana", "/api/dashboards/uid/pi-course", grafana_auth))["dashboard"]
    exprs = [p["targets"][0]["expr"] for p in dashboard["panels"]]
    # Wait for both jobs to scrape after the direct reply, including after a process counter reset.
    barrier = time.time()
    for job in ("gateway","agent"):
        wait(lambda: (query('timestamp(up{job="'+job+'"})') or 0) >= barrier)
    # A new process may have no tenant series yet. Old samples remain in the
    # persistent database. Let the short query lookback clear those samples.
    while time.time() < barrier + 21:
        time.sleep(1)
    before = [query(exprs[i]) for i in (0,2)]
    result = json.loads(fetch("agent","/v1/runs", data={"input":prompt,"tenant":"demo"}))
    assert result["status"] == "completed" and result["run_id"] and result["output"].strip(), result

    def increased():
        values = [query(exprs[i]) for i in (0,2)]
        return values if all((v or 0) > (b or 0) for v,b in zip(values,before)) else None

    after = wait(increased)
    panels = {}
    for panel, expr in zip(dashboard["panels"], exprs):
        path = "/api/datasources/proxy/uid/course-prom/api/v1/query?" + urlencode({"query":expr})
        series = json.loads(fetch("grafana", path, grafana_auth))["data"]["result"]
        panels[panel["title"]] = float(series[0]["value"][1]) if series else None
    assert sum((v or 0)>0 for v in panels.values()) >= 2
    print(json.dumps(dict(time=datetime.now().astimezone().isoformat(), containers=health, endpoints=probes,
                          direct_answer=answer, targets=up, before=before, run=result, after=after,
                          panels=panels), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
