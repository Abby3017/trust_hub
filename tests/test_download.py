import io
import zipfile

import yaml

from conftest import DATA, ROOT, SUBMISSIONS
from gate.demo import failed_checks, submit_upload, tool_zip
from gate.intake import load_submission


def stored(parts, name):
    service, store, _ = parts
    return store.get(service.check(SUBMISSIONS / name).id)


def test_the_zip_holds_the_tool_files_and_a_rebuilt_tool_yaml(parts):
    item = stored(parts, "s8-hr-case-summariser")
    name, data = tool_zip(item)
    z = zipfile.ZipFile(io.BytesIO(data))
    assert name == "hr-case-summariser-v1.0.zip" and sorted(z.namelist()) == ["SKILL.md", "tool.yaml"]
    assert z.read("SKILL.md").decode() == item.files["SKILL.md"]
    assert yaml.safe_load(z.read("tool.yaml"))["name"] == "hr-case-summariser"


def test_the_download_is_a_tool_you_can_submit_again(parts, tmp_path):
    item = stored(parts, "s4-timesheet-anomaly")  # declares regions, privacy and an LLM, so the round trip covers nested fields
    _, data = tool_zip(item)
    zipfile.ZipFile(io.BytesIO(data)).extractall(tmp_path)
    assert load_submission(tmp_path).manifest == item.manifest


def test_every_sample_tool_can_be_downloaded(parts):
    service, store, _ = parts
    service.seed(DATA / "catalogue_seed")
    for folder in sorted((DATA / "submissions").iterdir()):
        service.check(folder)
    for item in store.all():
        _, data = tool_zip(item)
        assert "tool.yaml" in zipfile.ZipFile(io.BytesIO(data)).namelist()


def test_failed_checks_say_which_of_the_four_failed(parts):
    service = parts[0]
    bad_python = submit_upload(service, {p.name: p.read_bytes() for p in (ROOT / "demo_uploads" / "3-bad-python-david").iterdir()})
    priya_bad = submit_upload(service, {p.name: p.read_bytes() for p in (ROOT / "demo_uploads" / "5-bad-typescript-priya").iterdir()})
    good = submit_upload(service, {p.name: p.read_bytes() for p in (ROOT / "demo_uploads" / "1-good-skill-priya").iterdir()})
    assert failed_checks(bad_python.decision) == "Security rules, AI review, Country law, Company and team policy"
    assert failed_checks(priya_bad.decision) == "Company and team policy"
    assert failed_checks(good.decision) == "none"
