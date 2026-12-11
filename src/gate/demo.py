"""Sample data and scripted state for the recorded demo. Usage and fork numbers here are SAMPLE data, not measurements."""
import io
import tempfile
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field

from gate.app import build_service
from gate.llm_review import make_reviewer
from gate.intake import load_submission
from gate.models import AiSystem, Value, Decision, Manifest, SimilarTool, SimilarVerdict
from gate.service import CheckResult, GateService
from gate.store import StoredSubmission
from gate.value import Usage

DEMO_APPROVED = ["s4-timesheet-anomaly", "s7-board-pack-summariser"]  # reviewed and approved in the scripted state
DEMO_REJECTED = ["s5-cost-report-emailer"]  # blocked, then rejected
# SAMPLE: colleagues who like each seed tool after a reset, so the demo shows likes. Real likes come from the Like button.
DEMO_LIKES = {
    "gl-cleaner": ["omar.k", "aiko.t", "ravi.p", "sofia.l", "priya.n"],
    "vendor-payment-ageing": ["omar.k", "sofia.l", "lena.h"],
    "board-brief-writer": ["priya.n", "david.c"],
    "timesheet-hours-checker": ["lena.h", "maria.s"],
    "sharepoint-weekly-digest": ["david.c", "aiko.t", "maria.s", "sofia.l"],
}
SEVERITY_ORDER = ["Blocker", "High", "Medium", "Low", "Info"]


class Person(BaseModel):
    team: str
    role: Literal["builder", "manager"]


class Fork(BaseModel):
    by: str
    team: str
    note: str
    status: str


class Activity(BaseModel):
    runs_30d: int = 0
    live_weeks: float | None = None  # sample: how long it has been live, so the value dashboard has history
    teams_using: dict[str, int] = Field(default_factory=dict)
    forks: list[Fork] = Field(default_factory=list)


class MockActivity(BaseModel):
    people: dict[str, Person]
    activity: dict[str, Activity] = Field(default_factory=dict)

    def of(self, tool_name: str) -> Activity:
        return self.activity.get(tool_name, Activity())


class Desk(BaseModel):
    label: str
    person: str
    covers: str


class SignoffRequest(BaseModel):
    desk: str
    person: str
    status: Literal["sent", "waiting", "approved"]
    when: str
    because: str  # why this team is asked
    ai: str  # what the AI audit found that led to it


class ToolSignoffs(BaseModel):
    headline: str
    requests: list[SignoffRequest]


class MockSignoffs(BaseModel):
    """MOCK-UP: scripted sign-off requests to other teams. Nothing reads these to decide anything, and nothing is sent."""

    desks: dict[str, Desk]
    tools: dict[str, ToolSignoffs] = Field(default_factory=dict)

    def of(self, tool_name: str) -> ToolSignoffs | None:
        return self.tools.get(tool_name)


def load_signoffs(data_dir: Path) -> MockSignoffs:
    return MockSignoffs.model_validate_json((data_dir / "mock_signoffs.json").read_text())


def usage_from(mock: MockActivity) -> dict[str, Usage]:
    return {name: Usage(runs_30d=a.runs_30d, live_weeks=a.live_weeks) for name, a in mock.activity.items()}


def load_mock(data_dir: Path) -> MockActivity:
    return MockActivity.model_validate_json((data_dir / "mock_activity.json").read_text())


def display_status(item: StoredSubmission) -> str:
    if item.status == "approved":
        return "Approved"
    if item.status == "rejected":
        return "Rejected"
    return "Blocked" if item.decision.block_reason else "In review"


def finding_counts(decision: Decision) -> str:
    counts = {label: sum(f.severity.label == label for f in decision.findings) for label in SEVERITY_ORDER}
    return " · ".join(f"{n} {label}" for label, n in counts.items() if n) or "none"


DEMO_REVIEWER = "maria.s"  # the analytics manager; decisions need a person on the roster


