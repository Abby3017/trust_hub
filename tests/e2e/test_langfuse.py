"""Live check against a running Langfuse (docs/12-observability-langfuse.md). Skips itself when Langfuse is not up.
Run: uv run pytest -m e2e tests/e2e/test_langfuse.py"""
import json
import os
import re
import subprocess
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright

pytestmark = pytest.mark.e2e

ROOT = Path(__file__).resolve().parents[2]
HOST, PUBLIC, SECRET = "http://localhost:3000", "pk-lf-gate-demo", "sk-lf-gate-demo"


def _api(path: str) -> dict:
    import base64

    req = urllib.request.Request(HOST + path, headers={"Authorization": "Basic " + base64.b64encode(f"{PUBLIC}:{SECRET}".encode()).decode()})
    return json.load(urllib.request.urlopen(req, timeout=20))


@pytest.fixture(scope="module")
def langfuse_up():
    pytest.importorskip("langfuse")
    try:
        health = json.load(urllib.request.urlopen(HOST + "/api/public/health", timeout=3))
        _api("/api/public/projects")
    except Exception:
        pytest.skip("Langfuse is not running on localhost:3000 with the demo keys")
    return health["version"]


def gate(db, *args):
    env = {**os.environ, "PYTHONPATH": str(ROOT / "src"), "LANGFUSE_PUBLIC_KEY": PUBLIC, "LANGFUSE_SECRET_KEY": SECRET, "LANGFUSE_HOST": HOST}
    done = subprocess.run(["uv", "run", "--extra", "tracing", "python", "-m", "gate", "--db", str(db), "--log-file", str(db) + ".log", *args], cwd=ROOT, env=env, capture_output=True, text=True, timeout=240)
    assert "Bad request" not in done.stderr, done.stderr  # a score the server rejected (client and server versions out of step)
    return done.stdout


def _observations_since(start: str) -> list[dict]:
    found, cursor = [], None
    for _ in range(20):
        page = _api("/api/public/v2/observations?limit=500" + (f"&cursor={cursor}" if cursor else ""))
        found += page.get("data", [])
        cursor = (page.get("meta") or {}).get("cursor")
        if not cursor:
            break
    return [o for o in found if o["startTime"] >= start]


def test_an_upload_appears_in_langfuse_with_its_steps_the_managers_scores_and_no_errors(langfuse_up, tmp_path):
    start = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
    db = tmp_path / "live.db"
    out = gate(db, "check", "demo_uploads/3-bad-python-david")
    sid = next(line.split()[-1] for line in out.splitlines() if line.startswith("Submission id"))
    gate(db, "severity", sid, "F4", "low", "--by", "david.manager", "--reason", "approved partner site")
    gate(db, "review", sid, "rejected", "--by", "david.manager", "--comment", "remove the secret first")
    trace_id = re.search(r"'trace_id': '([a-f0-9]{32})'", gate(db, "audit", "--id", sid)).group(1)  # the audit row links to its trace

    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1700, "height": 1100})
        page.goto(HOST + "/auth/sign-in")
        page.locator("input[name=email]").fill("demo@example.com")
        page.locator("input[name=password]").fill("demo-password-123")
        page.get_by_role("button", name="Sign in").click()
        page.wait_for_url(lambda u: "/auth/" not in u, timeout=30000)
        page.goto(f"{HOST}/project/ai-tool-gate/traces/{trace_id}")
        page.get_by_text("gate.check").first.wait_for(timeout=30000)
        page.wait_for_timeout(2500)
        body = page.inner_text("body")
        browser.close()
    for step in ["analyzer:mock-gitleaks", "analyzer:mock-semgrep", "ai-review", "country-law", "company-and-team-policy", "duplicate-check"]:
        assert step in body, f"missing step {step}"
    assert "reviewer_outcome" in body and "severity_changed" in body and "david.manager" in body
    mine = [o for o in _observations_since(start) if o["traceId"] == trace_id]
    assert len(mine) == 7 and not [o for o in mine if o.get("level") == "ERROR"]
