"""
DevPilot AI - Test an API from the command line or a CI job.

    python scripts/devpilot.py --spec openapi.yaml --url http://localhost:8000

Uses the same engine as the dashboard, with a temporary database that is deleted afterwards.
Exit codes: 0 no problems, 1 problems found, 2 the API could not be tested.
"""

import argparse
import asyncio
import fnmatch
import json
import os
import sys
import tempfile
import time
import urllib.parse
from pathlib import Path
from typing import Any, Dict, List, Optional
from xml.etree import ElementTree

FAILURE_LABELS = {
    "contract_violation": "Breaks the contract",
    "execution_error": "Server error",
    "infrastructure_failure": "Could not reach the API",
    "invalid_test": "Invalid test",
    "generation_error": "Generation error",
}
DEFAULT_FAIL_ON = "contract_violation,execution_error"


class CannotTest(Exception):
    """Nothing could be learned about the API (exit code 2)."""


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="devpilot", description="Test an API against its OpenAPI contract.")
    p.add_argument("--spec", required=True, help="OpenAPI 3 or Swagger 2 file, or an http(s) URL")
    p.add_argument("--url", required=True, help="base URL of the running API")
    p.add_argument("--token", default=os.environ.get("DEVPILOT_TOKEN"),
                   help="bearer token, API key or user:password (default: $DEVPILOT_TOKEN)")
    p.add_argument("--knowledge", nargs="*", default=[], metavar="PATH", help="QA rules (.md) and bug reports (.json), files or folders")
    p.add_argument("--include", nargs="*", default=[], metavar="PATTERN", help='only these endpoints, e.g. "POST /orders" "GET *"')
    p.add_argument("--exclude", nargs="*", default=[], metavar="PATTERN", help='skip these endpoints, e.g. "* /admin/*"')
    p.add_argument("--read-only", action="store_true", help="only send GET, HEAD and OPTIONS requests")
    p.add_argument("--path-param", action="append", default=[], metavar="NAME=VALUE", help="an ID to use in paths (repeatable)")
    p.add_argument("--fail-on", default=DEFAULT_FAIL_ON, help=f"failure types that fail the command (default: {DEFAULT_FAIL_ON})")
    p.add_argument("--min-coverage", type=float, default=0, metavar="PERCENT", help="also fail below this contract coverage")
    p.add_argument("--html", metavar="FILE", help="write the interactive report")
    p.add_argument("--junit", metavar="FILE", help="write JUnit XML")
    p.add_argument("--json", metavar="FILE", help="write the full results")
    p.add_argument("--summary", metavar="FILE", default=os.environ.get("GITHUB_STEP_SUMMARY"),
                   help="append a Markdown summary (default: the GitHub job summary)")
    return p


def matches(name: str, patterns: List[str]) -> bool:
    return any(fnmatch.fnmatchcase(name.lower(), pattern.strip().lower()) for pattern in patterns)


def read_spec(source: str) -> str:
    import httpx

    if source.startswith(("http://", "https://")):
        try:
            return httpx.get(source, timeout=30, follow_redirects=True).raise_for_status().text
        except httpx.HTTPError as exc:
            raise CannotTest(f"Could not download the spec: {exc}") from exc
    try:
        return Path(source).read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise CannotTest(f"Could not read the spec: {exc}") from exc


def knowledge_files(paths: List[str]) -> List[Path]:
    files: List[Path] = []
    for raw in paths:
        path = Path(raw)
        if not path.exists():
            raise CannotTest(f"No such file or folder: {raw}")
        files += sorted(f for f in path.rglob("*") if f.suffix in (".md", ".json")) if path.is_dir() else [path]
    return files


