# AI Trust Hub: part 1

Intake -> mock analysis -> mock AI review -> rules -> per-region law checks -> human review -> catalogue, with an audit log and JSON logs.
Scanners are mocks behind one `Analyzer` interface (`src/gate/analyzers/base.py`); the AI review is a mock behind `Reviewer` (`src/gate/ai_review.py`, canned answers in `data/mock_ai_review.json`). Real ones plug in later.
Country rules (EU GDPR, UK GDPR) are YAML packs in `data/policy-packs/`; each finding names the provision that failed, what it requires, and the pack's sign-off status.
Findings have a severity (Blocker, High, Medium, Low, Info); High and above block, and a reviewer can change them (logged).
The duplicate check is advisory: see `src/gate/similarity.py`.
Submission documents (technical design document, executive summary) live in `submission/` and are tracked.
Plans, research notes and the iteration history live in `docs/`, which is git-ignored on purpose (local only).

```bash
uv run --python 3.12 pytest                                   # tests
# `gate` is installed by uv, so no PYTHONPATH is needed: use `uv run python -m gate ...` (or `uv run gate ...`)
python -m gate seed data/catalogue_seed                       # load the 5 seed tools into the catalogue
python -m gate similar data/submissions/s1-finance-gl-cleaner # before pushing: is something like this already there?
python -m gate check data/submissions/s3-accrual-push         # analyse a submission folder
python -m gate show <id>                                      # what a reviewer sees: findings, law, similar tools
python -m gate severity <id> F1 low --by me --reason "..."    # reviewer re-ranks a finding (Blocker/High/Medium/Low/Info)
python -m gate eval                                            # grade every submission against data/labels.json; writes eval_report.md
python -m gate --offline check <folder>                       # never call OpenAI (replay cache, else mock)
PYTHONPATH=src uv run streamlit run src/gate/ui.py            # demo app: one app, view as Builder or Manager
python -m gate demo-reset                                     # rebuild demo.db in its scripted state (also a button in the app)
python -m gate packs --online                                 # list country rule packs; check each cited law page
python -m gate review <id> approved --by security.lead        # or rejected; Blocked tools cannot be approved
python -m gate catalogue                                      # approved tools
python -m gate audit [--id <id>]                              # events: submitted, checked, reviewed
```

**AI review:** cache -> OpenAI (if `OPENAI_API_KEY` is set and `--offline` is not) -> the mock. Copy `.env.example` to `.env` to set the key.
Live answers are cached in `cache/`; commit the files you want the demo to replay offline. Every AI finding must quote text that really appears in the tool; code finds the real line from the quote (models often number lines wrongly), and a quote that is not in the tool is dropped. The OpenAI path has been run for real (S8 and S6, model `gpt-6-luna`); tests use a fake client.

**Four checks** run on every tool and are always reported as Passed or Failed: security rules, AI review, country law, and company/team policy. Policies are YAML in `data/team-policies/` (a company policy for everyone; team policies for finance and project controls). Rules include: personal data must be classed confidential or restricted; company data may only be changed through approved write processes (a direct database write is flagged); finance data may only go to an AI model hosted in the UK or EU; project controls tools are read-only. Each policy finding names the policy document, what it requires and its owner. Like the law packs they are drafts until signed off.

