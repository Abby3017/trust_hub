import json

from conftest import DATA, ROOT, make_manifest
from gate.analyzers.code import MockCodeScanner
from gate.analyzers.secrets import MockSecretScanner
from gate.analyzers.skill import SkillScanner
from gate.analyzers.workflow import WorkflowWalker
from gate.intake import load_submission
from gate.models import Facts, Submission
from gate.pipeline import AnalysisPipeline
from gate.policy import load_policy
from gate.tools.toolbox import ToolBox, toolbox_factory

RAVI = ROOT / "demo_uploads" / "3-bad-python-ravi"  # declares only oracle-erp-read; reads the HR roster, posts outside, runs an UPDATE


def box_for(folder, **kw) -> ToolBox:
    policy = load_policy(DATA)
    sub = load_submission(folder)
    facts, _ = AnalysisPipeline([MockSecretScanner(), MockCodeScanner(policy), WorkflowWalker(policy), SkillScanner(policy)]).run(sub)
    return toolbox_factory(DATA)(sub, facts) if not kw else ToolBox(sub, facts, policy, {}, {}, **kw)


def text_box(text: str) -> ToolBox:
    return toolbox_factory(DATA)(Submission(manifest=make_manifest(type="code", language="python", entrypoint="q.py"), files={"q.py": text}), Facts())


def test_declared_vs_used_finds_the_system_the_manifest_does_not_declare():
    call = box_for(RAVI).run("declared_vs_used", "{}")
    out = call.output
    assert call.ok and out["declared"]["connectors"] == ["oracle-erp-read"]
    assert out["used_not_declared"] == [{"connector": "hr-roster-read", "location": "main.py:7"}]  # the HR roster, never declared
    assert {"host": "file-share.example.com", "location": "main.py:13"} in out["egress_not_declared"]
    assert {"write": "sql-write", "location": "main.py:17"} in out["writes_not_declared"]
    assert "uses hr-roster-read (main.py:7) but the manifest does not declare it" in out["summary"]


def test_declared_vs_used_is_quiet_when_everything_is_declared():
    out = box_for(ROOT / "demo_uploads" / "4-good-typescript-david").run("declared_vs_used", {}).output
    assert out["used_not_declared"] == [] and out["egress_not_declared"] == [] and out["writes_not_declared"] == []


def test_tables_touched_finds_the_table_an_update_changes():
    out = box_for(RAVI).run("tables_touched", {}).output
    assert out["writes"] == [{"table": "project_costs", "location": "main.py:17"}] and out["reads"] == []
    assert out["summary"] == "reads none; writes project_costs"


def test_tables_touched_tells_sql_from_ordinary_words():
    out = text_box('rows = db.execute(\"\"\"SELECT name, pay\n  FROM payroll.staff s JOIN cost_centres c ON c.id = s.cc\"\"\")\n# read everything from the roster\ndb.execute("DELETE FROM old_rows")\ndb.execute("INSERT INTO audit_log VALUES (1)")').run("tables_touched", {"file": "q.py"}).output
    assert {r["table"] for r in out["reads"]} == {"payroll.staff", "cost_centres"} and out["reads"][0]["location"] == "q.py:2"  # FROM is on line 2, and 'from the roster' in a comment is not SQL
    assert {r["table"] for r in out["writes"]} == {"old_rows", "audit_log"}  # DELETE FROM is a write, not a read


def test_tables_touched_rejects_a_file_that_is_not_in_the_tool():
    call = text_box("x = 1").run("tables_touched", {"file": "../../etc/passwd"})
    assert not call.ok and "no such file" in call.output["error"]


def test_lookup_rule_returns_the_law_and_the_policy_text():
    box = toolbox_factory(DATA)(load_submission(RAVI), Facts())
    law = box.run("lookup_rule", json.dumps({"id": "eu-01"})).output  # any case
    assert (law["kind"], law["pack"], law["status"], law["reference"]) == ("law", "EU GDPR", "draft", "GDPR Art. 44-46") and law["url"].startswith("https://")
    policy = box.run("lookup_rule", {"id": "CO-02"}).output
    assert (policy["kind"], policy["scope"], policy["status"]) == ("policy", "company", "draft") and "approved write process" in policy["requirement"]


def test_lookup_rule_for_an_unknown_id_lists_the_ones_that_exist():
    out = text_box("x = 1").run("lookup_rule", {"id": "XX-99"}).output
    assert out["found"] is False and {"EU-01", "UK-04", "CO-02", "PC-01"} <= set(out["known_ids"])


def test_bad_calls_fail_politely_and_are_counted():
    box = text_box("x = 1")
    assert not box.run("delete_everything", {}).ok  # not a tool
    assert not box.run("lookup_rule", "{not json").ok
    assert not box.run("lookup_rule", {}).ok  # id is required
    assert len(box.calls) == 3


def test_a_review_is_cut_off_after_the_call_limit():
    box = box_for(RAVI, max_calls=2)
    assert [box.run("declared_vs_used", {}).ok for _ in range(3)] == [True, True, False]
    assert "tool limit reached" in box.calls[-1].output["error"]


def test_replaying_a_call_gives_the_same_answer_and_does_not_count_it():
    box = box_for(RAVI)
    first = box.run("tables_touched", {})
    again = box.replay("tables_touched", first.args)
    assert again.output == first.output and len(box.calls) == 1  # pure tools: a cited call can be proven by running it again


def test_the_tools_are_described_to_the_model_as_functions():
    specs = text_box("x").specs()
    assert [s["function"]["name"] for s in specs] == ["declared_vs_used", "tables_touched", "lookup_rule"] and all(s["type"] == "function" for s in specs)
    assert specs[2]["function"]["parameters"]["required"] == ["id"]


def test_the_tool_schemas_follow_what_openai_requires_of_strict_tools():
    """Found by a live run: the SDK refuses to parse an answer when a tool is not strict (all properties required, none extra, no defaults)."""
    for spec in text_box("x").specs():
        fn = spec["function"]
        params = fn["parameters"]
        assert fn["strict"] is True and params["additionalProperties"] is False and params["required"] == list(params["properties"])
        assert not any("default" in p or "title" in p for p in params["properties"].values()) and "title" not in params
    tables = next(s for s in text_box("x").specs() if s["function"]["name"] == "tables_touched")["function"]["parameters"]
    assert tables["required"] == ["file"] and {"type": "null"} in tables["properties"]["file"]["anyOf"]  # optional became nullable
    assert text_box("x = 1").run("tables_touched", {"file": None}).ok  # and null still means every file
