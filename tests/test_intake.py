import pytest

from conftest import SUBMISSIONS
from gate.errors import IntakeError
from gate.intake import load_submission


def test_loads_manifest_and_artifact():
    sub = load_submission(SUBMISSIONS / "s1-finance-gl-cleaner")
    assert sub.manifest.name == "gl-extract-cleaner"
    assert "tool.yaml" not in sub.files
    assert "erp.northwind.example" in sub.artifact


def test_missing_manifest(tmp_path):
    with pytest.raises(IntakeError, match="missing tool.yaml"):
        load_submission(tmp_path)


def test_missing_artifact(tmp_path):
    (tmp_path / "tool.yaml").write_text("name: x\ntype: skill\nowner: a\nteam: b\npurpose: p\ndata_class: public\n")
    with pytest.raises(IntakeError, match="missing SKILL.md"):
        load_submission(tmp_path)


def test_code_tool_needs_entrypoint(tmp_path):
    (tmp_path / "tool.yaml").write_text("name: x\ntype: code\nowner: a\nteam: b\npurpose: p\ndata_class: public\n")
    with pytest.raises(IntakeError, match="entrypoint"):
        load_submission(tmp_path)