**Demo app (`src/gate/ui.py`):** pick Builder or Manager in the sidebar. Builders see their own tools with status, findings, law references, usage and forks, can browse the catalogue, and **upload a tool** (drag in `tool.yaml` plus the tool's file; five ready-made packages are in `demo_uploads/`). Similar tools found before pushing have an Open link. Every tool page has a Download button (the tool as submitted, zipped); Fork is display-only. Managers see what their team built, a review queue with the evidence pack, and can re-rank a finding (reason required) or approve/reject.
Status, findings, law references and duplicate matches are real gate output. **Usage and fork numbers are sample data** (`data/mock_activity.json`) and are labelled that way. The Fork button is display-only: it says forking is not implemented. The app runs offline on `demo.db` (git-ignored); reset it before recording.

A submission is a folder: `tool.yaml` (it must declare `regions`, where the tool will be used) plus `workflow.json` (n8n), `SKILL.md`, or the code file named in `entrypoint`.
Logs go to `gate.log` (one JSON object per line); the database is `gate.db`.

**Three AI agents (advisory; rules decide, AI explains).** Each makes one structured call, caches its answer, falls back to a built-in offline version with no key or `--offline`, and may only name things it was shown (an invented tool name or finding id is dropped).
- **Compare** (every check; `gate compare <folder>` before pushing): reads the 10 most similar approved tools and says, for each, whether it is the same job, a partial overlap or different, what is the same and different, and whether to reuse, extend or publish separately.
- **Fix** (the "Suggest how to fix" button; `gate advise <id>`): for each Medium-or-above finding, what is wrong, how to fix it, a small example and how to check. Guidance for the person; it never edits the tool and never suggests weakening a control. It is shown to builders only (not in the manager's review queue), and only after the button is pressed in the current view: it is forgotten when the tool, the person or the role changes, so nobody sees what someone else asked for. `src/gate/agents/hints.py` has standard guidance for every rule, which is also the offline version.
- **Auditor** (every check and every fix request; `gate agents <id>`): checks that each AI call, including the existing review, stayed within its job. Code guards first (only things it was shown, no new links, tool text that tries to instruct the AI, a secret sent to the model, advice that weakens a control), then one judge call (`GATE_JUDGE_MODEL`). It only flags: a red/orange badge in the "AI audit" box, a `checked` audit field, and Langfuse scores (`scope_ok`, `grounded` on the call, `agents_in_scope` on the trace). Nothing is hidden and no decision changes.
`gate sync-prompt` pushes all four prompts to Langfuse. Tests never call OpenAI: they blank the keys and use an empty cache (`GATE_CACHE_DIR`).

**Value dashboard (hours and CHF saved).** A builder can declare what a tool saves (hours a week per person, people using it, hourly rate in CHF, at least 50; optional, shown as "claimed", never read by a check). The manager's **Value** tab and `gate value` show the hours saved by the people using the tools, the review time the checks took over from managers, security and legal, duplicate builds flagged, AI cost and net value, by team and tool, with a CSV and a what-if slider. Blocked tools and secrets caught are counted, not priced. Rates and review times are placeholders in `data/value_assumptions.json`; the demo's claims and usage are sample data.

**Read-only tools for the AI reviewer (prototype).** With `GATE_AI_TOOLS=1` the live AI review may call three tools on the submitted files: `declared_vs_used` (what the code uses that the manifest does not declare), `tables_touched` (tables the SQL reads and writes) and `lookup_rule` (the exact text of a law or policy rule). A finding that rests on a tool names the call, and the gate runs it again: a call the model never made, or one that gives a different answer, drops the finding. The AI audit box and `gate agents` list the calls and their results. Offline, the mock reviewer's canned findings cite real tool calls, so the demo shows the same page (labelled as scripted). Code in `src/gate/tools/`.

**Mock-up: sign-offs from other teams.** A scripted example, labelled as such, of a tool that needs permission from IT, security, hosting support or a policy owner before it can go live: who each request was sent to, why, and what the AI audit found (three tools; omar.k uploads `demo_uploads/2-good-workflow-omar`). Data in `data/mock_signoffs.json`; nothing is sent and no check reads it.

**Shared value and likes.** Every builder sees a short version of the value: on the heading line of a live tool (time saved so far, CHF so far, and a heart to like it) and on the **Team value** tab (their team and the company, most liked tools first). The detail (review time, rates, AI cost, net value) stays on the manager's Value tab. A colleague can like an approved tool once (not their own; `gate like <id> --by <person>` does the same); likes are stored in the `likes` table, logged in the audit trail, shown by tool and team, and counted, not priced.

**Browser tests:** `uv run playwright install chromium` once, then `uv run pytest -m e2e` starts the real app and clicks through the upload, similar-tool link, law finding and manager flows. They are skipped by the normal `pytest` run. Set `E2E_SHOTS=<folder>` to save screenshots.

**Observability (optional, Langfuse):** `uv sync --extra tracing`, start a local Langfuse (see `docs/12-observability-langfuse.md`), set `LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY` / `LANGFUSE_HOST` in `.env`. Each submission then becomes one trace (a step per analyzer, AI review, country law, policy, duplicate check; the OpenAI call with its model, prompt version, tokens and cost; the reviewer's decisions as scores). `gate sync-prompt` pushes the review prompt as a version, and `gate eval --trace` records a named run you can compare with the last one. The trace id is written into the audit log, and every log line for a check carries the submission id. Tracing never blocks a check, and our SQLite audit log stays the record of truth.
