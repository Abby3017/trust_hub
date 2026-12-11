from conftest import DATA
from gate.ai_review import MockAiReviewer, ReviewResponse
from gate.eval import run_eval
from gate.matrix import Variant, run_matrix, to_markdown, variants
from gate.models import AiFinding, Citation, Facts, Submission


class FakeModel:
    """Stands in for a live model: one finding that quotes a real line, and one that quotes a line that is not in the tool."""

    def __init__(self, invent: bool = True) -> None:
        self._invent = invent

    def review(self, sub: Submission, facts: Facts) -> ReviewResponse:
        path = sub.manifest.artifact_file
        real = next(line for line in sub.artifact.splitlines() if line.strip())
        findings = [AiFinding(kind="purpose_mismatch", severity="low", claim="c", actual="a", citation=Citation(location=f"{path}:1", quote=real.strip()))]
        if self._invent:
            findings.append(AiFinding(kind="purpose_mismatch", severity="low", claim="c", actual="a", citation=Citation(location=f"{path}:1", quote="this text is nowhere in the tool")))
        return ReviewResponse(findings=findings, layer="openai-review", model="fake", input_tokens=100, output_tokens=20, cost_usd=0.001)


def mock(data_dir) -> MockAiReviewer:
    return MockAiReviewer.from_file(data_dir / "mock_ai_review.json")


def test_the_mock_reviewer_never_counts_as_a_model():
    """The mock plants one bad citation to test the verifier. It must not show up as a model's drop rate."""
    report = run_eval(DATA)
    assert report.ai_totals == (4, 1) and report.ai_quality is None
    assert "n/a" in dict(report.scorecard())["AI findings lost in verification (real model)"]


def test_drop_rate_counts_only_what_a_real_model_proposed():
    report = run_eval(DATA, reviewer=FakeModel())
    q = report.ai_quality
    assert q is not None and q.tools == 10
    assert (q.verified, q.dropped, q.proposed) == (10, 10, 20) and q.drop_rate == 0.5


def test_a_variant_with_missing_answers_is_incomplete_not_scored():
    rows = run_matrix(DATA, [Variant("m", tools=False)], reviewer_for=lambda v: mock(DATA))
    assert rows[0].status == "incomplete" and "not in the cache" in rows[0].note
    assert "n/a" in to_markdown(rows) and "Not comparable yet" in to_markdown(rows)


def test_matrix_compares_setups_side_by_side():
    reviewers = {False: FakeModel(invent=False), True: FakeModel(invent=True)}
    rows = run_matrix(DATA, variants(["m"], "both"), reviewer_for=lambda v: reviewers[v.tools])
    off, on = rows
    assert (off.status, on.status) == ("complete", "complete")
    assert (off.dropped, on.dropped) == (0, 10) and off.proposed == 10 and on.proposed == 20
    markdown = to_markdown(rows)
    assert "m · review-v2 · tools off" in markdown and "m · review-v3 · tools on" in markdown and "50%" in markdown


def test_default_matrix_never_calls_a_model_without_live(tmp_path):
    """No key, no network, empty cache: every variant is reported as incomplete rather than failing or spending money."""
    rows = run_matrix(DATA, variants(["m"], "both"), env={}, cache_dir=tmp_path)
    assert [r.status for r in rows] == ["incomplete", "incomplete"] and all(r.cost_usd is None for r in rows)


def test_spend_includes_the_catalogue_tools_reviewed_to_seed_the_catalogue():
    """The catalogue seed is reviewed by the model too. Leaving it out made a live run look cheaper than it was."""
    report = run_eval(DATA, reviewer=FakeModel(invent=False))
    assert report.seed_reviews == 5 and report.seed_tokens == 5 * 120 and round(report.seed_cost_usd, 6) == 0.005
    row = run_matrix(DATA, [Variant("m", tools=False)], reviewer_for=lambda v: FakeModel(invent=False))[0]
    assert row.tokens == 15 * 120 and row.cost_usd == 0.015
