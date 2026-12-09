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

## Measuring how often the model cites code that is not there
The scorecard separates the **real model** from the **mock reviewer**. The mock plants one bad citation on purpose to test the verifier, so it is excluded from every rate. For real-model answers (live or replayed from the cache) `gate eval` reports:
- findings proposed (verified + dropped + unproven) and the **drop rate**: the quote was not in the tool;
- findings whose line number had to be corrected (the quote was right, the number wrong);
- findings lost because a cited tool call was not reproduced, and the number of tool calls made.

Latest committed run: 14 proposed, 1 dropped (7%), 0 line corrections, across 9 tools. That is one run on a tiny set: **a datapoint, not a rate**. Earlier logs show many "drops", but all were the one planted citation. A trustworthy rate needs a larger labelled set run live per model.

## Known limitations
- The secret and code scanners are regex stand-ins; they see only literal URLs written on the call line.
- Duplicate-check thresholds were tuned by eye on a 5-tool seed catalogue.
- Country rule packs are drafts, not signed off by Legal; the UK automated-decision rule comes from law-firm summaries.
- No sandbox run, so real network behaviour is never observed.
- The labelled set is 9 tools: enough to catch regressions, not to claim accuracy.

## Ablation matrix: did a change help, and is a piece still needed?
```bash
uv run gate --offline eval --matrix                          # replay only, free
uv run gate eval --matrix --models modelA,modelB --tools both --live   # fills missing answers; costs money
```
One full evaluation per setup (model by tools off or on, which also selects prompt version `review-v2` or `review-v3`), one row each: tiers, blocking cases caught, law status, findings proposed and dropped, line corrections, tool calls, tokens, cost and time. The method is the usual ablation: change one thing, re-run the same labelled set, and keep the piece only if the lighter row scores clearly worse. A tool is a candidate to remove when accuracy is unchanged and tool calls cost tokens and time.

Two safeguards:
- **Never spends money by accident.** Without `--live` it only replays the cache, even if a key is set.
- **Never shows a fake score.** A setup whose answers are not all in the cache would silently fall back to the mock reviewer, so it is printed as *incomplete* with the reason, not as a number.

Offline today, the default model with tools off is complete (8 of 9 tiers, 14 proposed, 1 dropped) and tools on is incomplete because that variant has not been run live. With only 9 tools, differences of one tier or one finding are noise; grow the labelled set before drawing conclusions.
