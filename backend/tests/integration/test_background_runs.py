"""Background runs: whole-API scope, live events, cancelling, limits and recovery after a restart."""

import json
import time

import pytest
from sqlalchemy import select

from app.models.execution import TestRun
from app.services import run_manager as manager_module
from app.services.run_manager import RunManager, close_interrupted_runs, run_manager
from tests.conftest import test_session_factory as sessions
from tests.hotel import SPEC


@pytest.fixture
def project(client) -> str:
    project_id = client.post("/api/v1/projects", json={"name": "Hotel"}).json()["id"]
    upload = client.post(f"/api/v1/projects/{project_id}/specs/upload", files={"file": ("hotel.yaml", SPEC.encode())})
    assert upload.status_code == 201, upload.text
    return project_id


def _start(client, project, hotel, **body):
    return client.post(f"/api/v1/projects/{project}/runs",
                       json={"target_base_url": hotel.url, "auth_token_override": hotel.api.TOKEN, **body})


def _wait(client, project, run_id, seconds=20):
    deadline = time.time() + seconds
    while time.time() < deadline:
        run = client.get(f"/api/v1/projects/{project}/runs/{run_id}").json()
        if run["status"] not in ("queued", "running"):
            return run
        time.sleep(0.05)
    raise AssertionError("the run did not finish")


def _events(client, project, run_id):
    text = client.get(f"/api/v1/projects/{project}/runs/{run_id}/stream").text
    return [(b.split("\n")[0][7:], json.loads(b.split("data: ", 1)[1])) for b in text.split("\n\n") if b.startswith("event")]


def test_whole_api_run_finds_a_bug_and_streams_progress(client, project, hotel) -> None:
    hotel.api.reset("notes_max_length_ignored")
    started = _start(client, project, hotel)
    assert started.status_code == 202
    body = started.json()
    assert body["endpoints"] == 8 and body["status"] == "queued"

    events = _events(client, project, body["id"])  # connects while the run is going and follows it to the end
    kinds = [kind for kind, _ in events]
    assert kinds[-1] == "completed" and kinds.count("endpoint") == 8
    assert events[-1][1]["metrics"]["coverage"]["percent"] == 100.0

    run = _wait(client, project, body["id"])
    assert kinds.count("result") == run["total_tests"]
    assert run["summary_metrics"]["scope"]["label"] == "8 endpoints"
    coverage = run["summary_metrics"]["coverage"]
    assert len(coverage["endpoints"]) == 8
    broken = [(e["path"], r["label"]) for e in coverage["endpoints"] for r in e["rules"] if r["state"] == "broken"]
    assert ("/bookings", "notes has at most 200 characters") in broken

    failed = client.get(f"/api/v1/projects/{project}/runs/{body['id']}/results?status=failed").json()["items"]
    assert {r["path"] for r in failed} == {"/bookings", "/bookings/{booking_id}"}
    assert failed[0]["source"] == "contract-coverage" and failed[0]["method"] == "POST"
    codes = [r["test_id_code"] for r in client.get(f"/api/v1/projects/{project}/runs/{body['id']}/results?limit=200").json()["items"]]
    assert len(codes) == len(set(codes))

    # Lists leave out the per-rule detail; a finished run is replayed from the database.
    listed = client.get(f"/api/v1/projects/{project}/runs").json()["items"][0]
    assert "endpoints" not in listed["summary_metrics"]["coverage"]
    replayed = _events(client, project, body["id"])
    assert replayed[-1][0] == "completed" and any("[ENDPOINT] 1 of 8" in d.get("message", "") for _, d in replayed)


def test_rerun_can_be_repeated_and_keeps_real_metrics(client, project, hotel) -> None:
    hotel.api.reset("tier_enum_ignored")
    endpoints = client.get(f"/api/v1/projects/{project}/endpoints").json()
    guests = next(e for e in endpoints if e["path"] == "/guests")
    first = _wait(client, project, _start(client, project, hotel, endpoint_ids=[guests["id"]]).json()["id"])
    assert first["summary_metrics"]["scope"]["label"] == "POST /guests" and first["failed_tests"] == 1

    # Credentials aren't stored, and rerunning without one would blame the API for every 401.
    refused = client.post(f"/api/v1/projects/{project}/runs/{first['id']}/rerun/start", json={"failed_only": False})
    assert refused.status_code == 400 and "credential" in refused.json()["detail"]

    token = {"auth_token_override": hotel.api.TOKEN}
    again = client.post(f"/api/v1/projects/{project}/runs/{first['id']}/rerun/start", json={"failed_only": False, **token})
    assert again.status_code == 202
    second = _wait(client, project, again.json()["id"])
    # Creating the same guest twice would be a conflict: values marked unique are new each time.
    assert (second["total_tests"], second["failed_tests"]) == (first["total_tests"], 1)
    assert second["evaluation"]["contract_compliance_rate"] < 100

    hotel.api.reset()  # the bug is fixed
    fixed = client.post(f"/api/v1/projects/{project}/runs/{first['id']}/rerun", json={"failed_only": True, **token}).json()
    assert (fixed["total_tests"], fixed["passed_tests"]) == (1, 1)


