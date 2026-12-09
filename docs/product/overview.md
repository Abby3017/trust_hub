# Product overview

**Audience:** product and engineering leads deciding whether to build or buy a gate for employee-built AI tools.
**Status:** MVP built and evaluated on mock data. Pilot not run.

## The problem
Employees now build their own AI tools: skills (prompt packs), workflows (n8n-style flows) and code. Three things go wrong at once:

1. **Nobody knows what a tool really does.** A manager asked to approve one sees a description, not behaviour. "Read-only" tools turn out to write to databases; "anonymised" summaries keep names.
2. **Teams rebuild the same tool.** Fixes found by one team never reach the others.
3. **Rules differ by country and by team.** A tool that is fine in the US can break GDPR in the EU, and a team policy can forbid what the company policy allows.

## The product
One place to **submit, check, share and reuse** these tools. A builder submits a tool with a short manifest (`tool.yaml`) saying what it claims to do. The gate runs four checks and shows a manager a single evidence page:

| Check | What it answers | Decided by |
|---|---|---|
| Security rules | Secrets, undeclared writes and outside calls, shell/eval | Deterministic scanners and rules |
| AI review | Does the code do what the manifest claims? | An LLM, with every claim verified against the code |
| Country law | Is it allowed in each region it is meant for (EU, UK, US)? | Rule packs a lawyer can read and sign |
| Company and team policy | Does it break an internal policy? | Rule packs owned by the policy owner |

A manager approves or rejects. Approved tools enter a catalogue that shows reuse and the time and money saved.

## Principle
**Rules decide, AI explains, humans approve.** An AI claim can affect a decision only after code has checked it against the tool's own text.

## Personas
| Persona | Job to be done | What they see |
|---|---|---|
| **Builder** (for example an analyst who built a cost exporter) | "Share my tool without waiting weeks, and know what to fix." | Findings with the exact line, the law or policy behind each, fix steps, and similar tools that already exist |
| **Manager / reviewer** | "Approve with confidence, quickly." | One page: what the tool does, what it touches, which checks failed, per-region status; can re-rank a finding with a written reason |
| **Platform / governance team** | "Keep the rules current and prove what happened." | Rule packs as data with sign-off status, an audit log, an evaluation report |

## Goals
- Make claim-versus-behaviour visible to a reviewer in minutes.
- Block clearly unsafe tools without a human; leave judgement calls to people.
- Reduce duplicate builds.
- Make every decision explainable and auditable.

## Non-goals (today)
- Running tools in a sandbox. Behaviour is read from code, not observed.
- Replacing Legal. Country and policy packs are drafts until their owners sign them off.
- Real secret and code scanning. The scanners are simple stand-ins for gitleaks and Semgrep.
- A runtime, scheduler or marketplace for executing tools.

## Where to go next
[Journeys](journeys.md) · [Metrics and kill criteria](metrics.md) · [Roadmap](roadmap.md) · [Architecture](../engineering/architecture.md) · [Inspiration](../inspiration.md)
