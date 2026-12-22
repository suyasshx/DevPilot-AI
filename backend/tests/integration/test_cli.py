"""The command line: exit codes, reports and what it prints."""

import json
from xml.etree import ElementTree

import pytest

from app import cli
from app.core.config import settings
from tests.hotel import BENCHMARK_DIR


@pytest.fixture(autouse=True)
def _restore_settings(monkeypatch):
    monkeypatch.setattr(settings, "ALLOWED_TARGET_HOSTS", settings.ALLOWED_TARGET_HOSTS)
    monkeypatch.setattr(settings, "DEMO_MODE", settings.DEMO_MODE)
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)


def _run(hotel, *extra, token=True):
    args = ["--spec", str(BENCHMARK_DIR / "hotel_openapi.yaml"), "--url", hotel.url]
    return cli.main([*args, *(["--token", hotel.api.TOKEN] if token else []), *extra])


def test_correct_api_passes(hotel, capsys) -> None:
    assert _run(hotel, "--min-coverage", "95") == 0
    out = capsys.readouterr().out
    assert "POST /bookings" in out and "120 of 120 contract rules tested (100.0%)" in out


def test_bug_fails_and_every_report_names_it(hotel, tmp_path, capsys, monkeypatch) -> None:
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    hotel.api.reset("price_as_string")
    files = {kind: tmp_path / "out" / f"r.{kind}" for kind in ("html", "junit", "json", "summary")}
    assert _run(hotel, "--include", "GET /rooms*", *[x for kind, path in files.items() for x in (f"--{kind}", str(path))]) == 1

    out = capsys.readouterr().out
    assert "body.items[0].price_per_night: expected number, got str" in out and "(and 9 more like it)" in out
    assert "::error title=GET /rooms::" in out
    assert "POST" not in out  # not included

    results = json.loads(files["json"].read_text())
    failed = [r for r in results["results"] if r["status"] == "failed"]
    xml = ElementTree.fromstring(files["junit"].read_bytes())
    assert int(xml.get("failures")) == len(failed) == len(xml.findall(".//failure")) > 1
    assert "1 problem" in files["summary"].read_text() or "problems found" in files["summary"].read_text()
    assert "Hotel Booking API" in files["html"].read_text()
    assert hotel.api.TOKEN not in "".join(p.read_text() for p in files.values())


def test_fail_on_and_coverage_threshold(hotel) -> None:
    hotel.api.reset("price_as_string")
    assert _run(hotel, "--include", "GET /rooms", "--fail-on", "execution_error") == 0
    hotel.api.reset()
    assert _run(hotel, "--include", "GET /bookings/*", "--read-only", "--min-coverage", "90") == 1


@pytest.mark.parametrize("args, message", [
    (["--spec", "missing.yaml", "--url", "http://127.0.0.1:1"], "Could not read the spec"),
    (["--spec", str(BENCHMARK_DIR / "hotel_api.py"), "--url", "http://127.0.0.1:1"], "The spec could not be read"),
    (["--spec", str(BENCHMARK_DIR / "hotel_openapi.yaml"), "--url", "ftp://x"], "http:// or https://"),
    (["--spec", str(BENCHMARK_DIR / "hotel_openapi.yaml"), "--url", "http://127.0.0.1:1", "--include", "GET /nope"], "No endpoint"),
    (["--spec", str(BENCHMARK_DIR / "hotel_openapi.yaml"), "--url", "http://127.0.0.1:1", "--include", "GET /rooms"], "could not be reached"),
])
def test_untestable_is_not_a_failure(args, message, capsys) -> None:
    assert cli.main(args) == 2
    assert message in capsys.readouterr().err


def test_text_from_the_api_cannot_break_the_reports() -> None:
    assert cli._cell("a | b\n<img>`") == "a \\| b &lt;img>'"
    assert cli._xml("ok\x00\x1b\ufffe") == "ok"