def test_read_only_run_skips_endpoints_that_change_data(client, project, hotel) -> None:
    run = _wait(client, project, _start(client, project, hotel, read_only=True).json()["id"])
    metrics = run["summary_metrics"]
    assert {e["method"] for e in metrics["skipped_endpoints"]} == {"POST", "PATCH", "DELETE"}
    assert {e["method"] for e in metrics["coverage"]["endpoints"]} == {"GET"}
    assert not hotel.api.bookings


def test_a_run_that_cannot_start_says_why(client, project, hotel) -> None:
    assert _start(client, project, hotel, target_base_url="http://example.com").status_code == 422
    endpoints = client.get(f"/api/v1/projects/{project}/endpoints").json()
    delete = next(e for e in endpoints if e["method"] == "DELETE")
    run = _wait(client, project, _start(client, project, hotel, endpoint_ids=[delete["id"]], read_only=True).json()["id"])
    assert run["status"] == "failed"
    assert "read-only" in run["recent_logs"][-1]["message"]


def test_cancel_and_project_limit(client, project, hotel, monkeypatch) -> None:
    async def slow(self, *args, **kwargs):
        import asyncio
        await asyncio.sleep(30)

    monkeypatch.setattr("app.agent.executor.TestHarnessExecutor.execute_test", slow)
    ids = [_start(client, project, hotel).json()["id"] for _ in range(2)]
    refused = _start(client, project, hotel)
    assert refused.status_code == 429 and "in progress" in refused.json()["detail"]
    for run_id in ids:
        assert client.post(f"/api/v1/projects/{project}/runs/{run_id}/cancel").status_code == 202
        assert _wait(client, project, run_id)["status"] == "cancelled"
    assert client.post(f"/api/v1/projects/{project}/runs/{ids[0]}/cancel").status_code == 409
    assert _events(client, project, ids[0])[-1][0] == "cancelled"


def test_a_stopped_run_counts_the_tests_that_finished(client, project, hotel, monkeypatch) -> None:
    import asyncio

    from app.agent.executor import TestHarnessExecutor

    real = TestHarnessExecutor.execute_test
    hotel.api.reset("price_as_string")

    async def stall_after_rooms(self, endpoint_path, *args, **kwargs):
        if endpoint_path != "/rooms":  # the first endpoint tested
            await asyncio.sleep(30)
        return await real(self, endpoint_path, *args, **kwargs)

    monkeypatch.setattr(TestHarnessExecutor, "execute_test", stall_after_rooms)
    run_id = _start(client, project, hotel).json()["id"]
    base = f"/api/v1/projects/{project}/runs/{run_id}"
    for _ in range(200):
        stored = client.get(f"{base}/results").json()["total"]
        if stored:
            break
        time.sleep(0.05)
    assert client.post(f"{base}/cancel").status_code == 202
    run = _wait(client, project, run_id)
    assert run["status"] == "cancelled"
    assert run["total_tests"] == stored > run["failed_tests"] > 0
    assert run["passed_tests"] + run["failed_tests"] + run["error_tests"] == stored
    assert run["pass_rate_pct"] > 0
    assert run["summary_metrics"]["scope"]["label"] == "8 endpoints"

    # The credential isn't stored, so rerunning what finished still has to ask for it.
    monkeypatch.setattr(TestHarnessExecutor, "execute_test", real)
    assert client.post(f"{base}/rerun/start", json={}).status_code == 400


def test_other_users_cannot_start_follow_or_cancel(client, project, hotel) -> None:
    run_id = _start(client, project, hotel).json()["id"]
    other = client.post("/api/v1/auth/register", json={"email": "eve@example.com", "username": "eve", "password": "Another-Pass1!"}).json()
    headers = {"Authorization": f"Bearer {other['access_token']}"}
    base = f"/api/v1/projects/{project}/runs"
    assert client.post(base, json={}, headers=headers).status_code == 404
    assert client.get(f"{base}/{run_id}/stream", headers=headers).status_code == 404
    assert client.post(f"{base}/{run_id}/cancel", headers=headers).status_code == 404
    _wait(client, project, run_id)


def test_bad_requests(client, project, hotel) -> None:
    assert _start(client, project, hotel, endpoint_ids=["nope"]).status_code == 404
    empty = client.post("/api/v1/projects", json={"name": "Empty"}).json()["id"]
    assert _start(client, empty, hotel).status_code == 400


async def test_runs_cut_off_by_a_restart_are_closed(async_db) -> None:
    from app.models.project import Project

    project = Project(name="P", slug="p")
    async_db.add(project)
    await async_db.flush()
    async_db.add_all([TestRun(project_id=project.id, run_uuid=f"run-{s}", target_base_url="http://x", status=s)
                      for s in ("queued", "running", "completed")])
    await async_db.commit()
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(type(manager_module.settings), "is_postgres", property(lambda self: False))
        assert await close_interrupted_runs(sessions) == 2
    async_db.expire_all()
    states = {r.run_uuid: r.status for r in (await async_db.execute(select(TestRun))).scalars()}
    assert states == {"run-queued": "failed", "run-running": "failed", "run-completed": "completed"}


def test_manager_is_shared() -> None:
    assert isinstance(run_manager, RunManager) and run_manager._tasks == {}
