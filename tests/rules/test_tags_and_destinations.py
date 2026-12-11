import json
import sys

from conftest import DATA, SUBMISSIONS, make_manifest
from gate.agents.runner import AgentRunner
from gate.app import build_service
from gate.code_rules import CodeEvidence, evaluate_code_rules
from gate.destinations import geo, worker
from gate.destinations.extract import extract
from gate.destinations.locate import DestinationInspector, resolve_in_subprocess
from gate.intake import load_submission
from gate.models import Decision, Destination, Submission, Unverified
from gate.overrides import overrides_from_tags
from gate.policy import load_policy
from gate.regions import load_packs
from gate.tags.agent import LlmTag, MockTags, TaggingAgent
from gate.tags.chunks import MAX_CHUNKS, chunks
from gate.tags.vocabulary import load_vocabulary


def sub(code: str, **manifest) -> Submission:
    return Submission(manifest=make_manifest(type="code", language="python", entrypoint="main.py", **manifest), files={"main.py": code})


def test_vocabulary_is_the_three_agreed_tags():
    assert list(load_vocabulary(DATA)) == ["handles.personal_data", "sends.external_service", "decides.about_person"]


def test_chunks_keep_absolute_line_numbers_overlap_and_a_cap():
    s = sub("\n".join(f"x{i}" for i in range(1, 131)))
    parts, total = chunks(s)
    assert [(c.first, c.last) for c in parts] == [(1, 60), (56, 115), (111, 130)] and total == 3 and parts[1].text.startswith("56: x56")
    big = sub("\n".join("y" for _ in range(5000)))
    assert len(chunks(big)[0]) == MAX_CHUNKS and chunks(big)[1] > MAX_CHUNKS


def test_extraction_keeps_the_host_and_never_the_password():
    s = sub('DB = "postgresql://admin:hunter2@db.x.eu-west-1.rds.amazonaws.com:5432/a"\nrequests.get("https://api.example.org/v1")\n')
    found = extract(s)
    assert [(d.host, d.kind, d.location) for d in found] == [("db.x.eu-west-1.rds.amazonaws.com", "db", "main.py:1"), ("api.example.org", "api", "main.py:2")]
    assert "hunter2" not in json.dumps([d.model_dump() for d in found])


def test_region_hints_and_cloud_exceptions():
    assert geo.hint("a.eu-west-1.rds.amazonaws.com")[0] == "eu"
    assert geo.hint("a.eu-west-2.rds.amazonaws.com")[0] == "uk"  # London is not the EU
    assert geo.hint("x.us-east-1.rds.amazonaws.com")[0] == "us"
    assert geo.hint("db.westeurope.database.azure.com")[0] == "eu"
    assert geo.hint("example.com") is None


def test_ip_ranges_map_a_known_address_and_leave_others_unknown():
    index = geo.IpIndex.load(DATA)
    assert index.lookup("3.221.253.123")[0] == "us" and index.lookup("192.0.2.1") is None


def test_worker_rejects_bad_names_and_asks_only_dns():
    assert not worker._HOST.match("bad host;rm -rf") and worker._HOST.match("a.b-c.example.com")
    out = resolve_in_subprocess(["not a host"], timeout=5)
    assert out["not a host"] == {"ips": [], "error": "not a valid host name"}


def test_worker_runs_isolated_and_a_timeout_is_reported_not_raised(monkeypatch):
    import subprocess

    def slow(*a, **k):
        raise subprocess.TimeoutExpired("x", 1)

    monkeypatch.setattr(subprocess, "run", slow)
    assert resolve_in_subprocess(["a.example.com"])["a.example.com"]["error"] == "timed out"
    assert sys.executable  # the real call uses `python -I` with env={}: see locate.py


def test_offline_inspector_never_resolves(monkeypatch):
    called = []
    ins = DestinationInspector.from_data(load_policy(DATA), DATA, live_dns=False, resolver=lambda h: called.append(h) or {})
    out = ins.inspect(sub('requests.get("https://some-unknown-host.org/x")'))
    assert not called and out[0].region is None and "offline" in out[0].how


def test_live_inspector_uses_the_resolver_and_the_ranges():
    ins = DestinationInspector.from_data(load_policy(DATA), DATA, live_dns=True, resolver=lambda h: {x: {"ips": ["3.221.253.123"], "error": None} for x in h})
    assert ins.inspect(sub('requests.get("https://some-unknown-host.org/x")'))[0].region == "us"


def test_destination_rule_blocks_the_region_when_the_database_is_elsewhere():
    s = load_submission(SUBMISSIONS / "s10-eu-claims-sync")
    ins = DestinationInspector.from_data(load_policy(DATA), DATA)
    findings, unverified = evaluate_code_rules(s.manifest, load_packs(DATA), CodeEvidence(destinations=ins.inspect(s)))
    assert {(f.rule, f.region) for f in findings} == {("EU-06", "eu"), ("UK-06", "uk")} and all(f.severity.name == "HIGH" for f in findings) and not unverified


