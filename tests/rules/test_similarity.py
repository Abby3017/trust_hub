from conftest import DATA, SUBMISSIONS


def similar(service, name):
    return {t.name: t for t in service.similar(SUBMISSIONS / name)[1]}


def test_seed_approves_all_five_tools_into_the_catalogue(parts):
    service, store, _ = parts
    results = service.seed(DATA / "catalogue_seed")
    assert len(results) == 5 and len(store.catalogue()) == 5


def test_nothing_to_compare_with_in_an_empty_catalogue(parts):
    service, _, _ = parts
    assert service.similar(SUBMISSIONS / "s1-finance-gl-cleaner")[1] == []


def test_finance_cleaner_is_a_likely_duplicate_of_the_analytics_one(seeded):
    found = similar(seeded[0], "s1-finance-gl-cleaner")
    assert found["gl-cleaner"].level == "likely-duplicate" and found["gl-cleaner"].team == "analytics"
    assert found["gl-cleaner"].implementation is not None  # both are n8n flows, so their structure is compared


def test_a_tool_that_only_reads_the_same_system_is_not_flagged(seeded):
    service = seeded[0]
    assert "vendor-payment-ageing" not in similar(service, "s1-finance-gl-cleaner")  # different job, same ERP
    assert "vendor-payment-ageing" not in similar(service, "s2-ap-vendor-sync")


def test_same_job_in_another_language_is_still_found(seeded):
    t = similar(seeded[0], "s4-timesheet-anomaly")["timesheet-hours-checker"]  # Python vs TypeScript
    assert t.level == "likely-duplicate" and t.implementation is None and t.systems == 1.0


def test_skills_are_compared_by_wording(seeded):
    assert "board-brief-writer" in similar(seeded[0], "s7-board-pack-summariser")


def test_unrelated_tool_has_no_matches(seeded):
    assert similar(seeded[0], "s5-cost-report-emailer") == {}


def test_pre_push_check_records_nothing(seeded):
    service, store, audit = seeded
    events, tools = len(audit.events()), len(store.catalogue())
    service.similar(SUBMISSIONS / "s1-finance-gl-cleaner")
    assert (len(audit.events()), len(store.catalogue())) == (events, tools)


def test_submission_keeps_the_similar_tools_for_the_reviewer(seeded):
    service, store, audit = seeded
    result = service.check(SUBMISSIONS / "s1-finance-gl-cleaner")
    assert [t.name for t in store.get(result.id).decision.similar] == ["gl-cleaner"]
    payload = next(e for e in audit.events(result.id) if e["event"] == "checked")["payload"]
    assert [(t["level"]) for t in payload["similar"]] == ["likely-duplicate"]


def test_similarity_never_blocks_a_tool(seeded):
    service = seeded[0]
    result = service.check(SUBMISSIONS / "s1-finance-gl-cleaner")
    assert result.decision.tier.label == "Tier 1" and result.decision.block_reason is None
