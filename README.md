# AI Tool Gate: part 1

Intake -> mock analysis -> mock AI review -> rules -> per-region law checks -> human review -> catalogue, with an audit log and JSON logs.
Scanners are mocks behind one `Analyzer` interface (`src/gate/analyzers/base.py`); the AI review is a mock behind `Reviewer` (`src/gate/ai_review.py`, canned answers in `data/mock_ai_review.json`). Real ones plug in later.
Country rules (EU GDPR, UK GDPR) are YAML packs in `data/policy-packs/`; each finding carries its article reference and link.
Plan and scope: `docs/00-overview.md` and `docs/01-iteration-1-skeleton.md` (local only, git-ignored).

```bash
uv run --python 3.12 pytest                                   # tests
export PYTHONPATH=src
python -m gate check data/submissions/s3-accrual-push         # analyse a submission folder
python -m gate review <id> approved --by security.lead        # or rejected; Blocked tools cannot be approved
python -m gate catalogue                                      # approved tools
python -m gate audit [--id <id>]                              # events: submitted, checked, reviewed
```

A submission is a folder: `tool.yaml` plus `workflow.json` (n8n), `SKILL.md`, or the code file named in `entrypoint`.
Logs go to `gate.log` (one JSON object per line); the database is `gate.db`.
