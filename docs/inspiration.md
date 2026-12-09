# Inspiration: Uber's skill marketplace

**Audience:** anyone asking where the ideas came from. This is an independent project. It is **not affiliated with or endorsed by Uber**, and it does not use Uber code or data.

## The source
Andrew Mager, Jason Varbedian and Uday Kiran Medisetty, *How Uber Evals 1 Million Agent Skill Invocations a Month* (Uber Engineering, November 2026): https://www.uber.com/be/en/blog/optimizing-ubers-agent-skills/. The post describes a shared marketplace of agent skills that grew from one skill to more than 5,000 in a year, and how Uber measures and evaluates them.

## What we took from it
| Idea in the post | How it shaped this project | Status here |
|---|---|---|
| A skill is a directory with a `SKILL.md` and optional scripts; stored in Git so each skill has an owner, a review and a history | The gate accepts skills as `SKILL.md` plus a manifest, alongside workflows and code | Built (intake) |
| Three tiers (Domain, Core, Always-on) with a rising quality bar; Core is "recommended, tested, and maintained by a team" | Tool tiers here (0 to 2, Blocked) are about risk; promotion tiers by quality are a separate idea | Designed, not built |
| A "find skills" flow that ranks candidates by evals and run counts into a quality score | Our duplicate check and compare agent help a builder find an existing tool; ranking by usage and evals is not built | Partly built (find similar), ranking not built |
| Usage statistics collected through OpenTelemetry in agent hooks; events carry no prompt text or file contents | Our telemetry plan keeps the same privacy rule; tracing today covers the gate's own AI calls via Langfuse, not tool usage | Designed, not built |
| Per-skill measures (usage, retention, reach, co-use, cost, context, latency, errors, tools, versions, agent, installs) | Our value dashboard shows claimed savings and review time saved; per-tool usage measures are future work | Designed, not built |
| Cost per invocation from session-cost snapshots around a call | Each AI call here logs tokens and cost; per-tool-use cost is not built | Partly built |
| Evals with golden cases, real prompts graded on trajectory, and a judge | `gate eval` grades a labelled set; a judge agent audits the AI calls | Built (small scale) |
| Ablation: replay the same prompts with and without a skill or with words removed | Our planned matrix runs model by prompt by tools on or off and reports accuracy, tokens and tool calls | Planned |
| "Evals that pass 70 to 90 percent of runs can be more useful than those that pass 100 percent" | We keep an honest failing case (`s4`) in the evaluation instead of tuning it away | Built |

## What this project adds
Uber's post is about measuring and improving skills that are already in a marketplace. This project is about the step before: a **pre-publication trust gate**.
- Deterministic security rules and a claim-versus-code AI review, with every AI claim verified against the code.
- Country-law and company-policy rule packs as reviewable data.
- Human approval, a full audit log and an offline-reproducible evaluation.

## Things we did not take from the post
- **Retiring tools unused for a set period** (for example three months) is our own proposal. The post says only that a skill can retire when a better model makes it unnecessary.
- The post does not describe a procedure for testing whether a **new model makes a specific skill, context or tool call redundant**. Our ablation matrix extends its with-and-without method to that question; it is our design, not theirs.
- The post does not give the quality-score formula, the ranking inputs or promotion thresholds, so we do not claim any.
