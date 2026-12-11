from pathlib import Path

from gate.agents.advise import AdviceAgent
from gate.aiact.assess import Assessor
from gate.agents.compare import CompareAgent
from gate.agents.judge import AuditAgent
from gate.agents.log import AgentLog
from gate.agents.runner import AgentRunner, make_runner
from gate.agents.suite import AgentSuite
from gate.ai_review import AiReview, MockAiReviewer, Reviewer
from gate.analyzers.data_use import load_tables
from gate.analyzers.code import MockCodeScanner
from gate.analyzers.secrets import MockSecretScanner
from gate.analyzers.skill import SkillScanner
from gate.analyzers.workflow import WorkflowWalker
from gate.audit import AuditLog
from gate.db import connect
from gate.likes import LikeStore
from gate.pipeline import AnalysisPipeline
from gate.policy import load_policy
from gate.regions import load_packs
from gate.rules import DEFAULT_RULES
from gate.service import GateService
from gate.tools.toolbox import toolbox_factory
from gate.team_policy import load_policies
from gate.destinations.locate import DestinationInspector
from gate.tags.agent import MockTags, TaggingAgent
from gate.tags.vocabulary import load_vocabulary
from gate.similarity import SimilarityFinder
from gate.store import SubmissionStore
from gate.value import load_assumptions


def build_service(data_dir: Path, db_path: str, ai_review: bool = True, reviewer: Reviewer | None = None, agents: bool = True, agent_runner: AgentRunner | None = None, tagging: bool = True, live_dns: bool = False, ai_act: bool = True) -> tuple[GateService, SubmissionStore, AuditLog]:
    """Composition root: the only place that knows which concrete parts are plugged in."""
    policy = load_policy(data_dir)
    conn = connect(db_path)
    store, audit = SubmissionStore(conn), AuditLog(conn)
    pipeline = AnalysisPipeline([MockSecretScanner(), MockCodeScanner(policy), WorkflowWalker(policy), SkillScanner(policy)])
    ai = AiReview(reviewer or MockAiReviewer.from_file(data_dir / "mock_ai_review.json"), toolbox_factory(data_dir)) if ai_review else None
    suite = None
    if agents:  # the advisory AI agents: offline (cache, else mock) unless a live runner is passed in
        log = AgentLog(conn)
        runner = (agent_runner or make_runner(data_dir, offline=True)).with_log(log)
        suite = AgentSuite(runner, log, CompareAgent(runner), AdviceAgent(runner), AuditAgent(runner, log))
    tagger = None
    if tagging:  # the tagging agent changes decisions (through the law rules), so it sits outside the advisory suite; it logs its calls so the judge can audit them
        tag_runner = (agent_runner or make_runner(data_dir, offline=True)).with_log(AgentLog(conn))
        tagger = TaggingAgent(tag_runner, load_vocabulary(data_dir), MockTags.from_file(data_dir / "mock_tags.json"))
    destinations = DestinationInspector.from_data(policy, data_dir, live_dns=live_dns)  # DNS only when live_dns; the lookup runs in a locked-down child process
    assessor = None
    if ai_act and (data_dir / "ai-act-pack").exists():  # logs its calls so the judge can audit them; offline it uses cached answers only
        assessor = Assessor(data_dir, (agent_runner or make_runner(data_dir, offline=True)).with_log(AgentLog(conn)))
    return GateService(pipeline, DEFAULT_RULES, policy, load_packs(data_dir), load_policies(data_dir), store, audit, SimilarityFinder(), ai, suite, load_assumptions(data_dir) if (data_dir / "value_assumptions.json").exists() else None, LikeStore(conn), tagger, destinations, assessor, load_tables(data_dir)), store, audit
