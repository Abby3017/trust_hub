# AI Trust Hub

[![CI](https://github.com/Abby3017/trust_hub/actions/workflows/ci.yml/badge.svg)](https://github.com/Abby3017/trust_hub/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.11%2B-blue)
![License](https://img.shields.io/badge/license-MIT-green)

**Employees are building AI tools faster than anyone can review them. This is the gate they pass before being shared.**

Upload a skill, workflow or script. The hub reads what it *really does*, compares that with what its builder *says* it does, checks it against security, privacy, company policy and the EU AI Act, and hands a manager the evidence to approve or reject.

> **Rules decide, AI explains, humans approve.**

## What you get
- **Catch what the description leaves out.** A tool that says "read-only" but writes to a database, sends data to an outside host, or connects to a server in another country is flagged, with the exact line.
- **A reason for every verdict.** Each finding names the rule, the law or policy behind it, and the evidence. No black-box score.
- **AI you can check.** A model reads the code and the description, but its quotes are verified against the real text, and its facts can add obligations, never remove them.
- **EU AI Act screening on upload.** It spots uses such as CV ranking or credit scoring, cites the legal text, and sends them to a person.
- **Less rebuilding.** Before a tool is published, you see what already does the same job.
- **A record of who decided.** Only a named person who did not build the tool can approve it, and every step is logged.

```mermaid
flowchart LR
    T[Your tool] --> S[Scanners<br/>plain code]
    T --> A[AI reads it<br/>quotes verified]
    S --> R[Rules<br/>security, country law,<br/>policy, EU AI Act]
    A --> R
    R --> D[Verdict with evidence]
    D --> H[A person approves<br/>or rejects]
```

## Try it in a minute, no API key
Needs macOS or Linux (Windows: WSL) and [uv](https://docs.astral.sh/uv/getting-started/installation/).

```bash
git clone https://github.com/Abby3017/trust_hub && cd trust_hub
scripts/setup.sh      # dependencies, an .env with no keys, demo data
scripts/run.sh        # http://localhost:8501
```

In the sidebar choose a role and a person, then upload a folder's files from `demo_uploads/`:

| Sign in as | Upload | You will see |
|---|---|---|
| omar.k (Builder) | `2-good-workflow-omar` | A clean tool, ready for review |
| ravi.p (Builder) | `3-bad-python-ravi` | Blocked, with the line and the rule for each problem |
| omar.k (Builder) | `7-eu-cv-shortlist-omar` | High-risk under the EU AI Act, needs sign-off |

Then switch to **priya.n** (Manager) to work the review queue. From a terminal: `uv run gate --offline check demo_uploads/3-bad-python-ravi`.

To use a real model, add `OPENAI_API_KEY` to `.env` and start with `scripts/run.sh --live`. Live calls cost money.

## Status
A working prototype on mock data: the people, connectors and rule packs are samples, the scanners are simple stand-ins, and nothing here is legal advice. [What it gets wrong, measured](docs/engineering/evaluation.md).

## Read more
| | |
|---|---|
| Why and for whom | [Overview](docs/product/overview.md) · [Journeys](docs/product/journeys.md) · [Metrics](docs/product/metrics.md) · [Roadmap](docs/product/roadmap.md) |
| How it works | [Architecture](docs/engineering/architecture.md) · [AI agents](docs/engineering/agents.md) · [EU AI Act check](docs/engineering/ai-act.md) · [Decisions](docs/engineering/decisions/README.md) |
| Can it be trusted | [Evaluation](docs/engineering/evaluation.md) · [Threat model](docs/engineering/threat-model.md) · [Scaling](docs/engineering/scaling.md) |
| Showing it | [Demo script](docs/engineering/DEMO.md) · [Inspiration](docs/inspiration.md) |

## Acknowledgements
The marketplace, telemetry and ablation ideas that shaped the roadmap come from Uber Engineering's post [How Uber Evals 1 Million Agent Skill Invocations a Month](https://www.uber.com/be/en/blog/optimizing-ubers-agent-skills/). This is an independent project, not affiliated with or endorsed by Uber.

## License
MIT. See [LICENSE](LICENSE).