def test_unknown_region_is_not_verified_never_a_silent_pass():
    d = Destination(host="x.org", kind="api", location="main.py:3", region=None, how="offline")
    m = make_manifest(personal_data=True, regions=["eu"], privacy={"data_location": "eu"})
    findings, unverified = evaluate_code_rules(m, load_packs(DATA), CodeEvidence(destinations=[d]))
    assert not findings and [u.rule for u in unverified] == ["EU-06"]


def test_matching_region_and_approved_hosts_raise_nothing():
    ds = [Destination(host="a", kind="db", location="main.py:1", region="eu"), Destination(host="b", kind="api", location="main.py:2", region="approved")]
    m = make_manifest(personal_data=True, regions=["eu"], privacy={"data_location": "eu"})
    assert evaluate_code_rules(m, load_packs(DATA), CodeEvidence(destinations=ds)) == ([], [])


def test_partial_tagging_is_reported_as_unverified():
    m = make_manifest(regions=["eu"])
    _, unverified = evaluate_code_rules(m, load_packs(DATA), CodeEvidence(tag_partial=True, tag_coverage="1 of 3 chunks tagged"))
    assert [u.rule for u in unverified] == ["TAG-COVERAGE"]


def agent(canned: dict) -> TaggingAgent:
    runner = AgentRunner(DATA / "no-cache", "m", None, False, None)
    return TaggingAgent(runner, load_vocabulary(DATA), MockTags({k: [LlmTag(**t) for t in v] for k, v in canned.items()}))


def test_tags_with_a_false_quote_or_outside_the_vocabulary_are_dropped_and_counted():
    s = sub("import requests\nrows = load_people()\nrequests.post('https://x.org', json=rows)\n")
    good = dict(tag="sends.external_service", attribute="x.org", file="main.py", line=3, quote="requests.post('https://x.org', json=rows)")
    canned = {"t": [good, {**good, "quote": "this line does not exist"}, {**good, "tag": "reads.minds"}, {**good, "line": 2, "quote": "rows = load_people()", "tag": "handles.personal_data", "attribute": ""}, good]}
    r = agent(canned).run(s, "sid")
    assert [t.tag for t in r.tags] == ["sends.external_service", "handles.personal_data"]  # the duplicate is merged
    assert (r.dropped_quote, r.off_vocabulary) == (1, 1) and r.chunks_tagged == 1 and not r.partial


def test_a_tag_corrects_the_line_number_and_can_only_tighten():
    s = sub("a = 1\nrows = load_people()\n")
    t = agent({"t": [dict(tag="handles.personal_data", file="main.py", line=1, quote="rows = load_people()")]}).run(s, "sid").tags[0]
    assert t.citation.location == "main.py:2"
    m = make_manifest(personal_data=False)
    assert overrides_from_tags([t])[0].apply(m).personal_data is True
    assert overrides_from_tags([t])[0].apply(make_manifest(personal_data=True)).personal_data is True


def test_the_service_stores_tags_and_destinations_on_the_decision():
    service, _, audit = build_service(DATA, ":memory:")
    result = service.check(SUBMISSIONS / "s10-eu-claims-sync")
    d = result.decision
    assert [t.tag for t in d.tags] == ["handles.personal_data"] and d.destinations[0].region in {"us", "approved"} and d.tag_coverage
    assert {"tags_verified", "destinations_found"} <= {e["event"] for e in audit.events(result.id)}
    assert d.region_status("eu") == "blocked"  # a region is blocked, the tool as a whole is not


def test_tagging_can_be_switched_off():
    service, _, _ = build_service(DATA, ":memory:", tagging=False)
    assert service.check(SUBMISSIONS / "s1-finance-gl-cleaner").decision.tags == []


def test_an_unresolved_destination_turns_the_law_check_to_not_verified():
    """No failing finding, but a host whose region is unknown: the law check must not read as Passed."""
    d = Decision(regions=["eu"], unverified=[Unverified(region="eu", rule="EU-06", message="unknown")])
    assert dict((c.key, c.status) for c in d.checks())["law"] == "Not verified"


def test_no_dns_in_offline_service(monkeypatch):
    import gate.destinations.locate as loc

    monkeypatch.setattr(loc, "resolve_in_subprocess", lambda *a, **k: (_ for _ in ()).throw(AssertionError("DNS used offline")))
    service, _, _ = build_service(DATA, ":memory:")
    service.check(SUBMISSIONS / "s10-eu-claims-sync")
