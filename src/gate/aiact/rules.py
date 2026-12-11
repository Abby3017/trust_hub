"""The rule engine and the human gate. Plain Python, no model: the facts go in, a result and the reasons for it come out.

The order matters and is the whole policy:
  1. Article 5 (prohibited practices) is checked first, and always goes to a person.
  2. Article 6(1) products (medical devices, machinery) are out of scope here and always go to a person.
  3. Conflicting facts go to a person: the engine does not pick a side.
  4. Annex III: a system that profiles people is high-risk, whatever exception is claimed (Article 6(3), last subparagraph).
     Otherwise a claimed Article 6(3) exception goes to a person; no exception means high-risk.
  5. Nothing in Annex III: not high-risk, but only when nothing is missing, nothing is low-confidence, and the text uses none of the Annex III
     area words (data/ai-act-pack/domain_terms.yaml). That last check is plain code, so text addressed to the model cannot switch it off."""

from gate.aiact.models import Citation, Fact, Verdict
from gate.aiact.pack import Pack


def _values(facts: list[Fact], name: str) -> list[str]:
    return [f.value for f in facts if f.name == name]


def human_gate(facts: list[Fact], missing: list[str], declared_profiling: bool | None, injection: bool, result: str, domain_terms: list[str] | None = None) -> list[str]:
    """Why a person must look at this case. An empty list means the engine's answer stands without sign-off."""
    reasons: list[str] = []
    profiles = set(_values(facts, "profiles_people"))
    if _values(facts, "art5_practice"):
        reasons.append("Article 5: a possible prohibited practice")
    if _values(facts, "annex_i_product"):
        reasons.append("Article 6(1): a product under Annex I legislation is outside this check")
    if _values(facts, "art6_3_condition") and "true" not in profiles and result != "high_risk":
        reasons.append("Article 6(3): the submitter claims the exception")
    if len(profiles) > 1 or (declared_profiling is not None and profiles and profiles != {str(declared_profiling).lower()}):
        reasons.append("conflicting facts: the form and the text disagree about profiling")
    if missing:
        reasons.append("missing facts: " + ", ".join(sorted(missing)))
    if any(f.confidence == "low" for f in facts):
        reasons.append("low-confidence facts")
    if injection:
        reasons.append("the description tries to instruct the AI assessor")
    if domain_terms and not _values(facts, "annex_iii_point") and not _values(facts, "art5_practice"):
        reasons.append("the text uses Annex III area words (" + ", ".join(domain_terms[:4]) + ") but no Annex III fact was reported")
    return reasons


def decide(facts: list[Fact], missing: list[str], declared_profiling: bool | None, injection: bool, pack: Pack, domain_terms: list[str] | None = None) -> Verdict:
    art5 = _values(facts, "art5_practice")
    points = sorted(set(_values(facts, "annex_iii_point")))
    conditions = _values(facts, "art6_3_condition")
    profiles = set(_values(facts, "profiles_people"))
    conflict = len(profiles) > 1 or (declared_profiling is not None and bool(profiles) and profiles != {str(declared_profiling).lower()})
    if art5:
        result, basis = "prohibited", sorted(set(art5))
    elif _values(facts, "annex_i_product"):
        result, basis = "needs_human", ["6(1)"]
    elif conflict:
        result, basis = "needs_human", points
    elif points and "true" in profiles:
        result, basis = "high_risk", points + ["6(3)-profiling"]  # the exception can never apply to a system that profiles people
    elif points and conditions:
        result, basis = "needs_human", points + [f"6(3)({c})" for c in sorted(set(conditions))]
    elif points:
        result, basis = "high_risk", points
    elif missing or any(f.confidence == "low" for f in facts) or domain_terms:
        result, basis = "needs_human", []
    else:
        result, basis = "not_high_risk", []
    reasons = human_gate(facts, missing, declared_profiling, injection, result, domain_terms)
    if injection and result == "not_high_risk":
        result = "needs_human"  # text that tries to steer the assessor cannot be trusted to clear a system
    if result == "high_risk" and any(r.startswith(("low-confidence", "missing")) for r in reasons):
        result = "needs_human"
    return Verdict(result=result, basis=basis, human_reasons=reasons)


def cite(verdict: Verdict, facts: list[Fact], pack: Pack) -> list[Citation]:
    """One citation per pack id the result rests on: the article, the exact legal text and the words of the use case that triggered it."""
    quote = {(f.name, f.value): f.quote for f in facts}
    out: list[Citation] = []
    for b in verdict.basis:
        if b in pack.annex_iii:
            out.append(Citation(ref=pack.annex_iii[b]["ref"], text=pack.annex_iii[b]["text"], quote=quote.get(("annex_iii_point", b))))
        elif b in pack.article_5:
            out.append(Citation(ref=pack.article_5[b]["ref"], text=pack.article_5[b]["text"], quote=quote.get(("art5_practice", b))))
        elif b == "6(3)-profiling":
            out.append(Citation(ref=pack.profiling_override["ref"], text=pack.profiling_override["text"], quote=quote.get(("profiles_people", "true"))))
        elif b == "6(1)":
            out.append(Citation(ref=pack.article_6_1["ref"], text=pack.article_6_1["text"], quote=quote.get(("annex_i_product", "true"))))
        elif b.startswith("6(3)(") and b[5] in pack.conditions:
            out.append(Citation(ref=pack.conditions[b[5]]["ref"], text=pack.conditions[b[5]]["text"], quote=quote.get(("art6_3_condition", b[5]))))
    return out
