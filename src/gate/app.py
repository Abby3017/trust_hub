from pathlib import Path

from gate.ai_review import AiReview, MockAiReviewer, Reviewer
from gate.analyzers.code import MockCodeScanner
from gate.analyzers.secrets import MockSecretScanner
from gate.analyzers.skill import SkillScanner
from gate.analyzers.workflow import WorkflowWalker
from gate.audit import AuditLog
from gate.db import connect
from gate.pipeline import AnalysisPipeline
from gate.policy import load_policy
from gate.regions import load_packs
from gate.rules import DEFAULT_RULES
from gate.service import GateService
from gate.team_policy import load_policies
from gate.similarity import SimilarityFinder
from gate.store import SubmissionStore


def build_service(data_dir: Path, db_path: str, ai_review: bool = True, reviewer: Reviewer | None = None) -> tuple[GateService, SubmissionStore, AuditLog]:
    """Composition root: the only place that knows which concrete parts are plugged in."""
    policy = load_policy(data_dir)
    conn = connect(db_path)
    store, audit = SubmissionStore(conn), AuditLog(conn)
    pipeline = AnalysisPipeline([MockSecretScanner(), MockCodeScanner(policy), WorkflowWalker(policy), SkillScanner(policy)])
    ai = AiReview(reviewer or MockAiReviewer.from_file(data_dir / "mock_ai_review.json")) if ai_review else None
    return GateService(pipeline, DEFAULT_RULES, policy, load_packs(data_dir), load_policies(data_dir), store, audit, SimilarityFinder(), ai), store, audit