async def run(args: argparse.Namespace) -> Dict[str, Any]:
    """Run the tests and return everything the reports need."""
    from sqlalchemy import event
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from .core.config import settings
    from .db.session import tune_sqlite
    from .ingestion.openapi_parser import OpenAPIValidationError
    from .models import Base, Project
    from .rag.retriever import rag_retriever
    from .schemas.workflow import WorkflowOptions
    from .services.execution_service import ExecutionService
    from .services.report_service import ReportService
    from .services.spec_service import spec_service
    from .services.workflow_service import WorkflowExecutionError, create_run, execute_run

    host = urllib.parse.urlparse(args.url).hostname
    if not host or not args.url.startswith(("http://", "https://")):
        raise CannotTest("--url must be an http:// or https:// address.")
    # The person running the command chose this target, so it is the one host requests may go to.
    settings.ALLOWED_TARGET_HOSTS = [host]
    settings.DEMO_MODE = False
    try:
        path_params = dict(item.split("=", 1) for item in args.path_param)
    except ValueError as exc:
        raise CannotTest("--path-param must look like name=value.") from exc
    options = WorkflowOptions(target_base_url=args.url, read_only=args.read_only, path_params=path_params,
                              auth_token_override=args.token or None)

    with tempfile.TemporaryDirectory() as folder:
        engine = create_async_engine(f"sqlite+aiosqlite:///{folder}/run.db")
        event.listen(engine.sync_engine, "connect", tune_sqlite)
        try:
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)
            async with async_sessionmaker(engine, expire_on_commit=False)() as db:
                project = Project(name="Command line run", slug="cli")
                db.add(project)
                await db.commit()
                try:
                    spec, endpoints = await spec_service.ingest_specification(db, project.id, read_spec(args.spec))
                except OpenAPIValidationError as exc:
                    raise CannotTest(f"The spec could not be read: {exc}") from exc
                project.name = spec.title
                for path in knowledge_files(args.knowledge):
                    await rag_retriever.ingest_document(
                        db=db, project_id=project.id, title=path.stem, source_uri=path.name,
                        doc_type="bug_report" if path.suffix == ".json" else "qa_guideline",
                        raw_text=path.read_text(encoding="utf-8"))
                chosen = [e for e in endpoints
                          if (not args.include or matches(f"{e.method} {e.path}", args.include))
                          and not matches(f"{e.method} {e.path}", args.exclude)]
                if not chosen:
                    raise CannotTest("No endpoint in the spec matches.")

                stored = await create_run(db, project.id, chosen, args.url)
                try:
                    await execute_run(db, stored, chosen, options, emit=Progress())
                except WorkflowExecutionError as exc:
                    raise CannotTest(str(exc)) from exc
                results = []
                while page := (await ExecutionService.list_run_results(db, stored.id, skip=len(results), limit=200)).items:
                    results += [r.model_dump(mode="json") for r in page]
                return {
                    "title": spec.title,
                    "url": args.url,
                    "metrics": stored.summary_metrics,
                    "results": results,
                    "html": await ReportService.generate_html_report(db, project.id, stored.id) if args.html else None,
                }
        finally:
            await engine.dispose()


class Progress:
    """Prints one line per endpoint as the run goes on."""

    def __init__(self) -> None:
        self.name, self.counts = "", {}
        self.started = time.time()

    def __call__(self, event: str, data: Dict[str, Any]) -> None:
        if event == "endpoint":
            self.flush()
            self.name = f"{data['method']} {data['path']}"
        elif event == "result":
            self.counts[data["status"]] = self.counts.get(data["status"], 0) + 1
        elif event == "log" and data["message"].startswith("[EVALUATION]"):
            self.flush()

    def flush(self) -> None:
        if self.counts:
            total, passed = sum(self.counts.values()), self.counts.get("passed", 0)
            note = "ok" if passed == total else f"{total - passed} failed"
            print(f"  {self.name:<44.44} {total:>3} tests  {note}", flush=True)
        self.counts = {}


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------

