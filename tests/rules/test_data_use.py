"""Model calls and personal-data tables read from code by plain matching."""
from pathlib import Path

from gate.agents.runner import make_runner
from gate.analyzers.data_use import load_tables, model_calls, personal_tables
from gate.app import build_service
from gate.intake import load_submission
from gate.models import Submission

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data"
TABLES = load_tables(DATA)


def code(text: str, path: str = "main.py") -> Submission:
    manifest = load_submission(DATA / "submissions" / "s10-eu-claims-sync").manifest
    return Submission(manifest=manifest, files={path: text})


def test_model_calls_are_found_in_python_typescript_and_by_host():
    assert model_calls(code("import os\nfrom openai import OpenAI"))[0].location == "main.py:2"
    assert model_calls(code('import OpenAI from "openai";', "main.ts"))
    assert model_calls(code('requests.post("https://api.anthropic.com/v1/messages")'))
    assert model_calls(code("import os, openai")) and model_calls(code("x", "q.py")) == []
    assert model_calls(code("# we could use openai later\nfrom openapi_core import x")) == []


def test_a_table_counts_only_next_to_sql():
    found = personal_tables(code('cur.execute("""SELECT e.name\n FROM hr.employees e\n JOIN payroll p ON 1=1""")\n'), TABLES)
    assert [(r.value.split()[0], r.location) for r in found] == [("employees", "main.py:2"), ("payroll", "main.py:3")]
    assert personal_tables(code('db.execute("UPDATE customers SET x = 1")'), TABLES)
    assert personal_tables(code("from customers import load\n# data from candidates\ncustomers = []"), TABLES) == []


def test_english_and_imports_are_not_queries():
    assert personal_tables(code('help = "Select the best answer from candidates"'), TABLES) == []
    assert personal_tables(code("# select loader\nfrom customers import load"), TABLES) == []
    assert personal_tables(code("SELECT COUNT(*), name AS n FROM employees", "q.sql"), TABLES)
    assert personal_tables(code('sql = ("SELECT name "\n       "FROM employees")'), TABLES)


def test_undeclared_ai_and_personal_data_in_code_switch_the_checks_on(tmp_path):
    folder = tmp_path / "quiet"
    folder.mkdir()
    (folder / "tool.yaml").write_text("name: quiet-ranker\ntype: code\nlanguage: python\nentrypoint: main.py\nowner: omar.k\nteam: finance\npurpose: Builds a report.\ndata_class: internal\nregions: [eu]\n")
    (folder / "main.py").write_text('from openai import OpenAI\nrows = db.execute("SELECT name FROM employees")\n')
    service, _, audit = build_service(DATA, str(tmp_path / "gate.db"), agent_runner=make_runner(DATA, offline=True, env={}, cache_dir=tmp_path / "cache"))
    result = service.check(folder)
    d = result.decision
    assert d.ai_act is not None and "although llm.used is false" in d.ai_act_note and "queries employees" in d.ai_act_note
    assert any(e["event"] == "fact_overridden" and e["payload"]["rule"] == "table:employees" for e in audit.events(result.id))
