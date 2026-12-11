# Five-minute demo

**Audience:** a reviewer or interviewer. Needs no API key: the AI answers replay from the committed cache.

```bash
scripts/setup.sh      # once: dependencies, .env (no keys), demo data
scripts/run.sh        # http://localhost:8501
```

| Min | Do | Say |
|---|---|---|
| 0:00 | Pick **omar.k** (Builder), upload both files from `demo_uploads/2-good-workflow-omar/`, submit | "A workflow that writes to the ERP only after a manager approval step. The walker follows the graph and sees the approval, so all four checks pass. Tier 2 because it writes." |
| 1:00 | Switch to **ravi.p**, upload `demo_uploads/3-bad-python-ravi/` | "His manifest says read-only and no personal data. Same gate." |
| 1:30 | Open the findings | "Scanners found the key, the unknown host and the SQL update. These severities are fixed in code. The AI review caught the claim versus code: read-only, but it updates a table." |
| 2:30 | Open a UK or EU finding tagged "AI-verified code fact" | "The AI noticed the roster call means personal data. That corrected one field in the manifest, and the law pack then fired: transfer to the US with no mechanism, no lawful basis. The AI never judged the law; a rule pack did." |
| 3:15 | Show the AI evidence line and the dropped count | "Every AI finding must quote a real line. If the quote is not in the file, it is dropped before it can affect anything." |
| 3:45 | Click for fix advice | "A separate agent explains how to fix each finding, grounded in the real finding ids, and is told never to suggest weakening a check. A judge agent audits it." |
| 4:15 | Switch to **priya.n** (Manager), open the queue, try to approve Ravi's tool | "Blocked tools cannot be approved. She can re-rank a finding, but only with a written reason, and it is logged." |
| 4:45 | `uv run gate --offline eval` then `uv run gate --offline eval --matrix` | "Evaluation against labelled cases: 8 of 10 tiers; the open failure is shown, not hidden. The matrix compares the reviewer with and without tools from a real live run: same accuracy, about four times the tokens, so the tools are not earning their cost on this set yet." |

## Questions to expect
- *How often does the model cite code that is not there?* One drop out of 14 proposed findings on one live run: a single observation, not a rate. The counters exist; the next step is a larger labelled run per model.
- *Why not give the model the whole law?* Reported accuracy is low and there is no audit trail. The design splits it: an LLM tags behaviour, rules apply the law ([ADR 0005](decisions/0005-closed-vocabulary-tags.md)).
- *What stops the AI from clearing a violation?* Overrides only tighten, and only two fields ([ADR 0003](decisions/0003-one-way-fact-overrides.md)).

## EU AI Act on upload
As Omar (Builder), upload `demo_uploads/7-eu-cv-shortlist-omar`. The screen asks the AI Act questions (already filled from `tool.yaml`); submit. The fifth check reads **Needs sign-off**, with Annex III 4(a) and the profiling rule quoted. Approving it needs a written reason.
