# AI Trust Hub

A gate and a hub for AI tools that employees build (skills, workflows, code). A builder submits a tool; the hub runs four checks on it, explains what it found, and a manager reviews and approves. Approved tools go into a catalogue with the time and money they save.

- **Four checks on every tool:** security rules, an AI review (it must quote the line it is talking about), country law (EU GDPR, UK GDPR, a US baseline), and company/team policy. Fixed rules decide; the AI only explains and supplies facts it can prove.
- **Advisory AI agents:** compare with similar tools, how to fix, and an auditor that checks each AI call stayed in scope.
- **Roles:** Builder (upload, catalogue, team value, like a tool) and Manager (team, review queue, value dashboard) in one app.

## Quick start (about 5 minutes, no keys needed)

You need **macOS or Linux** (on Windows use WSL) and **[uv](https://docs.astral.sh/uv/getting-started/installation/)**, which installs Python and the dependencies for you. If `scripts/setup.sh` says uv is missing, it prints the one-line install command.

```bash
unzip ai-trust-hub.zip && cd ai-trust-hub
scripts/setup.sh      # installs dependencies, creates .env (no keys in it), builds the demo database
scripts/run.sh        # starts the app: open http://localhost:8501
```

A short tour (pick the person in the sidebar first; "View as" switches between Builder and Manager):

1. **Builder, omar.k:** tab *Upload a tool*, drag in the two files of `demo_uploads/2-good-workflow-omar/` (`tool.yaml`, `workflow.json`), press *2. Submit to the gate*. It passes with findings none, and shows the sign-off requests it would send to IT and Finance (a labelled mock-up).
2. **Builder, ravi.p:** upload `demo_uploads/3-bad-python-ravi/`. It is **Blocked**: a secret in the code, an undeclared HR roster read, a write to a system of record. Open the findings to see which law article and which policy each one breaks, and the *AI audit* box for the AI's tool calls.
3. **Manager, priya.n:** the review queue holds the tools waiting for a decision; the *Value* tab shows hours and CHF saved (sample numbers).

Other commands: `scripts/run.sh --port 8600` (another port), `scripts/run.sh --reset` (rebuild the demo data), `scripts/test.sh` (the tests, about 10 seconds), `scripts/test.sh --e2e` (browser tests, needs `scripts/setup.sh --e2e` once).

## What ships with the project: mock data, no keys

Everything runs on data that is bundled here, so you can see what happens without any account:

| Folder | What it is |
|---|---|
| `data/` | The rule packs for EU/UK/US law and the company/team policies (YAML), the approved connectors, the org roster, a seed catalogue of 5 tools, 9 sample submissions with their expected results (`labels.json`), and the mock data below |
| `data/mock_ai_review.json`, `data/mock_activity.json`, `data/mock_signoffs.json` | Canned AI findings, sample usage and fork numbers with the people and teams, and the scripted sign-off requests |
| `data/value_assumptions.json` | Placeholder hourly rates and review times for the value dashboard: to be confirmed with Finance and HR before any figure is quoted |
| `demo_uploads/` | Five ready-made tools to drag into the Upload tab |
| `cache/` | Recorded AI answers for some sample tools, replayed offline |
| `src/gate/`, `tests/`, `scripts/` | The code, its tests and the helper scripts |
| `submission/` | The submission documents |

**What is real and what is not.** Findings, law and policy references, tiers, decisions, the audit log and the duplicate matches are produced by the code. These are stand-ins: the secret and code scanners (`mock-gitleaks`, `mock-semgrep`: simple pattern matchers behind the same interface a real scanner would use), the usage and fork numbers, the people and teams, the value assumptions, and the sign-off requests. Without an OpenAI key the AI review, comparison and fix answers come from recorded or built-in answers, not from a live model. The law and policy packs are desk research marked *draft* and are not legal advice.

**No keys are shared.** The project ships without any OpenAI or Langfuse key. To see live output, add your own as below.

## Using your own keys (optional)

`scripts/setup.sh` created `.env` from `.env.example`. Edit it, then restart the app. Never commit `.env` (it is git-ignored).

**OpenAI** (live AI review, comparison, fix advice and audit):
```
OPENAI_API_KEY=your-key
# GATE_REVIEW_MODEL=...   # the default model name may not exist on your account: set one your key can use
```
- The **command line** uses the key whenever it is set (add `--offline` to refuse): `uv run gate check demo_uploads/3-bad-python-ravi`, then `uv run gate agents <id>` to see each AI call and the auditor's verdict.
- The **browser app** stays offline unless you start it with `scripts/run.sh --live`.
- Live answers are cached in `cache/`, so repeating the same check costs nothing. Optional: `GATE_AI_TOOLS=1` lets the AI review call three read-only tools.
- Each live check makes a handful of API calls; the cost is yours.

**Langfuse** (traces of every check, the AI calls with tokens and cost, and the auditor's scores):
1. Create a free project at [cloud.langfuse.com](https://cloud.langfuse.com) (or use your own Langfuse) and create an API key pair under *Settings, API Keys*.
2. Put them in `.env`:
   ```
   LANGFUSE_PUBLIC_KEY=your-public-key
   LANGFUSE_SECRET_KEY=your-secret-key
   LANGFUSE_HOST=https://cloud.langfuse.com    # US region: https://us.cloud.langfuse.com
   ```
3. Restart the app and submit a tool: each submission appears as one trace with a step per check. `uv run gate sync-prompt` also pushes the AI prompts to Langfuse. Tracing is on only when both keys are set and never blocks a check.

## From the command line

```bash
uv run gate seed data/catalogue_seed                        # load the 5 seed tools into the catalogue
uv run gate check data/submissions/s3-accrual-push           # analyse a submission folder
uv run gate show <id>                                        # what a reviewer sees: findings, law, similar tools
uv run gate similar data/submissions/s1-finance-gl-cleaner   # before pushing: is something like this already there?
uv run gate severity <id> F1 low --by me --reason "..."      # a reviewer re-ranks a finding (logged)
uv run gate review <id> approved --by security.lead          # or rejected; Blocked tools cannot be approved
uv run gate eval                                             # grade every sample submission against data/labels.json
uv run gate value                                            # hours and CHF saved, by team and tool
uv run gate --offline check <folder>                         # never call OpenAI (replay the cache, else the built-in answers)
uv run gate demo-reset                                       # rebuild demo.db in its scripted state
uv run gate packs --online                                   # list the country rule packs and check each cited law page (needs internet)
uv run gate catalogue                                        # approved tools
uv run gate audit [--id <id>]                                # events: submitted, checked, reviewed
```

## If something goes wrong

| What you see | What to do |
|---|---|
| `uv: command not found` | Install uv (`curl -LsSf https://astral.sh/uv/install.sh | sh`), open a new terminal, run `scripts/setup.sh` again |
| `Address already in use` | `scripts/run.sh --port 8600` |
| The app shows odd or old data | Press *Reset demo data* in the sidebar, or `scripts/run.sh --reset` |
| Langfuse shows nothing | Both keys must be set, the host must match your region, and you must restart the app after editing `.env` |
| OpenAI says the model does not exist | Set `GATE_REVIEW_MODEL` to a model your key can use |
| Browser tests cannot find Chromium | `scripts/setup.sh --e2e` |

## How it works, in detail

The rest of this file describes each part. Scanners are behind one `Analyzer` interface (`src/gate/analyzers/base.py`) and the AI review behind `Reviewer` (`src/gate/ai_review.py`), so real ones plug in later. Country rules are YAML packs in `data/policy-packs/`; each finding names the provision that failed, what it requires, and the pack's sign-off status. Findings have a severity (Blocker, High, Medium, Low, Info); High and above block, and a reviewer can change them (logged). The duplicate check is advisory: see `src/gate/similarity.py`.

**AI review:** cache -> OpenAI (if `OPENAI_API_KEY` is set and `--offline` is not) -> the mock. Put the key in `.env` (`scripts/setup.sh` creates it).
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

**Browser tests:** `scripts/setup.sh --e2e` once (it installs Chromium), then `scripts/test.sh --e2e` starts the real app and clicks through the upload, similar-tool link, law finding and manager flows. They are skipped by the normal `pytest` run. Set `E2E_SHOTS=<folder>` to save screenshots.

**Observability (optional, Langfuse):** set `LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY` / `LANGFUSE_HOST` in `.env` (see *Using your own keys* above; `scripts/setup.sh` already installed the client). Each submission then becomes one trace (a step per analyzer, AI review, country law, policy, duplicate check; the OpenAI call with its model, prompt version, tokens and cost; the reviewer's decisions as scores). `gate sync-prompt` pushes the review prompt as a version, and `gate eval --trace` records a named run you can compare with the last one. The trace id is written into the audit log, and every log line for a check carries the submission id. Tracing never blocks a check, and our SQLite audit log stays the record of truth.