def failures(outcome: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [r for r in outcome["results"] if r["status"] != "passed"]


def problems(outcome: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Failures with one entry per cause: several tests can trip over the same broken field.
    Tests that got the wrong status each checked something different, so they stay separate."""
    seen: Dict[tuple, Dict[str, Any]] = {}
    for r in failures(outcome):
        shared = "documented schema" in (r["error_message"] or "")
        key = (r["method"], r["path"], r["error_message"] if shared else r["id"])
        if key in seen:
            seen[key]["also"] += 1
        else:
            seen[key] = {**r, "also": 0}
    return list(seen.values())


def print_summary(outcome: Dict[str, Any]) -> None:
    metrics, coverage = outcome["metrics"], outcome["metrics"]["coverage"]
    for r in problems(outcome):
        print(f"\n  {FAILURE_LABELS.get(r['failure_category'], r['failure_category'])}: {r['method']} {r['path']}")
        print(f"    {r['test_name']}" + (f" (and {r['also']} more tests)" if r["also"] else ""))
        print(f"    {r['error_message']}")
    for skipped in metrics.get("skipped_endpoints", []):
        print(f"\n  Not tested: {skipped['method']} {skipped['path']} ({skipped['reason']})")
    print(f"\n{metrics['passed_tests']} of {metrics['total_tests']} tests passed. "
          f"{coverage['tested']} of {coverage['total']} contract rules tested ({coverage['percent']}%).")


def _cell(text: Any, limit: int = 160) -> str:
    """Text from the API or its spec, made safe for a Markdown table."""
    clean = " ".join(str(text).split())[:limit]
    return clean.replace("&", "&amp;").replace("<", "&lt;").replace("|", "\\|").replace("`", "'")


def markdown(outcome: Dict[str, Any]) -> str:
    metrics, coverage, failed = outcome["metrics"], outcome["metrics"]["coverage"], problems(outcome)
    title = f"{len(failed)} problem{'s' if len(failed) != 1 else ''} found" if failed else "matches its contract"
    lines = [f"## {_cell(outcome['title'])}: {title}", "",
             f"{metrics['passed_tests']} of {metrics['total_tests']} tests passed. "
             f"{coverage['tested']} of {coverage['total']} contract rules tested ({coverage['percent']}%).", ""]
    if failed:
        lines += ["| Endpoint | Test | What happened |", "| --- | --- | --- |"]
        lines += [f"| {_cell(r['method'] + ' ' + r['path'])} | {_cell(r['test_name'])} | {_cell(r['error_message'])} |" for r in failed[:50]]
        if len(failed) > 50:
            lines.append(f"\n{len(failed) - 50} more in the full report.")
        lines.append("")
    lines += ["<details><summary>Coverage by endpoint</summary>", "", "| Endpoint | Rules tested | Broken |", "| --- | --- | --- |"]
    lines += [f"| {_cell(e['method'] + ' ' + e['path'])} | {e['tested']} of {e['total']} | {e['broken']} |" for e in coverage["endpoints"]]
    return "\n".join([*lines, "", "</details>", ""])


def junit(outcome: Dict[str, Any]) -> bytes:
    metrics = outcome["metrics"]
    root = ElementTree.Element("testsuites", name=_xml(outcome["title"]), tests=str(metrics["total_tests"]),
                               failures=str(metrics["failed_tests"]), errors=str(metrics["error_tests"]))
    suites: Dict[str, List[Dict[str, Any]]] = {}
    for r in outcome["results"]:
        suites.setdefault(f"{r['method']} {r['path']}", []).append(r)
    for name, results in suites.items():
        suite = ElementTree.SubElement(
            root, "testsuite", name=_xml(name), tests=str(len(results)),
            failures=str(sum(r["status"] == "failed" for r in results)), errors=str(sum(r["status"] == "error" for r in results)))
        for r in results:
            case = ElementTree.SubElement(suite, "testcase", classname=_xml(name), name=_xml(f"{r['test_id_code']} {r['test_name']}"),
                                          time=f"{r['response_time_ms'] / 1000:.3f}")
            if r["status"] != "passed":
                node = ElementTree.SubElement(case, "error" if r["status"] == "error" else "failure",
                                              message=_xml(r["error_message"] or ""), type=r["failure_category"])
                node.text = _xml("\n".join(r["assertion_evidence"]))
    return ElementTree.tostring(root, encoding="utf-8", xml_declaration=True)


def _xml(text: str) -> str:
    """Drop characters XML 1.0 can't hold; an API may return anything."""
    return "".join(c for c in text if c in "\t\n\r" or 0x20 <= ord(c) <= 0xD7FF or 0xE000 <= ord(c) <= 0xFFFD or ord(c) >= 0x10000)


def annotate(outcome: Dict[str, Any]) -> None:
    """Failures as annotations on the GitHub run. GitHub shows ten of each kind per step."""
    escape = lambda s: str(s).replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")  # noqa: E731
    for r in problems(outcome)[:10]:
        title = escape(f"{r['method']} {r['path']}").replace(":", "%3A").replace(",", "%2C")
        print(f"::error title={title}::{escape(r['test_name'])}: {escape(r['error_message'])}")


def write(path: Optional[str], content: Any, append: bool = False) -> None:
    if path:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with open(path, "ab" if append else "wb") as f:
            f.write(content if isinstance(content, bytes) else content.encode("utf-8"))


def verdict(outcome: Dict[str, Any], fail_on: List[str], min_coverage: float) -> int:
    results = outcome["results"]
    if results and all(r["failure_category"] == "infrastructure_failure" for r in results):
        print(f"\nThe API at {outcome['url']} could not be reached.", file=sys.stderr)
        return 2
    if any(r["failure_category"] in fail_on for r in results):
        return 1
    if outcome["metrics"]["coverage"]["percent"] < min_coverage:
        print(f"\nContract coverage is below {min_coverage:g}%.", file=sys.stderr)
        return 1
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    fail_on = [c.strip() for c in args.fail_on.split(",") if c.strip()]
    unknown = [c for c in fail_on if c not in FAILURE_LABELS]
    if unknown:
        parser.error(f"unknown --fail-on type: {', '.join(unknown)}")
    print(f"Testing {args.url} against {args.spec}\n")
    try:
        outcome = asyncio.run(run(args))
    except CannotTest as exc:
        print(f"devpilot: {exc}", file=sys.stderr)
        return 2
    print_summary(outcome)
    write(args.html, outcome.pop("html") or "")
    write(args.junit, junit(outcome))
    write(args.json, json.dumps(outcome, indent=2))
    write(args.summary, markdown(outcome), append=True)
    if os.environ.get("GITHUB_ACTIONS") == "true":
        annotate(outcome)
    return verdict(outcome, fail_on, args.min_coverage)


if __name__ == "__main__":
    sys.exit(main())
