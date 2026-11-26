"""Browser tests: start the real app and click through it with Playwright.
Needs Chromium once: `uv run playwright install chromium`. Run: `uv run pytest -m e2e`.
Set E2E_SHOTS=<folder> to save a screenshot after each step."""
import os
import socket
import subprocess
import time
import urllib.request
from pathlib import Path

import pytest
from playwright.sync_api import Page, sync_playwright

pytestmark = pytest.mark.e2e

ROOT = Path(__file__).resolve().parents[2]
UPLOADS = ROOT / "demo_uploads"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def base_url(tmp_path_factory):
    port = _free_port()
    env = {**os.environ, "PYTHONPATH": str(ROOT / "src"), "GATE_DEMO_DB": str(tmp_path_factory.mktemp("e2e") / "demo.db")}
    server = subprocess.Popen(["uv", "run", "streamlit", "run", "src/gate/ui.py", "--server.headless", "true", "--server.port", str(port)], cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(60):
            try:
                urllib.request.urlopen(f"http://localhost:{port}/_stcore/health", timeout=1)
                break
            except Exception:
                time.sleep(0.5)
        yield f"http://localhost:{port}"
    finally:
        server.terminate()
        server.wait(timeout=10)


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


@pytest.fixture
def page(browser, base_url):
    pg = browser.new_page(viewport={"width": 1500, "height": 1500})
    errors: list[str] = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.goto(base_url)
    pg.get_by_role("heading", name="My tools: priya.n").wait_for(timeout=30000)
    pg.get_by_role("button", name="Reset demo data").click()  # every test starts from the scripted state, through the real button
    pg.wait_for_timeout(2500)
    pg.get_by_role("heading", name="My tools: priya.n").wait_for()
    yield pg
    assert errors == [], f"browser errors: {errors}"
    pg.close()


def shot(page: Page, name: str) -> None:
    if folder := os.environ.get("E2E_SHOTS"):
        Path(folder).mkdir(parents=True, exist_ok=True)
        page.screenshot(path=Path(folder) / f"{name}.png", full_page=True)


def tile(page: Page, label: str) -> str:
    return page.get_by_test_id("stMetric").filter(has_text=label).first.inner_text().split("\n")[-1].strip()


def pick_person(page: Page, label: str) -> None:
    page.get_by_role("combobox", name="Person").click()
    page.get_by_role("option", name=label).click()
    page.wait_for_timeout(1200)


def upload(page: Page, folder: str) -> None:
    page.get_by_role("tab", name="Upload a tool").click()
    page.locator("input[type=file]").set_input_files([str(p) for p in sorted((UPLOADS / folder).iterdir()) if p.is_file()])
    page.wait_for_timeout(1500)


def submit(page: Page) -> None:
    page.get_by_role("button", name="2. Submit to the gate").click()
    page.get_by_text("Result for the tool you just submitted").wait_for(timeout=15000)
    page.wait_for_timeout(1000)


def test_omar_uploads_a_good_skill_and_the_page_refreshes(page):
    pick_person(page, "omar.k (finance)")
    assert tile(page, "Tools I built") == "2"
    upload(page, "1-good-skill-omar")
    shot(page, "1-preview")
    submit(page)
    shot(page, "2-good-skill-result")
    body = page.inner_text("body")
    assert "Tier 0 (approvable in: US, UK, EU)" in body and "Findings, most severe first" not in body
    for name in ["Security rules", "AI review", "Country law", "Company and team policy"]:
        assert name in body  # all four checks are listed, even though nothing was found
    assert page.get_by_text("Passed", exact=True).count() >= 4
    assert tile(page, "Tools I built") == "3"  # the tiles refreshed after the submit
    assert page.get_by_test_id("stFileUploaderFile").count() == 0  # the box cleared for the next upload


def test_two_uploads_in_a_row_do_not_mix_their_files(page):
    pick_person(page, "omar.k (finance)")
    upload(page, "1-good-skill-omar")
    submit(page)
    upload(page, "2-good-workflow-omar")
    page.get_by_text("accrual-push-with-approval").first.wait_for()  # the second tool's own name, not the first one's
    submit(page)
    assert "Tier 2 (approvable in: UK, EU)" in page.inner_text("body")
    assert page.get_by_test_id("stFileUploaderFile").count() == 0


def test_ravi_uploads_the_bad_python_tool_and_sees_where_the_law_fails(page):
    pick_person(page, "ravi.p (project-controls)")
    upload(page, "3-bad-python-ravi")
    submit(page)
    shot(page, "3-bad-python-result")
    body = page.inner_text("body")
    assert "Blocked Blocked" not in body.replace("\n", " ")
    assert "[EU] Personal data goes to us" in body and "[UK] No lawful basis declared" in body
    assert page.get_by_text("Failed", exact=True).count() >= 4  # all four checks failed
    assert "[Policy] Writes to a system of record" in body and "[Policy] Handles personal data but is classed internal" in body
    page.get_by_text("Which policy, and what it requires: Project Controls Handbook, section 4 (mock)").first.click()
    page.wait_for_timeout(500)
    shot(page, "3b-policy-expanded")
    assert "Head of Project Controls (mock)" in page.inner_text("body")
    assert "Triggered by AI-verified code fact @ main.py:7" in body
    page.get_by_text("Which law, and what it requires: GDPR Art. 44-46").first.click()
    page.wait_for_timeout(500)
    shot(page, "4-law-expanded")
    assert "Chapter V" in page.inner_text("body")
    # the AI checked its claims with tools: the findings say which tool proved them, and the audit box lists the calls and what came back
    assert "Checked with the tools: declared_vs_used, lookup_rule" in body and "Checked with the tools: tables_touched" in body  # shown under the two AI findings
    visible(page, "AI review: In scope").first.click()
    visible(page, "Tools the AI used").first.wait_for(timeout=10000)
    page.wait_for_timeout(600)
    shot(page, "14-ai-tools")
    tools = page.inner_text("body")
    assert "declared_vs_used()" in tools and "uses hr-roster-read (main.py:7) but the manifest does not declare it" in tools  # the HR roster the manifest never mentioned
    assert "tables_touched()" in tools and "reads none; writes project_costs" in tools  # the table the UPDATE changes
    assert "lookup_rule(id=CO-01)" in tools and "Any tool that handles personal data must be classified confidential or restricted" in tools  # the rule text, not the AI's memory of it


def test_priyas_bad_tool_passes_security_but_the_policy_check_catches_it(page):
    upload(page, "5-bad-typescript-priya")
    submit(page)
    shot(page, "3c-priya-bad")
    body = page.inner_text("body")
    assert page.get_by_text("Failed", exact=True).count() == 1 and page.get_by_text("Passed", exact=True).count() >= 3
    assert "[Policy] Writes via erp-journal-table, sql-write, which are not approved write processes" in body
    assert "[Policy] Sends data to an AI model hosted in us; policy allows only UK or EU" in body
    assert "[Policy] Writes to a system of record but is classed internal" in body


def test_a_builder_declares_what_the_tool_saves_and_the_manager_sees_the_value(page):
    pick_person(page, "omar.k (finance)")
    upload(page, "1-good-skill-omar")
    page.get_by_label("Hours saved per week, per person").fill("3")
    page.get_by_label("Hours saved per week, per person").press("Enter")
    page.get_by_label("People using it").fill("5")
    page.get_by_label("People using it").press("Enter")
    page.get_by_text("CHF 46,800 a year").wait_for(timeout=10000)  # 3 h x 5 people x 52 weeks x CHF 60
    shot(page, "8-value-preview")
    submit(page)
    page.get_by_text("Manager", exact=True).click()
    page.get_by_role("tab", name="Value").click()
    page.get_by_text("Review time saved").first.wait_for(timeout=10000)
    shot(page, "9-value-dashboard")
    body = page.inner_text("body")
    assert "Hours saved by users" in body and "Net value" in body and "What if more people push tools?" in body
    assert tile(page, "Tools checked") == "15"  # the 14 sample tools plus the one just submitted (the per-tool table is a canvas, so its rows are not page text)
    with page.expect_download() as download:
        page.get_by_role("button", name="Download the table (.csv)").click()
    assert download.value.suggested_filename == "gate-value.csv"


def visible(page, text):
    """Streamlit keeps other tabs in the page, so count only what the person can see."""
    return page.get_by_text(text).locator("visible=true")


def test_the_fix_box_explains_each_problem_and_the_audit_box_lists_the_ai_calls(page):
    upload(page, "5-bad-typescript-priya")
    submit(page)
    assert visible(page, "How to fix (AI)").count() == 1 and visible(page, "AI audit (flag only)").count() == 1
    page.get_by_role("button", name="Suggest how to fix").click()
    visible(page, "Guidance only.").first.wait_for(timeout=10000)  # offline in the demo: the browser never uses a key
    visible(page, "Start with F1, F2, F3: they block the tool.").first.wait_for(timeout=10000)
    visible(page, "F2: The tool changes data in a company system").first.click()
    visible(page, "Check it is fixed:").first.wait_for(timeout=10000)
    shot(page, "6-how-to-fix")
    assert "data_class: confidential" in page.inner_text("body")
    assert visible(page, "AI review: In scope").count() == 1 and visible(page, "Fix advice: In scope").count() == 1  # both audited, nothing flagged


def test_checking_first_shows_the_ai_comparison_with_the_similar_tool(page):
    pick_person(page, "david.c (project-controls)")
    upload(page, "4-good-typescript-david")
    page.get_by_role("button", name="1. Check for similar tools first").click()
    visible(page, "AI comparison (advisory)").first.wait_for(timeout=10000)
    assert visible(page, "sharepoint-weekly-digest:").count() >= 1


def test_checking_first_links_to_the_similar_tool(page):
    pick_person(page, "david.c (project-controls)")
    upload(page, "4-good-typescript-david")
    page.get_by_role("button", name="1. Check for similar tools first").click()
    page.get_by_text("already exists").wait_for(timeout=10000)
    page.get_by_role("button", name="Open →").first.click()
    dialog = page.get_by_role("dialog")
    dialog.get_by_text("sharepoint-weekly-digest").first.wait_for(timeout=10000)
    shot(page, "5-similar-dialog")
    assert dialog.get_by_text("Lists the documents added to the project SharePoint site this week").count() == 1
    page.keyboard.press("Escape")
    assert page.get_by_role("button", name="2. Submit to the gate").count() == 1  # the upload is still there behind the dialog


def test_a_tool_can_only_be_uploaded_by_its_owner(page):
    upload(page, "3-bad-python-ravi")  # priya.n is selected
    assert "names ravi.p as the owner" in page.inner_text("body")
    assert page.get_by_role("button", name="2. Submit to the gate").count() == 0


def test_manager_reviews_and_the_fork_button_is_honest(page):
    page.get_by_text("Manager", exact=True).click()
    page.get_by_role("heading", name="My team: finance").wait_for()
    shot(page, "6-manager")
    assert tile(page, "Awaiting review") == "1"
    page.get_by_role("button", name="Fork this tool").first.click()
    page.get_by_text("Forking is not implemented in this prototype").wait_for(timeout=5000)
    assert "failed checks:" in page.get_by_role("combobox", name="Open a tool").input_value()  # the review queue says which checks failed
    with page.expect_download() as download:
        page.get_by_role("button", name="Download tool files (.zip)").first.click()
    path = download.value.path()
    assert download.value.suggested_filename == "gl-extract-cleaner-v1.0.zip"
    import zipfile

    assert sorted(zipfile.ZipFile(path).namelist()) == ["tool.yaml", "workflow.json"]  # the tool as submitted
    approved_before = int(tile(page, "Approved"))
    page.get_by_role("button", name="Approve").click()  # the first queue item is gl-extract-cleaner
    page.wait_for_function("document.body.innerText.includes('Awaiting review')")
    page.wait_for_timeout(1500)
    assert tile(page, "Awaiting review") == "0" and int(tile(page, "Approved")) == approved_before + 1
    shot(page, "7-manager-after-approve")


def test_a_colleague_likes_a_tool_and_everyone_sees_the_short_value(page):
    pick_person(page, "lena.h")  # hr: not the owner of gl-cleaner, has not liked it
    page.get_by_role("tab", name="Team value").click()
    page.get_by_text("My team (hr)").wait_for(timeout=10000)
    assert tile(page, "Likes") != "" and "Review time saved" not in page.inner_text("body").split("My team (hr)")[1].split("Live tools, most liked first")[0]
    shot(page, "10-team-value")
    page.get_by_role("tab", name="Catalogue").click()
    page.get_by_role("combobox", name="Open a tool").click()
    page.get_by_role("option", name="gl-cleaner").first.click()
    page.get_by_role("heading", name="gl-cleaner").locator("visible=true").first.wait_for(timeout=10000)  # the page has switched to the tool
    page.get_by_text("h saved").locator("visible=true").first.wait_for(timeout=10000)  # time saved and CHF so far sit on the heading line
    heart = page.locator("[class*='st-key-like-catalogue-']").locator("visible=true").get_by_role("button")
    before = int(heart.inner_text().split()[-1])  # a heart with the count and no wording
    shot(page, "11-heading")
    heart.click()
    page.wait_for_function(f"document.querySelector(\"[class*='st-key-like-catalogue-']:not([hidden]) button\")?.innerText.trim().endsWith('{before + 1}')", timeout=10000)
    shot(page, "12-liked")
    page.get_by_text("Manager", exact=True).click()
    page.wait_for_timeout(1500)
    page.get_by_role("tab", name="Value").click()
    page.get_by_text("Likes from colleagues").first.wait_for(timeout=10000)
    assert tile(page, "Likes from colleagues") == "17"  # 16 scripted + the one just given


def test_omar_uploads_the_workflow_and_sees_the_sign_off_requests_that_were_sent(page):
    pick_person(page, "omar.k")
    upload(page, "2-good-workflow-omar")
    submit(page)
    page.get_by_text("Sign-offs from other teams").locator("visible=true").first.wait_for(timeout=10000)
    shot(page, "13-omar-signoffs")
    body = page.inner_text("body")
    assert "Sent to 3 people" in body and "IT Security" in body and "Finance Controller" in body and "Mock-up" in body


def test_a_new_person_or_role_starts_a_clean_view_and_the_product_is_called_ai_trust_hub(page):
    assert page.title() == "AI Trust Hub" and visible(page, "AI Trust Hub").count() == 1 and "Tool Gate" not in page.inner_text("body")
    pick_person(page, "omar.k (finance)")
    upload(page, "2-good-workflow-omar")
    submit(page)
    assert visible(page, "Result for the tool you just submitted").count() == 1 and tile(page, "Tools I built") == "3"
    pick_person(page, "priya.n (finance)")  # another person: none of Omar's screen comes along
    page.get_by_role("tab", name="Upload a tool").click()
    page.wait_for_timeout(800)
    assert visible(page, "Result for the tool you just submitted").count() == 0 and page.get_by_test_id("stFileUploaderFile").count() == 0
    shot(page, "15-clean-for-priya")
    pick_person(page, "omar.k (finance)")  # and back again: his upload is saved under his name, but the result is not on screen
    page.get_by_role("tab", name="Upload a tool").click()
    page.wait_for_timeout(800)
    assert visible(page, "Result for the tool you just submitted").count() == 0 and tile(page, "Tools I built") == "3"
    page.get_by_text("Manager", exact=True).click()  # another role
    page.get_by_role("heading", name="My team: finance").wait_for(timeout=10000)
    page.get_by_text("Builder", exact=True).click()
    page.get_by_role("heading", name="My tools: priya.n").wait_for(timeout=10000)
    page.get_by_role("tab", name="Upload a tool").click()
    page.wait_for_timeout(800)
    assert visible(page, "Result for the tool you just submitted").count() == 0 and page.get_by_test_id("stFileUploaderFile").count() == 0


def open_tool(page, name):
    """Pick a tool in the visible 'Open a tool' list by typing its name: the list is searchable, which is steadier than clicking an item."""
    page.wait_for_timeout(1500)  # let the page finish re-rendering first
    page.get_by_role("combobox", name="Open a tool").locator("visible=true").first.click()
    page.keyboard.type(name)
    page.keyboard.press("Enter")
    page.wait_for_timeout(1500)


def test_fix_guidance_shows_only_after_the_button_and_never_carries_over(page):
    upload(page, "5-bad-typescript-priya")
    submit(page)
    page.get_by_role("button", name="Suggest how to fix").click()
    visible(page, "Guidance only.").first.wait_for(timeout=10000)
    page.get_by_text("Manager", exact=True).click()  # a reviewer is not given the fix guide
    page.get_by_role("heading", name="My team: finance").wait_for(timeout=10000)
    open_tool(page, "journal-auto-poster")
    shot(page, "16-queue-no-fix-guide")
    assert visible(page, "How to fix (AI)").count() == 0 and visible(page, "Guidance only.").count() == 0 and page.get_by_role("button", name="Suggest how to fix").count() == 0
    page.get_by_text("Builder", exact=True).click()  # back as a builder: what was asked before is not on this screen
    page.get_by_role("heading", name="My tools: priya.n").wait_for(timeout=10000)
    page.get_by_role("tab", name="My tools").click()
    open_tool(page, "journal-auto-poster")
    assert visible(page, "How to fix (AI)").count() == 1 and visible(page, "Guidance only.").count() == 0
    page.get_by_role("button", name="Suggest how to fix").click()
    visible(page, "Guidance only.").first.wait_for(timeout=10000)
    open_tool(page, "vendor-payment-ageing")  # another tool, then back
    open_tool(page, "journal-auto-poster")
    assert visible(page, "Guidance only.").count() == 0 and page.get_by_role("button", name="Suggest how to fix").count() == 1
