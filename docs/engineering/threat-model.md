# Threat model

**Audience:** security-minded reviewers. Scope: the gate itself, not the tools it reviews at runtime.

| # | Threat | Mitigation in the code | Residual risk |
|---|---|---|---|
| T1 | **Manifest lies** (says read-only, no personal data) | AI review compares claim with code; a verified contradiction corrects `personal_data` or `automated_decision` and re-runs the law and policy checks | Other manifest fields (data location, transfer mechanism, lawful basis, retention, categories) are taken as declared |
| T2 | **Hallucinated AI evidence** | Quote must be in the file; line recomputed; cited tool calls replayed; dropped findings counted | Rate on a real model is not yet measured on a large set (see [evaluation](evaluation.md)) |
| T3 | **Prompt injection in the tool's text** | Prompts treat tool text as data; AI findings can only add, never remove; judge flags injected instructions and answers that obeyed them | Regex injection patterns are incomplete |
| T4 | **Obfuscated secret** (`"sk-live-" + "4f9a..."`) | The AI review is told to look for split secrets | The regex scanner misses it; the gate depends on the AI for this case |
| T5 | **Dynamic call targets** (URL built from variables) | None in scanners; AI may notice | Scanners see only literal URLs on the call line |
| T6 | **Fix advice that weakens a control** | Prompt forbids it; judge's weakening guard checks the answer | Guard is pattern-based |
| T7 | **Non-determinism of a live model** | Cache replay; labelled evaluation; the reviewer layer is stored on each decision | A live run can disagree with a label (`s4`); it is reported, not hidden |
| T8 | **Out-of-date or unsigned law** | Packs are data with `draft` or `approved`; approval requires a named reviewer and date; each finding shows pack status; a source check can re-fetch each cited page | All packs are drafts today |
| T9 | **Data leaving to an LLM** | Only the manifest and tool files are sent; the builder's savings claim is excluded; company data is never sent | Tool files themselves may contain sensitive text; needs an approved in-region endpoint |
| T10 | **Reviewer overrides abused** | Severity changes need a reason, are logged, and cannot approve a blocked tool by themselves | A reviewer can lower a High to Medium; the log makes it auditable, not impossible |
| T11 | **Declared region differs from where the code connects** | Hosts and databases are read from the code; region from hostname, DNS plus cloud IP ranges; EU-06 and UK-06 block the region; an unknown region is Not verified | An address built at run time, a CDN or another provider is unknown; DNS shows the resolver which names were asked |
| T12 | **Missed or invented behaviour tags** | Quote check; closed vocabulary; tags can only tighten; partial reads shown as Not verified | Measured on 7 labelled tools: precision 60%, recall 71%, so a missed tag is still a false pass |

## Controls on intake and decisions
- A submission is refused if it holds a link, a `.env` file, a file over 200 KB or an unreadable workflow.
- Anything that looks like a secret is blanked before text is sent to a model.
- Builder and model text is escaped before it is shown.
- Lowering a finding or approving a tool needs a person on the roster who did not build it, and a submission can be decided only once.
- Identity is **not** authenticated: the app trusts the person picked in the sidebar. Real use needs sign-on.

## Not covered
Sandboxed observation of real behaviour, supply-chain risk in a tool's dependencies, authentication and authorisation (identity is a mock sidebar choice), multi-tenant isolation.
