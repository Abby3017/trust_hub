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
    (tmp_path / "tool.yaml").write_text("name: x\ntype: skill\nowner: a\nteam: b\npurpose: p\ndata_class: public\nregions: [uk]\n")
    with pytest.raises(IntakeError, match="missing SKILL.md"):
        load_submission(tmp_path)


def test_code_tool_needs_entrypoint(tmp_path):
    (tmp_path / "tool.yaml").write_text("name: x\ntype: code\nowner: a\nteam: b\npurpose: p\ndata_class: public\nregions: [uk]\n")
    with pytest.raises(IntakeError, match="entrypoint"):
        load_submission(tmp_path)


@pytest.mark.parametrize("regions_line", ["", "regions: []\n"])
def test_a_tool_must_declare_where_it_will_be_used(tmp_path, regions_line):
    (tmp_path / "tool.yaml").write_text("name: x\ntype: skill\nowner: a\nteam: b\npurpose: p\ndata_class: public\n" + regions_line)
    with pytest.raises(IntakeError, match="region"):
        load_submission(tmp_path)


def test_every_sample_tool_declares_its_regions():
    from conftest import DATA

    folders = [*(DATA / "submissions").iterdir(), *(DATA / "catalogue_seed").iterdir()]
    assert len(folders) == 14 and all(load_submission(f).manifest.regions for f in folders)
