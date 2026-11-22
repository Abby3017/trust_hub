import csv
import io

import pytest

from conftest import DATA, SUBMISSIONS
from gate.app import build_service
from gate.errors import GateError
from gate.value import tools_csv


def ids(store):
    return {i.manifest.name: i.id for i in store.catalogue()}


def test_a_colleague_can_like_an_approved_tool_once(seeded):
    service, store, audit = seeded
    tool = ids(store)["gl-cleaner"]  # owned by maria.s
    assert service.like(tool, "omar.k") == 1
    assert service.like(tool, "omar.k") == 1  # a second click is not a second like
    assert service.like(tool, "aiko.t") == 2
    assert set(service.liked_by(tool)) == {"omar.k", "aiko.t"}
    assert [e["event"] for e in audit.events(tool)].count("liked") == 2  # only the real ones are logged


def test_a_like_can_be_taken_back(seeded):
    service, store, audit = seeded
    tool = ids(store)["gl-cleaner"]
    service.like(tool, "omar.k")
    assert service.unlike(tool, "omar.k") == 0
    assert service.unlike(tool, "omar.k") == 0  # nothing to remove, nothing logged twice
    assert [e["event"] for e in audit.events(tool)].count("unliked") == 1


def test_you_cannot_like_your_own_tool(seeded):
    service, store, _ = seeded
    with pytest.raises(GateError, match="own tool"):
        service.like(ids(store)["gl-cleaner"], "maria.s")


def test_only_roster_members_can_like(seeded):
    service, store, _ = seeded
    with pytest.raises(GateError, match="not in the org roster"):
        service.like(ids(store)["gl-cleaner"], "stranger.x")


def test_only_approved_tools_can_be_liked(parts):
    service, _, _ = parts
    pending = service.check(SUBMISSIONS / "s1-finance-gl-cleaner")
    with pytest.raises(GateError, match="not approved"):
        service.like(pending.id, "omar.k")


def test_likes_are_kept_in_the_database(tmp_path):
    db = str(tmp_path / "g.db")
    service, store, _ = build_service(DATA, db)
    service.seed(DATA / "catalogue_seed")
    tool = ids(store)["gl-cleaner"]
    service.like(tool, "omar.k")
    again, _, _ = build_service(DATA, db)  # a fresh process reading the same file
    assert again.liked_by(tool) == ["omar.k"]


def test_likes_appear_in_the_value_report_by_tool_by_team_and_in_total(seeded):
    service, store, _ = seeded
    table = ids(store)
    for person in ("omar.k", "aiko.t", "ravi.p"):
        service.like(table["gl-cleaner"], person)  # analytics
    service.like(table["vendor-payment-ageing"], "omar.k")  # finance
    r = service.value()
    by_name = {t.name: t for t in r.tools}
    assert by_name["gl-cleaner"].likes == 3 and by_name["vendor-payment-ageing"].likes == 1 and by_name["board-brief-writer"].likes == 0
    assert r.total.likes == 4 == sum(x.likes for x in r.by_team.values())
    assert r.by_team["analytics"].likes == 3 and r.by_team["finance"].likes == 1
    rows = list(csv.DictReader(io.StringIO(tools_csv(r))))
    assert {row["name"]: row["likes"] for row in rows}["gl-cleaner"] == "3"


def test_likes_do_not_change_the_money(seeded):
    """Likes are appreciation, not CHF: net value must be the same with and without them."""
    service, store, _ = seeded
    before = service.value().total.net_chf
    service.like(ids(store)["gl-cleaner"], "omar.k")
    assert service.value().total.net_chf == pytest.approx(before, rel=1e-6)  # weeks live tick on between the two calls
