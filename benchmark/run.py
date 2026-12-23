"""
Measure how many bugs the agent finds.

    python benchmark/run.py                 # score it and print the table
    python benchmark/run.py --write         # also update benchmark/RESULTS.md and results.json
    python benchmark/run.py --min-found 35  # exit 1 below this score, or on any false alarm (CI)

The hotel API runs once without bugs: any failing test there is a false alarm. Then each bug is
switched on alone. It counts as found when a test fails that passed on the bug-free API. The
offline generator is used, so the score is repeatable and needs no API key.
"""

import argparse
import asyncio
import json
import multiprocessing as mp
import os
import socket
import sys
import threading
import time
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "backend"), str(HERE)]
os.environ.setdefault("LOG_LEVEL", "ERROR")
os.environ["GROQ_API_KEY"] = ""

KINDS = {"input": "Accepts invalid input, or refuses valid input", "crash": "Server crash", "auth": "Missing access control",
         "response": "Response breaks its schema", "status": "Wrong status code", "logic": "Wrong behaviour, valid-looking response"}


def _run(bugs: list) -> dict:
    """Test the API once per bug (None means no bug) in this process, on its own port."""
    import uvicorn

    import hotel_api
    from app.agent.graph import run_qa_agent_workflow
    from app.agent.executor import TestHarnessExecutor
    from app.agent.resources import ResourceResolver
    from app.ingestion.openapi_parser import OpenAPIParser

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(hotel_api.app, host="127.0.0.1", port=port, log_level="critical"))
    threading.Thread(target=server.run, daemon=True).start()
    while not server.started:
        time.sleep(0.05)
    base = f"http://127.0.0.1:{port}"
    metas = [
        {"path": e.path, "method": e.method, "summary": e.summary, "parameters_schema": e.parameters,
         "request_body_schema": e.request_body_schema, "responses_schema": e.responses_schema,
         "auth_required": e.auth_required, "security": e.security}
        for e in OpenAPIParser().parse((HERE / "hotel_openapi.yaml").read_text()).endpoints
    ]

    async def one(bug):
        hotel_api.reset(bug)
        results, coverage = {}, []
        async with TestHarnessExecutor(base) as executor:
            resolver = ResourceResolver(executor, metas, hotel_api.TOKEN)
            for meta in metas:
                state = await run_qa_agent_workflow(
                    {"project_id": "benchmark", "endpoint_id": "", "target_base_url": base, "endpoint_meta": meta,
                     "auth_token_override": hotel_api.TOKEN, "categories": ["positive", "negative", "boundary", "security", "regression"]},
                    executor=executor, resolver=resolver)
                coverage += state["metrics"]["coverage"]["endpoints"]
                for r in state["execution_results"]:
                    results[f"{meta['method']} {meta['path']} | {r['test_id_code']} {r['test_name']}"] = (r["is_passed"], r["error_message"])
        return {"results": results, "coverage": [sum(c["tested"] for c in coverage), sum(c["total"] for c in coverage)]}

    async def every():
        return {str(bug): await one(bug) for bug in bugs}

    return asyncio.run(every())


def main() -> None:
    from hotel_api import BUGS

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--write", action="store_true", help="update RESULTS.md and results.json")
    parser.add_argument("--min-found", type=int, default=0, help="fail below this many bugs, or on any false alarm")
    args = parser.parse_args()

    jobs = [None, *BUGS]
    workers = min(4, os.cpu_count() or 1)
    with mp.get_context("spawn").Pool(workers) as pool:
        runs = {k: v for part in pool.map(_run, [jobs[i::workers] for i in range(workers)]) for k, v in part.items()}

    clean = runs["None"]["results"]
    false_alarms = {name: error for name, (ok, error) in clean.items() if not ok}
    found = {}
    for bug in BUGS:
        failing = [name for name, (ok, _) in runs[bug]["results"].items() if not ok and name not in false_alarms]
        if failing:
            found[bug] = failing[0]
    total, hits = Counter(kind for kind, _ in BUGS.values()), Counter(BUGS[b][0] for b in found)
    tested, rules = runs["None"]["coverage"]

    table = ["| Kind of bug | Found |", "| --- | --- |"]
    table += [f"| {label} | {hits[kind]} of {total[kind]} |" for kind, label in KINDS.items()]
    table += [f"| **All** | **{len(found)} of {len(BUGS)}** |"]
    print("\n".join(table))
    print(f"\nFalse alarms on the bug-free API: {len(false_alarms)} in {len(clean)} tests. Contract rules tested: {tested} of {rules}.")
    for name, error in false_alarms.items():
        print(f"  FALSE ALARM {name}: {error}")
    missed = [b for b in BUGS if b not in found]
    print("Missed:", ", ".join(missed) or "none")

    if args.write:
        summary = {"bugs": len(BUGS), "found": len(found), "false_alarms": len(false_alarms), "tests": len(clean),
                   "rules_tested": tested, "rules": rules,
                   "by_kind": {k: {"found": hits[k], "total": total[k]} for k in KINDS}, "missed": missed}
        (HERE / "results.json").write_text(json.dumps(summary, indent=2) + "\n")
        rows = "\n".join(f"| {text} | {KINDS[kind].split(',')[0]} | {('`' + found[b].split('| ')[1] + '`') if b in found else '**missed**'} |"
                         for b, (kind, text) in BUGS.items())
        template = (HERE / "RESULTS.template.md").read_text()
        (HERE / "RESULTS.md").write_text(
            template.replace("{{TABLE}}", "\n".join(table)).replace("{{ROWS}}", rows)
            .replace("{{FALSE_ALARMS}}", str(len(false_alarms))).replace("{{TESTS}}", str(len(clean)))
            .replace("{{TESTED}}", str(tested)).replace("{{RULES}}", str(rules)))
    if args.min_found and (len(found) < args.min_found or false_alarms):
        sys.exit(1)


if __name__ == "__main__":
    main()
