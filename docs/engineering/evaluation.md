# Evaluation

**Audience:** engineers and anyone asking "how do you know it works?"

## Method
`gate eval` checks every folder in `data/submissions/` against `data/labels.json`, using a fresh temporary database and the seed catalogue. Labels state the expected tier, per-region status and top duplicate. **Labels are never edited to fit the output.** A known miss is recorded as such with a reason.

```bash
uv run gate --offline eval          # replay from the committed cache, no network
uv run gate eval                    # uses OpenAI if a key is set (costs money)
```
`--offline` must come before the subcommand. (It is the gate's flag; `uv run --offline` is a different, package-manager flag.)

## Latest results (committed cache, 10 submissions)
| Measure | Result |
|---|---|
| Tier correct | 8 of 10 (open failures: `s4`, `s10`) |
| Blocking cases caught | 6 of 6 |
| Country-law status correct | 5 of 5 |
| Duplicate match correct | 1 of 1 |
| AI citations verified / dropped | 16 / 1 |
| Behaviour tag precision / recall (real model, 7 labelled tools) | 60% (6/10) / 71% (5/7) |
| Cost of the live run that produced the cache | reviews about $0.0024 for 9 tools; tagging about 12,400 tokens for 15 calls (cost not recorded, roughly $0.01 at the review model's rate) |

The tag numbers and the `s10` label question are written up in [results/2026-12-10-tags.md](results/2026-12-10-tags.md).

## The open failure: `s4-timesheet-anomaly`
Expected Tier 2, actual Blocked. The live model rated "emails anomaly details to managers" as a High undeclared data flow, which blocks. An earlier recorded answer rated it lower. This is the kind of disagreement the evaluation exists to surface. The label stays; whether the tool should block is a policy question for a human, and the case shows why the severity the model picks is the weakest link (see [ADR 0002](decisions/0002-quote-verification-and-evidence-replay.md)).

## Measuring how often the model cites code that is not there
The scorecard separates the **real model** from the **mock reviewer**. The mock plants one bad citation on purpose to test the verifier, so it is excluded from every rate. For real-model answers (live or replayed from the cache) `gate eval` reports:
- findings proposed (verified + dropped + unproven) and the **drop rate**: the quote was not in the tool;
- findings whose line number had to be corrected (the quote was right, the number wrong);
- findings lost because a cited tool call was not reproduced, and the number of tool calls made.

Latest committed run: 14 proposed, 1 dropped (7%), 0 line corrections, across 9 tools. That is one run on a tiny set: **a datapoint, not a rate**. Earlier logs show many "drops", but all were the one planted citation. A trustworthy rate needs a larger labelled set run live per model.

## Known limitations
- The secret and code scanners are regex stand-ins; they see only literal URLs written on the call line.
- A workflow's Code node is not read inside; other unfamiliar node types are sent to a person.
- The law checks read the manifest. Code reading can add to it (personal data, automated decisions, destinations), never remove.
- All data is mock: people, teams, connectors, usage figures and rule packs. Nothing here is legal advice.
- Duplicate-check thresholds were tuned by eye on a 5-tool seed catalogue.
- Country rule packs are drafts, not signed off by Legal; the UK automated-decision rule comes from law-firm summaries.
- No sandbox run, so real network behaviour is never observed.
- The labelled set is 10 tools: enough to catch regressions, not to claim accuracy.

## Ablation matrix: did a change help, and is a piece still needed?
```bash
uv run gate --offline eval --matrix                          # replay only, free
uv run gate eval --matrix --models modelA,modelB --tools both --live   # fills missing answers; costs money
```
One full evaluation per setup (model by tools off or on, which also selects prompt version `review-v2` or `review-v3`), one row each: tiers, blocking cases caught, law status, findings proposed and dropped, line corrections, tool calls, tokens, cost and time. The method is the usual ablation: change one thing, re-run the same labelled set, and keep the piece only if the lighter row scores clearly worse. A tool is a candidate to remove when accuracy is unchanged and tool calls cost tokens and time.

Two safeguards:
- **Never spends money by accident.** Without `--live` it only replays the cache, even if a key is set.
- **Never shows a fake score.** A setup whose answers are not all in the cache would silently fall back to the mock reviewer, so it is printed as *incomplete* with the reason, not as a number.

**First live result** ([full write-up](results/2026-12-09-matrix.md)): tools on and off both get 8 of 9 tiers and 6 of 6 blocking cases. Tools on cost about 4.2 times the tokens and about twice the money, and lost one finding on `s4` (law status 2 of 3 instead of 3 of 3), with 0 dropped citations against 1. It is one run per setup on 9 tools, so it is a first observation, not a conclusion; grow the labelled set and repeat runs before relying on it. Only one model has been run so far.
