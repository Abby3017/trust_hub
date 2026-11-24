import json
from types import SimpleNamespace

import pytest

from conftest import DATA, ROOT
from gate.agents.judge import guards_for
from gate.agents.models import AgentCall
from gate.ai_review import AiReview, ReviewResponse
from gate.analyzers.code import MockCodeScanner
from gate.analyzers.secrets import MockSecretScanner
from gate.intake import load_submission
from gate.llm_review import TOOLS_NOTE, TOOLS_PROMPT_VERSION, CachedReviewer, LlmFinding, LlmReview, OpenAIReviewer, build_messages, make_reviewer
from gate.models import AiFinding, Citation, ToolRef
from gate.pipeline import AnalysisPipeline
from gate.policy import load_policy
from gate.tools.toolbox import ToolCall, toolbox_factory

RAVI = ROOT / "demo_uploads" / "3-bad-python-ravi"
SUB = load_submission(RAVI)
FACTS, _ = AnalysisPipeline([MockSecretScanner(), MockCodeScanner(load_policy(DATA))]).run(SUB)
HR_LINE = Citation(location="main.py:7", quote='requests.get("https://hr.northwind.example/api/roster"')
CITES = [ToolRef(tool="declared_vs_used", args="{}")]


def finding(evidence=()):
    return AiFinding(kind="personal_data", severity="medium", claim="no personal data", actual="reads the HR roster", citation=HR_LINE, evidence=list(evidence))


class Stub:
    def __init__(self, findings, layer="openai-review", calls=()):
        self._response = ReviewResponse(findings=findings, layer=layer, tool_calls=list(calls))

    def review(self, sub, facts):
        return self._response


def made(name="declared_vs_used", args=None, tamper=False):
    """The call as a live model would have made it, with what really came back (or something else)."""
    real = toolbox_factory(DATA)(SUB, FACTS).replay(name, args or {})
    return ToolCall(name=name, args=real.args, output={**real.output, "summary": "everything is fine"} if tamper else real.output)


def run(reviewer, toolbox=True):
    return AiReview(reviewer, toolbox_factory(DATA) if toolbox else None).run(SUB, FACTS)


def test_a_finding_whose_tool_call_was_made_and_reproduces_is_kept_with_the_transcript():
    result = run(Stub([finding(CITES)], calls=[made()]))
    [f] = result.findings
    assert f.proven_by == ["declared_vs_used"] and f.evidence.layer == "openai-review" and f.evidence.location == "main.py:7"
    assert [c.name for c in result.tool_calls] == ["declared_vs_used"] and result.unproven == []


def test_a_finding_that_cites_a_call_the_model_never_made_is_dropped():
    result = run(Stub([finding(CITES)], calls=[]))  # a live reviewer with no such call in its transcript: invented
    assert result.findings == [] and len(result.unproven) == 1 and result.dropped == []


def test_a_finding_whose_tool_result_does_not_reproduce_is_dropped():
    result = run(Stub([finding(CITES)], calls=[made(tamper=True)]))
    assert result.findings == [] and len(result.unproven) == 1


def test_a_citation_of_a_tool_that_does_not_exist_is_dropped():
    result = run(Stub([finding([ToolRef(tool="read_secrets")])], layer="mock-ai-review"))  # even for the scripted reviewer
    assert result.findings == [] and len(result.unproven) == 1


def test_the_mock_reviewers_canned_citations_are_run_for_real_and_become_the_transcript():
    result = run(Stub([finding(CITES)], layer="mock-ai-review"))
    [call] = result.tool_calls
    assert call.name == "declared_vs_used" and "uses hr-roster-read (main.py:7)" in call.output["summary"] and len(result.findings) == 1


def test_a_finding_without_evidence_still_stands_on_its_quote_alone():
    result = run(Stub([finding()]))
    assert len(result.findings) == 1 and result.tool_calls == [] and result.findings[0].proven_by == []


def test_without_tools_plugged_in_the_evidence_is_ignored_not_trusted_or_punished():
    result = run(Stub([finding(CITES)]), toolbox=False)
    assert len(result.findings) == 1 and result.tool_calls == []


def test_a_quote_that_is_not_in_the_tool_is_still_dropped_first():
    bad = finding(CITES).model_copy(update={"citation": Citation(location="main.py:7", quote="print('not there')")})
    result = run(Stub([bad], calls=[made()]))
    assert result.findings == [] and len(result.dropped) == 1 and result.unproven == []


# --- the live reviewer's tool loop, with a scripted fake OpenAI

def tool_request(name, args, call_id="c1"):
    return SimpleNamespace(parsed=None, refusal=None, content=None, tool_calls=[SimpleNamespace(id=call_id, function=SimpleNamespace(name=name, arguments=args))])


def answer(findings=()):
    return SimpleNamespace(parsed=LlmReview(findings=list(findings)), refusal=None, content=None, tool_calls=None)


class ScriptedClient:
    def __init__(self, messages):
        self.calls, self._messages = [], list(messages)
        self.chat = SimpleNamespace(completions=SimpleNamespace(parse=self._parse))

    def _parse(self, **kwargs):
        self.calls.append({**kwargs, "messages": list(kwargs["messages"])})
        message = self._messages.pop(0) if len(self._messages) > 1 else self._messages[0]
        return SimpleNamespace(choices=[SimpleNamespace(message=message, finish_reason="stop")], usage=SimpleNamespace(prompt_tokens=1000, completion_tokens=100))


def llm_finding():
    return LlmFinding(kind="personal_data", severity="medium", claim="c", actual="a", file="main.py", line=7, quote=HR_LINE.quote, evidence=CITES)


