"""The benchmark's hotel API on a real port, as a target for tests."""

import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict, List

import uvicorn

BENCHMARK_DIR = Path(__file__).resolve().parents[2] / "benchmark"
if str(BENCHMARK_DIR) not in sys.path:
    sys.path.insert(0, str(BENCHMARK_DIR))

import hotel_api  # noqa: E402

from app.ingestion.openapi_parser import OpenAPIParser  # noqa: E402

SPEC = (BENCHMARK_DIR / "hotel_openapi.yaml").read_text(encoding="utf-8")


class Hotel:
    api = hotel_api

    def __init__(self) -> None:
        self.server = uvicorn.Server(uvicorn.Config(hotel_api.app, host="127.0.0.1", port=0, log_level="critical"))
        threading.Thread(target=self.server.run, daemon=True).start()
        while not self.server.started:
            time.sleep(0.02)
        port = self.server.servers[0].sockets[0].getsockname()[1]
        self.url = f"http://127.0.0.1:{port}"
        self.endpoints: List[Dict[str, Any]] = [
            {"path": e.path, "method": e.method, "summary": e.summary, "parameters_schema": e.parameters,
             "request_body_schema": e.request_body_schema, "responses_schema": e.responses_schema,
             "auth_required": e.auth_required, "security": e.security}
            for e in OpenAPIParser().parse(SPEC).endpoints
        ]

    def meta(self, method: str, path: str) -> Dict[str, Any]:
        return next(e for e in self.endpoints if e["method"] == method and e["path"] == path)
