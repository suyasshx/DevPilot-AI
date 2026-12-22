"""
Record a real DevPilot AI demo session for the static replay site (GitHub Pages).

Starts the actual backend in demo mode (sample API with its planted bugs mounted inside),
opens a demo workspace, runs the QA agent on every testable endpoint, and saves every
API response and HTML report the dashboard needs:

    python scripts/capture_replay.py --out frontend/public/replay

Nothing is invented: the replay shows exactly what this run of the real system returned.
"""

import argparse
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
SEARCH_QUERIES = [
    "negative item quantity in order submission",
    "missing bearer authentication token",
    "product price schema regression",
    "pagination limit boundaries",
]


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default=str(ROOT / "frontend" / "public" / "replay"))
    args = parser.parse_args()
    out = Path(args.out)
    (out / "reports").mkdir(parents=True, exist_ok=True)

    port = _free_port()
    db_file = Path(tempfile.mkdtemp()) / "replay.db"
    env = {
        **os.environ,
        "ENVIRONMENT": "development",
        "SECRET_KEY": os.urandom(32).hex(),
        "PORT": str(port),
        "DATABASE_URL": f"sqlite+aiosqlite:///{db_file}",
        "AUTO_CREATE_TABLES": "true",
        "DEMO_MODE": "true",
        "DEMO_MOUNT_SAMPLE_API": "true",
        "ALLOWED_TARGET_HOSTS": '["127.0.0.1"]',
        "SAMPLE_API_DEFECTS": "all",
        "RATE_LIMIT_ENABLED": "false",
        "GROQ_API_KEY": "",
        "LOG_FORMAT": "text",
        "LOG_LEVEL": "WARNING",
    }
    server = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port)],
        cwd=ROOT / "backend",
        env=env,
    )
    base = f"http://127.0.0.1:{port}"
    try:
        for _ in range(60):
            try:
                if httpx.get(f"{base}/healthz", timeout=2).status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            time.sleep(0.5)
        else:
            raise SystemExit("backend did not start")
        capture(base, out)
    finally:
        server.terminate()
        server.wait(timeout=10)


def capture(base: str, out: Path) -> None:
    api = f"{base}/api/v1"
    c = httpx.Client(timeout=120)
    meta = c.get(f"{api}/meta").json()
    demo = c.post(f"{api}/auth/demo").json()
    headers = {"Authorization": f"Bearer {demo['access_token']}"}
    get = lambda path: c.get(f"{api}{path}", headers=headers).raise_for_status().json()  # noqa: E731

    project = get("/projects")[0]
    pid = project["id"]
    data = {
        "recorded_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "demo_target_base_url": meta["demo_target_base_url"],
        "user": {**demo["user"], "username": "demo_visitor"},
        "projects": [project],
        "specs": get(f"/projects/{pid}/specs"),
        "endpoints": get(f"/projects/{pid}/endpoints"),
        "documents": get(f"/projects/{pid}/knowledge"),
        "search": {},
        "runs": [],
        "run_details": {},
        "results": {},
        "launches": {},
    }

    for query in SEARCH_QUERIES:
        resp = c.post(f"{api}/projects/{pid}/knowledge/search", headers=headers, json={"query": query, "top_k": 4})
        data["search"][query] = resp.raise_for_status().json()["results"]

    def record_run(run_id: str) -> None:
        detail = get(f"/projects/{pid}/runs/{run_id}")
        data["run_details"][detail["id"]] = detail
        data["results"][detail["id"]] = get(f"/projects/{pid}/runs/{detail['id']}/results?limit=200")["items"]
        link = c.post(f"{api}/projects/{pid}/runs/{detail['id']}/report-link", headers=headers).raise_for_status().json()
        report = c.get(f"{base}{link['view_url']}").raise_for_status().text
        (out / "reports" / f"{detail['id']}.html").write_text(report, encoding="utf-8")

    # The demo tests the whole API in the background; wait for it, so the recording includes it.
    for _ in range(120):
        seeded = get(f"/projects/{pid}/runs?limit=100")["items"]
        if all(run["status"] == "completed" for run in seeded):
            break
        time.sleep(0.5)
    else:
        raise SystemExit("the showcase runs did not finish")
    data["runs"] = seeded
    for run in seeded:
        record_run(run["id"])

    # Runs a visitor can "launch" in the replay: every endpoint on its own, and the whole API.
    # The demo target's admin routes are off limits to the agent.
    launchable = {e["id"]: [e["id"]] for e in data["endpoints"] if not e["path"].startswith("/admin")}
    for key, endpoint_ids in {**launchable, "all": None}.items():
        body = {"target_base_url": meta["demo_target_base_url"], "endpoint_ids": endpoint_ids}
        started = c.post(f"{api}/projects/{pid}/runs", headers=headers, json=body).raise_for_status().json()
        events = []
        with c.stream("GET", f"{api}/projects/{pid}/runs/{started['id']}/stream", headers=headers) as stream:
            kind = ""
            for line in stream.iter_lines():
                if line.startswith("event: "):
                    kind = line[7:]
                elif line.startswith("data: "):
                    events.append([kind, json.loads(line[6:])])
        if not events or events[-1][0] != "completed":
            raise SystemExit(f"Recording {key} did not complete: {events[-1:]}")
        record_run(started["id"])
        data["launches"][key] = {"events": events, "run": next(
            r for r in get(f"/projects/{pid}/runs?limit=100")["items"] if r["id"] == started["id"]
        )}

    (out / "data.json").write_text(json.dumps(data, indent=1), encoding="utf-8")
    bugs = sum(1 for rs in data["results"].values() for r in rs if r["status"] != "passed")
    print(f"Recorded {len(data['runs'])} seeded runs, {len(data['launches'])} launchable runs, "
          f"{len(data['documents'])} documents, {bugs} failing checks -> {out}")


if __name__ == "__main__":
    main()
