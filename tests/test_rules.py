from gate.models import Facts, Manifest, Ref, Tier
from gate.rules import DEFAULT_RULES, evaluate


def manifest(**over) -> Manifest:
    base = dict(name="t", type="skill", owner="priya.n", team="finance", purpose="p", data_class="public")
    return Manifest(**{**base, **over})


def decide(policy, m, facts=None):
    return evaluate(DEFAULT_RULES, m, facts or Facts(), policy)


def test_no_access_is_tier_0(policy):
    assert decide(policy, manifest()).tier is Tier.TIER_0


def test_reading_through_approved_connector_is_tier_1(policy):
    assert decide(policy, manifest(connectors=["oracle-erp-read"])).tier is Tier.TIER_1


def test_declared_write_is_tier_2(policy):
    assert decide(policy, manifest(writes=["oracle-erp-write"], connectors=["oracle-erp-write"])).tier is Tier.TIER_2


def test_personal_data_is_tier_2(policy):
    assert decide(policy, manifest(personal_data=True)).tier is Tier.TIER_2


def test_unknown_owner_is_blocked(policy):
    assert decide(policy, manifest(owner="nobody")).tier is Tier.BLOCKED


def test_unapproved_connector_is_blocked(policy):
    assert decide(policy, manifest(connectors=["made-up"])).tier is Tier.BLOCKED


def test_undeclared_write_is_blocked(policy):
    ref = Ref(value="sql-write", location="main.py:3", layer="x")
    assert decide(policy, manifest(), Facts(writes=[ref])).tier is Tier.BLOCKED


def test_blocked_beats_tier_2_and_keeps_every_reason(policy):
    secret = Ref(value="hard-coded secret", location="a:1", layer="x")
    decision = decide(policy, manifest(personal_data=True), Facts(secrets=[secret]))
    assert decision.tier is Tier.BLOCKED
    assert {r.rule for r in decision.reasons} == {"secret", "personal-data"}