def reset_demo(data_dir: Path, db_path: Path) -> dict[str, str]:
    """Delete the demo database and rebuild it: the seed catalogue approved, every sample submission checked, a few reviewed."""
    db_path.unlink(missing_ok=True)
    service, store, _ = build_service(data_dir, str(db_path), reviewer=make_reviewer(data_dir, offline=True))  # offline: cache, else mock; no network
    service.seed(data_dir / "catalogue_seed")
    checked = {p.name: service.check(p) for p in sorted((data_dir / "submissions").iterdir()) if p.is_dir()}
    for name in DEMO_APPROVED:
        service.review(checked[name].id, "approved", DEMO_REVIEWER, "scripted demo state")
    for name in DEMO_REJECTED:
        service.review(checked[name].id, "rejected", DEMO_REVIEWER, "scripted demo state")
    ids = {i.manifest.name: i.id for i in store.catalogue()}
    for tool, people in DEMO_LIKES.items():
        for person in people:
            service.like(ids[tool], person)
    return {item.manifest.name: display_status(item) for item in store.all()}


@contextmanager
def _folder(files: dict[str, bytes]) -> Iterator[Path]:
    """Uploaded files -> a temporary submission folder. Only the file's own name is used, so a name can never escape it."""
    with tempfile.TemporaryDirectory() as tmp:
        for name, data in files.items():
            (Path(tmp) / Path(name).name).write_bytes(data)
        yield Path(tmp)


def with_value(files: dict[str, bytes], value: Value | None, current: Value | None) -> dict[str, bytes]:
    """The upload with the builder's savings claim written into its tool.yaml (or taken out of it). Untouched when nothing changed, so the file keeps its comments."""
    if value == current:
        return files
    out = dict(files)
    for name, data in files.items():
        if Path(name).name == "tool.yaml":
            doc = yaml.safe_load(data) or {}
            doc.pop("value", None)
            if value is not None:
                doc["value"] = value.model_dump()
            out[name] = yaml.safe_dump(doc, sort_keys=False).encode()
    return out


def with_ai_system(files: dict[str, bytes], answers: AiSystem | None, current: AiSystem | None) -> dict[str, bytes]:
    """The upload with the builder's EU AI Act answers written into its tool.yaml. Untouched when nothing changed."""
    if answers == current:
        return files
    out = dict(files)
    for name, data in files.items():
        if Path(name).name == "tool.yaml":
            doc = yaml.safe_load(data) or {}
            doc.pop("ai_system", None)
            if answers is not None:
                doc["ai_system"] = answers.model_dump(exclude_defaults=True)
            out[name] = yaml.safe_dump(doc, sort_keys=False).encode()
    return out


def preview_upload(files: dict[str, bytes]) -> Manifest:
    with _folder(files) as folder:
        return load_submission(folder).manifest


def similar_upload(service: GateService, files: dict[str, bytes]) -> tuple[Manifest, list[SimilarTool]]:
    """Before pushing: what is already in the catalogue? Records nothing."""
    with _folder(files) as folder:
        return service.similar(folder)


def compare_upload(service: GateService, files: dict[str, bytes]) -> tuple[Manifest, list[SimilarTool], list[SimilarVerdict]]:
    """Before pushing: similar tools and the compare agent's read of them. Saves no submission."""
    with _folder(files) as folder:
        return service.compare(folder)


def submit_upload(service: GateService, files: dict[str, bytes]) -> CheckResult:
    with _folder(files) as folder:
        return service.check(folder)


def failed_checks(decision: Decision) -> str:
    """Which checks failed, for the review screens."""
    return ", ".join(c.name for c in decision.checks() if c.status == "Failed") or "none"


def tool_zip(item: StoredSubmission) -> tuple[str, bytes]:
    """The tool as submitted: its files plus a tool.yaml rebuilt from the manifest. Returns (file name, zip bytes)."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("tool.yaml", yaml.safe_dump(item.manifest.model_dump(mode="json", exclude_defaults=True), sort_keys=False))
        for name, text in item.files.items():
            z.writestr(name, text)
    return f"{item.manifest.name}-v{item.manifest.version}.zip", buffer.getvalue()
