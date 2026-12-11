import json
from pathlib import Path

from gate.agents.judge import INJECTION
from gate.agents.runner import AgentRunner
from gate.aiact.extract import PROMPT_VERSION, MockFacts, extract
from gate.aiact.models import Assessment, Result, SignOff, UseCase
from gate.aiact.pack import Pack
from gate.aiact.rules import cite, decide


class Assessor:
    def __init__(self, data_dir: Path, runner: AgentRunner) -> None:
        self.pack = Pack.load(data_dir)
        self._runner = runner
        self._mock = MockFacts.from_file(data_dir / "ai-act-pack" / "cases.yaml")
        self._people = set(json.loads((data_dir / "org.json").read_text())["people"])

    def assess(self, uc: UseCase, submission_id: str | None = None) -> Assessment:
        outcome, facts, dropped = extract(self._runner, self.pack, self._mock, uc, submission_id)
        missing = list(outcome.parsed.missing)  # type: ignore[attr-defined]
        injection = any(p.search(" ".join(uc.fields().values())) for p in INJECTION)
        terms = self.pack.domain_hits(" ".join(uc.fields().values()))
        verdict = decide(facts, missing, uc.profiles_people, injection, self.pack, terms)
        return Assessment(
            use_case_id=uc.id, verdict=verdict, facts=facts, dropped_facts=dropped, missing=missing, citations=cite(verdict, facts, self.pack),
            pack_version=self.pack.version, pack_status=self.pack.status, model=outcome.model, prompt_version=PROMPT_VERSION, source=outcome.source,
            tokens=outcome.input_tokens + outcome.output_tokens, cost_usd=outcome.cost_usd, injection_suspected=injection, domain_terms=terms,
        )

    def sign_off(self, record: Assessment, person: str, outcome: Result, reason: str) -> Assessment:
        """A named person decides. Anyone not in the organisation, and any empty reason, is refused; a case with no finding to confirm cannot be signed by accident."""
        if person not in self._people:
            raise ValueError(f"{person} is not a known person")
        if not reason.strip():
            raise ValueError("a sign-off needs a reason")
        if record.verdict.result == "not_high_risk" and not record.verdict.requires_human:
            raise ValueError("this assessment does not need a person's sign-off")
        return record.model_copy(update={"sign_off": SignOff(person=person, outcome=outcome, reason=reason.strip())})
