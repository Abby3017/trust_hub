from typing import Literal

from pydantic import BaseModel, Field

Result = Literal["prohibited", "high_risk", "not_high_risk", "needs_human"]
FactName = Literal["annex_iii_point", "art5_practice", "profiles_people", "art6_3_condition", "annex_i_product"]
Missing = Literal["purpose", "affected_people", "decision_type", "domain"]


class UseCase(BaseModel):
    """What a person writes down about an AI system. Everything the assessment says must quote one of these fields."""

    id: str
    description: str
    purpose: str = ""
    users: str = ""
    affected_people: str = ""
    decision_type: str = ""
    data_used: list[str] = Field(default_factory=list)
    profiles_people: bool | None = None  # what the submitter declares; the text can contradict it

    def fields(self) -> dict[str, str]:
        out = {"description": self.description, "purpose": self.purpose, "users": self.users, "affected_people": self.affected_people, "decision_type": self.decision_type, "data_used": "; ".join(self.data_used)}
        return {k: v for k, v in out.items() if v}


class LlmFact(BaseModel):
    name: FactName
    value: str  # a point id (such as "4(a)"), a prohibition id (such as "5(1)(f)"), a condition letter, or "true"/"false"
    quote: str  # exact words from the use case
    confidence: Literal["high", "low"]


class LlmFacts(BaseModel):
    facts: list[LlmFact]
    missing: list[Missing] = Field(default_factory=list)  # what the use case does not say at all, so there is nothing to quote


class Fact(BaseModel):
    """A fact whose quote was found in the use case. Only these reach the rule engine."""

    name: FactName
    value: str
    quote: str
    field: str  # which field of the use case holds the quote
    confidence: Literal["high", "low"]


class Citation(BaseModel):
    ref: str  # for example "Annex III, point 4(a)"
    text: str  # the exact legal text from the pack
    quote: str | None = None  # the words of the use case that triggered it


class Verdict(BaseModel):
    result: Result
    basis: list[str]  # pack ids the result rests on, such as "4(a)", "5(1)(f)", "6(3)-profiling"
    human_reasons: list[str] = Field(default_factory=list)  # empty means no person must look at it

    @property
    def requires_human(self) -> bool:
        return self.result in ("prohibited", "needs_human") or bool(self.human_reasons)


class SignOff(BaseModel):
    person: str
    outcome: Result
    reason: str


class Assessment(BaseModel):
    """The decision record: enough to rebuild the answer and to see who owns it."""

    use_case_id: str
    verdict: Verdict
    facts: list[Fact]
    dropped_facts: int  # quotes the model gave that are not in the use case
    missing: list[str]
    citations: list[Citation]
    pack_version: str
    pack_status: str
    model: str
    prompt_version: str
    source: str  # live, cache or mock
    tokens: int = 0
    cost_usd: float | None = None
    injection_suspected: bool = False
    domain_terms: list[str] = Field(default_factory=list)  # Annex III area words found in the text
    sign_off: SignOff | None = None
