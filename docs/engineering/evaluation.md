# Evaluation

**Audience:** engineers and anyone asking "how do you know it works?"

## Method
`gate eval` checks every folder in `data/submissions/` against `data/labels.json`, using a fresh temporary database and the seed catalogue. Labels state the expected tier, per-region status and top duplicate. **Labels are never edited to fit the output.** A known miss is recorded as such with a reason.

```bash
uv run gate --offline eval          # replay from the committed cache, no network
uv run gate eval                    # uses OpenAI if a key is set (costs money)
```
`--offline` must come before the subcommand. (It is the gate's flag; `uv run --offline` is a different, package-manager flag.)

## Latest results (committed cache, 9 submissions)
| Measure | Result |
|---|---|
| Tier correct | 8 of 9 |
| Blocking cases caught | 6 of 6 |
| Country-law status correct | 3 of 3 |
| Duplicate match correct | 1 of 1 |
| AI citations verified / dropped | 13 / 1 |
| Cost of the live run that produced the cache | about $0.0024 for 9 tools |

## The open failure: `s4-timesheet-anomaly`
Expected Tier 2, actual Blocked. The live model rated "emails anomaly details to managers" as a High undeclared data flow, which blocks. An earlier recorded answer rated it lower. This is the kind of disagreement the evaluation exists to surface. The label stays; whether the tool should block is a policy question for a human, and the case shows why the severity the model picks is the weakest link (see [ADR 0002](decisions/0002-quote-verification-and-evidence-replay.md)).

## What "dropped" does and does not tell you
One AI finding was dropped (its quote was not in the file). That is one real-model observation on one run: **not a rate**. Earlier logs show many "drops", but all were one deliberately planted bad citation used to test the verifier. A real rate needs a larger labelled set run live per model; that is the next measurement ([roadmap](../product/roadmap.md)).

## Known limitations
- The secret and code scanners are regex stand-ins; they see only literal URLs written on the call line.
- Duplicate-check thresholds were tuned by eye on a 5-tool seed catalogue.
- Country rule packs are drafts, not signed off by Legal; the UK automated-decision rule comes from law-firm summaries.
- No sandbox run, so real network behaviour is never observed.
- The labelled set is 9 tools: enough to catch regressions, not to claim accuracy.

## Planned
An ablation matrix (model by prompt version by tools on or off) printing accuracy, tokens, latency and tool calls side by side, so a model change can be tested for whether a prompt, context or tool is still needed.