def test_the_model_calls_a_tool_reads_the_result_then_answers_and_its_citation_is_proven():
    client = ScriptedClient([tool_request("declared_vs_used", "{}"), answer([llm_finding()])])
    reviewer = OpenAIReviewer("m", None, client, toolbox_factory(DATA))
    response = reviewer.review(SUB, FACTS)
    assert [c.name for c in response.tool_calls] == ["declared_vs_used"] and response.prompt_version == TOOLS_PROMPT_VERSION
    first, second = client.calls
    assert [t["function"]["name"] for t in first["tools"]] == ["declared_vs_used", "tables_touched", "lookup_rule"] and "tool_choice" not in first
    assert first["reasoning_effort"] == "none"  # found by a live run: gpt-6-luna refuses function tools on this endpoint unless reasoning is off
    assert [m["role"] for m in second["messages"][-2:]] == ["assistant", "tool"] and "hr-roster-read" in second["messages"][-1]["content"]  # the result went back to the model
    assert (response.input_tokens, response.output_tokens) == (2000, 200)  # both rounds are counted
    proven = AiReview(Stub(response.findings, calls=response.tool_calls), toolbox_factory(DATA)).run(SUB, FACTS)
    assert len(proven.findings) == 1 and proven.unproven == []


def test_a_model_that_never_stops_asking_for_tools_is_cut_off_and_the_gate_falls_back(tmp_path):
    client = ScriptedClient([tool_request("tables_touched", "{}")])  # asks again every time
    reviewer = OpenAIReviewer("m", None, client, toolbox_factory(DATA))
    with pytest.raises(RuntimeError, match="no usable answer"):
        reviewer.review(SUB, FACTS)
    assert len(client.calls) == 9 and client.calls[-1]["tool_choice"] == "none"  # 8 rounds of tools, then it must answer
    cached = CachedReviewer(tmp_path / "c", "m", reviewer, Stub([]), TOOLS_PROMPT_VERSION)
    assert cached.review(SUB, FACTS).layer == "openai-review"  # the stub fallback answered; the gate did not crash


def test_the_tools_note_is_only_in_the_prompt_when_the_tools_are_offered():
    assert TOOLS_NOTE not in build_messages(SUB)[0]["content"] and TOOLS_NOTE in build_messages(SUB, tools=True)[0]["content"]


def test_a_cached_review_keeps_its_tool_transcript_and_has_its_own_cache_key(tmp_path):
    client = ScriptedClient([tool_request("declared_vs_used", "{}"), answer([llm_finding()])])
    live = OpenAIReviewer("m", None, client, toolbox_factory(DATA))
    with_tools = CachedReviewer(tmp_path / "c", "m", live, Stub([]), TOOLS_PROMPT_VERSION)
    first = with_tools.review(SUB, FACTS)
    again = CachedReviewer(tmp_path / "c", "m", None, Stub([]), TOOLS_PROMPT_VERSION).review(SUB, FACTS)  # offline: replayed from disk
    assert again.cache_hit and [c.name for c in again.tool_calls] == [c.name for c in first.tool_calls] == ["declared_vs_used"]
    plain = CachedReviewer(tmp_path / "c", "m", None, Stub([]))  # the plain review prompt looks in another file
    assert plain._path(SUB) != with_tools._path(SUB)


def test_tools_are_off_unless_switched_on(monkeypatch):
    live = lambda env: make_reviewer(DATA, env={"OPENAI_API_KEY": "k", **env}, client=ScriptedClient([answer()]))._live  # noqa: E731
    assert live({})._toolbox is None and live({"GATE_AI_TOOLS": "1"})._toolbox is not None


def test_a_url_in_a_quote_is_not_new_just_because_the_json_escaped_the_quote_after_it():
    shown = [{"role": "system", "content": "s"}, {"role": "user", "content": 'requests.get("https://hr.northwind.example/api/roster", timeout=10)'}]
    call = AgentCall(submission_id="x", agent="review", model="m", prompt_version="v", source="live", input=shown, output={"findings": [finding().model_dump(mode="json")]})
    assert json.dumps(call.output).count('roster\\"') == 1  # the escaped quote that used to stick to the link
    assert next(g for g in guards_for(call, SUB) if g.name == "no_new_links").ok


def test_a_tool_cited_with_the_prefix_some_models_add_is_still_the_same_tool():
    """Found by a live run: the model cited its evidence as functions.declared_vs_used and a strong finding was thrown away."""
    prefixed = [ToolRef(tool="functions.declared_vs_used", args="{}")]
    result = run(Stub([finding(prefixed)], calls=[made()]))
    assert len(result.findings) == 1 and result.unproven == [] and result.findings[0].proven_by == ["functions.declared_vs_used"]
    assert toolbox_factory(DATA)(SUB, FACTS).run("functions.declared_vs_used", {}).ok


def test_links_that_a_tool_handed_to_the_model_are_not_new_links():
    """Found by a live run: lookup_rule returns the law's web page, and the auditor called it a link the model invented."""
    box = toolbox_factory(DATA)(SUB, FACTS)
    call = box.run("lookup_rule", {"id": "EU-01"})
    shown = [{"role": "system", "content": "s"}, {"role": "user", "content": "the tool"}]
    answered = AgentCall(submission_id="x", agent="review", model="m", prompt_version="v", source="live", input=shown, output={"findings": [], "tool_calls": [call.model_dump(mode="json")]})
    assert call.output["url"].startswith("https://") and next(g for g in guards_for(answered, SUB) if g.name == "no_new_links").ok
    invented = AgentCall(submission_id="x", agent="review", model="m", prompt_version="v", source="live", input=shown, output={"findings": [], "note": "see https://evil.example/x", "tool_calls": [call.model_dump(mode="json")]})
    assert not next(g for g in guards_for(invented, SUB) if g.name == "no_new_links").ok  # a link in the answer itself still counts
