# Roadmap

**Audience:** product and engineering leads. "Built" means in this repository and covered by tests; "Designed" means described in [scaling](../engineering/scaling.md) only.

## Now (built)
- Intake of skills, n8n-style workflows and Python/TypeScript code with a manifest
- Security rules over deterministic scanners (secrets, writes, egress, risky calls, an n8n approval-aware walker)
- AI review with quote verification, tool-evidence replay and one-way fact overrides
- Country-law packs (EU GDPR, UK GDPR, US baseline) and company and team policy packs, as data with sign-off status
- Duplicate check, compare agent, fix agent, scope-auditing judge agent
- Human review with logged severity changes; audit log; Langfuse tracing; value dashboard
- Offline-first replay from a committed cache; evaluation against labelled submissions

## Next (in progress on the `showcase` branch)
- Ablation matrix: compare model, prompt version and tools on or off in one table
- A measured, per-model rate of dropped AI citations on a larger labelled set
- Behaviour-tag prototype: the LLM tags what code does from a closed vocabulary; law-pack rules apply the law to the tags; a "Not verified" status when nothing can confirm or deny

## Later (designed, not built)
- Code-derived facts feeding the country-law checks, so they do not rest only on the manifest
- Effect-graph profiles and a vector-search funnel for duplicate detection at scale
- Real gitleaks and Semgrep behind the same analyzer interface; a Power Automate walker; more n8n node types
- Sandboxed runs to observe real network behaviour

## Marketplace layer (designed, not built)
Inspired by the shared skill marketplace Uber describes (see [inspiration](../inspiration.md)): promotion tiers with rising review, a find-and-install flow ranked by usage and eval results, a CLI that installs role-specific bundles, and usage telemetry per tool. Retiring tools that nobody has used for a set period is **our own proposal**, not something the Uber post describes.

## Risks to the roadmap
- Tag recall may be too low to trust; the prototype reports it rather than hides it.
- Legal packs stay drafts until their owners sign them off.
- A live model can disagree with a label (see `s4`); the cache makes demos reproducible, the evaluation keeps them honest.
