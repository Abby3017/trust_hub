# AI Trust Hub

[![CI](https://github.com/OWNER/REPO/actions/workflows/ci.yml/badge.svg)](https://github.com/OWNER/REPO/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.11%2B-blue)
![License](https://img.shields.io/badge/license-MIT-green)

**A gate for employee-built AI tools.** Before a skill, workflow or script is shared, the hub checks what it *really does*, shows a manager the evidence, and lets a person approve or reject.

> **Rules decide, AI explains, humans approve.** An AI claim can affect a decision only after code has checked it against the tool's own text.

## Why it is interesting
- **A deterministic core with a verified AI on top.** Scanners and rule packs set the blocking decisions. An LLM reviews claim versus code, but a finding is kept only if its quote really appears in the file; cited tool calls are replayed; and the AI can only ever *tighten* two manifest fields.
- **Law and policy as reviewable data.** EU GDPR, UK GDPR, a US baseline and company/team policy are YAML packs with a `draft` or `approved` status and a named reviewer, not prompts.
- **Four cooperating agents with narrow jobs.** Review, compare (find reuse), fix (explain how to repair) and a judge that audits the others for staying in scope. None of the advisory ones can change a decision.
- **Reproducible and measured.** AI answers replay offline from a committed cache; `gate eval` grades a labelled set, reports how often the real model's findings are dropped, compares setups in an ablation matrix, and shows its open failure instead of hiding it.

```mermaid
flowchart LR
    T[Tool + manifest] --> A[Scanners<br/>regex, graph walk]
    A -->|facts| R[Security rules]
    T --> AI[AI review]
    AI -->|quote check + replay| V{Verified?}
    V -->|yes| F[Findings]
    R --> F
    V -->|yes, two fields only| M[Corrected manifest]
    M --> L[Country law + policy packs]
    L --> F
    F --> D[Decision: Blocked or Tier 0-2]
    D --> H[Manager approves or rejects]
    T -.-> C[Compare / fix / judge agents<br/>advice only]
```

## Run it in a minute (no API key needed)
Needs macOS or Linux (Windows: WSL) and [uv](https://docs.astral.sh/uv/getting-started/installation/).

```bash
git clone <this-repo> && cd <this-repo>
scripts/setup.sh      # dependencies, .env with no keys, demo data
scripts/run.sh        # http://localhost:8501
```
In the sidebar choose **Builder** or **Manager**, then a person:
1. **omar.k** (Builder): upload the files in `demo_uploads/2-good-workflow-omar/`. All four checks pass.
2. **ravi.p** (Builder): upload `demo_uploads/3-bad-python-ravi/`. It is blocked, and every finding shows the line, the rule, and the law or policy behind it.
3. **priya.n** (Manager): open the review queue and the *Value* tab.

From the terminal: `uv run gate --offline check demo_uploads/3-bad-python-ravi`, `uv run gate --offline eval`, and `uv run gate --offline eval --matrix` (compare reviewer setups side by side).
More options: `scripts/run.sh --port 8600`, `--reset` (rebuild demo data), `--live` (real OpenAI calls); `scripts/test.sh` (unit tests), `scripts/test.sh --e2e` (browser tests).

## Results on the bundled labelled set
| Measure | Result |
|---|---|
| Tier correct | 8 of 10 |
| Blocking cases caught | 6 of 6 |
| Country-law status correct | 5 of 5 |
| AI citations verified / dropped | 16 / 1 (one run on 10 tools: a datapoint, not a rate) |
| Behaviour tag precision / recall (real model) | 60% / 71% on 7 hand-labelled tools |
| Open failures | `s4-timesheet-anomaly` and `s10-eu-claims-sync`: labels say Tier 2, the live model blocks them. Kept as failing cases on purpose. |

A live ablation run (same model, read-only tools off vs on) found the tools cost about 4.2 times the tokens and twice the money for no gain in tier accuracy on this set; [the numbers and the caveats](docs/engineering/results/2026-12-09-matrix.md). Ten mock tools is enough to catch regressions, not to claim accuracy. See [evaluation](docs/engineering/evaluation.md).

## Honest limits
- Mock data throughout: people, teams, connectors, usage numbers, rule packs.
- The secret and code scanners are simple regex stand-ins for gitleaks and Semgrep; they see only literal URLs on the call line.
- Country and policy packs are **drafts** and not legal advice.
- No sandbox: behaviour is read from code, not observed.
- The law checks read the manifest; only two fields are corrected from code. See the [threat model](docs/engineering/threat-model.md) and the [behaviour-tag design](docs/engineering/scaling.md).

## Documentation
| | |
|---|---|
| Product | [Overview](docs/product/overview.md) · [Journeys](docs/product/journeys.md) · [Metrics and kill criteria](docs/product/metrics.md) · [Roadmap](docs/product/roadmap.md) |
| Engineering | [Architecture](docs/engineering/architecture.md) · [Agents](docs/engineering/agents.md) · [Threat model](docs/engineering/threat-model.md) · [Evaluation](docs/engineering/evaluation.md) · [Scaling](docs/engineering/scaling.md) · [EU AI Act classifier](docs/engineering/ai-act.md) · [Decisions](docs/engineering/decisions/README.md) · [Demo script](docs/engineering/DEMO.md) |
| Background | [Inspiration](docs/inspiration.md) |

## Optional: live AI and tracing
Add keys to the `.env` that `scripts/setup.sh` created (see `.env.example`). With `OPENAI_API_KEY` set, the **command line** calls the model unless you pass `--offline`; the browser app stays offline unless started with `scripts/run.sh --live`. Live calls cost money. Langfuse tracing turns on only when both Langfuse keys are set. Keep `.env` private; it is git-ignored.

## Acknowledgements
The marketplace, telemetry and ablation ideas that shaped the roadmap come from Uber Engineering's post [How Uber Evals 1 Million Agent Skill Invocations a Month](https://www.uber.com/be/en/blog/optimizing-ubers-agent-skills/). This is an independent project, not affiliated with or endorsed by Uber. [What we took and what we did not](docs/inspiration.md).

## License
MIT. See [LICENSE](LICENSE).
