# Architecture

**Audience:** engineers reviewing or extending the gate. **Source of truth:** `src/gate/service.py` (`GateService._check`).

## Shape
A submission is a folder: `tool.yaml` (the **claim**) plus the tool's files (what it **does**). The gate turns that into a `Decision` in a fixed order. Everything that can block a tool is deterministic or verified by code; the LLMs advise.

```mermaid
sequenceDiagram
    autonumber
    participant B as Builder
    participant S as GateService
    participant A as Analyzers (regex, graph walk)
    participant R as RuleSet
    participant AI as AI review
    participant V as Verifier (code)
    participant L as Law and policy packs
    participant G as Agents (compare, fix, judge)
    participant M as Manager

    B->>S: submit folder
    S->>A: run applicable analyzers
    A-->>S: Facts (what was seen, no judgement)
    S->>R: evaluate(manifest, facts, org policy)
    R-->>S: security findings (fixed severities)
    S->>AI: manifest + files (not facts, not findings)
    AI-->>V: findings with file, line, quote
    V-->>S: only findings whose quote is in the file
    S->>S: verified findings may correct two manifest fields
    S->>L: evaluate on the manifest, then on each corrected copy
    L-->>S: country-law and policy findings
    S->>G: duplicate check and compare (advice only)
    S-->>M: Decision (tier, findings, per-region status)
    M->>S: approve or reject (blocked tools cannot be approved)
```

## Three kinds of output
| Term | Meaning | Example | Produced by |
|---|---|---|---|
| **Fact** | What was seen; no judgement, no severity | "SQL write at `main.py:17`" | Analyzers |
| **Finding** | A problem with a severity | "Says read-only but writes", Blocker | Rules, AI review, law and policy packs |
| **Decision** | Blocked, or Tier 0 to 2 | Blocked | Plain code reading severities |

Tier rule (`Decision.tier` in `models.py`): any finding at High or above with no region blocks the tool; otherwise the tier is the highest access tier (Tier 1 reads internal systems; Tier 2 writes, personal data, sensitive class, or company data to an LLM). Country-law findings are per region: the tool is blocked overall only if every region it targets is blocked.

## Trust boundaries: who may do what
| Component | Deterministic | Can contribute to a block | Can change the manifest | Notes |
|---|---|---|---|---|
| Analyzers (`analyzers/`) | Yes | No (facts only) | No | Regex stand-ins for gitleaks and Semgrep; an n8n graph walker; a skill scanner |
| Security rules (`rules.py`) | Yes | Yes, fixed severities | No | Compare manifest, facts and org policy |
| AI review (`ai_review.py`, `llm_review.py`) | No | Yes, but only after verification | Only `personal_data` and `automated_decision`, only to the stricter value | Sees manifest and files only |
| Country-law packs (`regions.py`) | Yes | Yes, per region | No | Read the manifest only |
| Company and team packs (`team_policy.py`) | Yes | Yes | No | Read manifest and facts |
| Similarity (`similarity.py`) | Yes | No | No | TF-IDF, shingles, Jaccard |
| Compare agent | No | No | No | Reuse, extend or keep separate |
| Fix agent | No | No | No | Plain-language steps, grounded in real finding ids |
| Judge agent | No | No | No | Audits the other AI calls for staying in scope |
| Manager | n/a | Final approve or reject | No | May re-rank a finding with a logged reason; cannot approve a blocked tool |

## Where the AI is constrained
1. **Quote verification** (`citations.py`): a finding must quote an existing line; the line number is recomputed by code.
2. **Evidence replay** (`ai_review.py::_prove`): if a finding cites a read-only tool call, the gate re-runs it and drops the finding if it was not made or does not reproduce.
3. **One-way overrides** (`overrides.py`): a verified finding can only make a manifest field stricter, and only for two fields.
4. **Structured output**: every agent returns a Pydantic schema; ids are checked against the real findings.
5. **Cache, then live, then mock** (`AgentRunner`, `CachedReviewer`): runs are reproducible offline; the reviewer that answered is recorded on the decision.
6. **Behaviour tags and destinations** (`tags/`, `destinations/`, `code_rules.py`): the tagging model only labels; where code connects is read by plain code and resolved in a locked-down DNS-only process; pack rules decide. A tag can only tighten, and an unknown region reads as Not verified.
7. **Everything is logged and traced**: an audit log and optional Langfuse traces tie each AI call, its input and its audit verdict to the submission.

## Modules
| Area | Files |
|---|---|
| Orchestration | `service.py`, `pipeline.py`, `app.py`, `cli.py` |
| Deterministic checks | `analyzers/*`, `rules.py`, `regions.py`, `team_policy.py`, `policy.py` |
| EU AI Act classifier | `aiact/*`, `data/ai-act-pack/` (see [ai-act](ai-act.md)) |
| Code reading | `tags/*`, `destinations/*`, `code_rules.py` |
| AI | `ai_review.py`, `llm_review.py`, `citations.py`, `overrides.py`, `tools/toolbox.py`, `agents/*` |
| Data (owned by non-engineers) | `data/policy-packs/*.yaml`, `data/team-policies/*.yaml`, `data/connectors.json`, `data/org.json` |
| Product surface | `ui.py` (Streamlit), `store.py`, `audit.py`, `value.py`, `likes.py` |
| Quality | `eval.py`, `data/labels.json`, `tests/` |

## Known simplifications
Single process, SQLite, mock identity (a person picked in the sidebar), regex scanners, no sandbox. See [threat model](threat-model.md) and [scaling](scaling.md).
