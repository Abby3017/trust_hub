from dataclasses import dataclass

from gate.agents.advise import AdviceAgent
from gate.agents.compare import CompareAgent
from gate.agents.judge import AuditAgent
from gate.agents.log import AgentLog
from gate.agents.runner import AgentRunner


@dataclass
class AgentSuite:
    """The advisory AI agents and their shared runner and call log. None of them changes a decision."""

    runner: AgentRunner
    log: AgentLog
    compare: CompareAgent
    advise: AdviceAgent
    judge: AuditAgent
