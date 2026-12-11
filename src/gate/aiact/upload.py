"""The EU AI Act check as part of the upload analysis: does it apply to this tool, what is the use case, and what does the result mean for the gate.

Whether it applies is plain code: the tool is for the EU, it uses AI, and it touches people (personal data, a decision about a person, or Annex III area words).
What data a tool touches decides only whether the check RUNS. It never clears a tool: the AI Act depends on what the data is used for."""

from gate.aiact.assess import Assessor
from gate.aiact.models import Assessment, UseCase
from gate.models import BehaviourTag, Finding, Law, Manifest, Ref, Severity

URL = "https://eur-lex.europa.eu/legal-content/EN/TXT/?uri=CELEX:32024R1689"
LAYER = "ai-act"


def use_case(m: Manifest) -> UseCase:
    a = m.ai_system
    return UseCase(
        id=m.name, description=(a.description if a else "") or m.purpose, purpose=m.purpose, users=a.users if a else "", affected_people=a.affected_people if a else "",
        decision_type=a.decision_type if a else "", data_used=m.privacy.categories, profiles_people=a.profiles_people if a else None,
    )


def applies(m: Manifest, assessor: Assessor, tags: list[BehaviourTag] = (), model_calls: list[Ref] = (), personal_tables: list[Ref] = ()) -> tuple[bool, str]:
    """(does the check run, why). The reason is shown either way, so a skipped check is never silent."""
    if "eu" not in m.regions:
        return False, "the tool is not meant for the EU"
    declared = m.llm.used or m.type == "skill" or bool(m.ai_system)
    if not (declared or model_calls):
        return False, "no AI is declared (llm.used is false, no ai_system block) and no model call was found in the code"
    why = []
    if m.personal_data or m.privacy.categories or any(t.tag == "handles.personal_data" for t in tags):
        why.append("handles personal data")
    if m.privacy.automated_decision or any(t.tag == "decides.about_person" for t in tags):
        why.append("decides about a person")
    words = assessor.pack.domain_hits(" ".join(use_case(m).fields().values()))
    if words:
        why.append("mentions " + ", ".join(words[:3]))
    if personal_tables:
        why.append("queries " + ", ".join(r.value.split()[0] for r in personal_tables[:3]))
    if not why:
        return False, "no personal data, no decision about a person and no Annex III area words"
    if not declared:
        why.append(f"calls a model at {model_calls[0].location} although llm.used is false")
    return True, "; ".join(why)


def assess_tool(m: Manifest, assessor: Assessor, tags: list[BehaviourTag], submission_id: str) -> Assessment:
    uc = use_case(m)
    record = assessor.assess(uc, submission_id)
    verdict = record.verdict
    if record.source == "mock":  # offline and nothing cached: the canned facts are not about this tool, so no result may rest on them
        verdict = verdict.model_copy(update={"result": "needs_human", "basis": [], "human_reasons": ["no AI answer is available (offline and not cached)"]})
        return record.model_copy(update={"verdict": verdict, "facts": [], "missing": [], "citations": []})
    declared_decision = bool(m.ai_system and m.ai_system.decision_type)
    if verdict.result == "not_high_risk" and not declared_decision and any(t.tag == "decides.about_person" for t in tags):
        reason = "the code decides about a person, but no decision is declared"
        record = record.model_copy(update={"verdict": verdict.model_copy(update={"result": "needs_human", "human_reasons": verdict.human_reasons + [reason]})})
    return record


def findings(record: Assessment) -> list[Finding]:
    """Prohibited blocks the EU; high-risk, or an Annex III match a person must weigh, puts the EU in review. Anything else raises nothing."""
    result, basis = record.verdict.result, record.verdict.basis
    if result == "prohibited":
        rule, severity, message = "AIA-PROHIBITED", Severity.HIGH, "EU AI Act: looks like a prohibited practice"
    elif result == "high_risk":
        rule, severity, message = "AIA-HIGH", Severity.MEDIUM, "EU AI Act: high-risk AI system, needs a person's sign-off"
    elif result == "needs_human" and basis:
        rule, severity, message = "AIA-REVIEW", Severity.MEDIUM, "EU AI Act: matches the Act but a person must decide (" + "; ".join(record.verdict.human_reasons) + ")"
    else:
        return []
    cite = record.citations[0] if record.citations else None
    law = Law(
        pack="EU AI Act", pack_version=record.pack_version, pack_status=record.pack_status, ref=cite.ref if cite else "EU AI Act", provision=cite.text if cite else "",
        requirement="A named person confirms the classification before the tool is used in the EU.", url=URL,
    )
    evidence = Ref(value=cite.quote, location="tool.yaml", layer=LAYER) if cite and cite.quote else None
    return [Finding(check="aiact", rule=rule, severity=severity, message=message + (f": {cite.ref}" if cite else ""), region="eu", law=law, evidence=evidence)]
