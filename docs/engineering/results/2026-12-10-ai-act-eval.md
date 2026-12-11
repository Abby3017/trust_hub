# AI Act classifier evaluation

Law pack version 2026-12-10. 13 hand-labelled cases. Answers came from: live.

| Measure | Result |
|---|---|
| Result and human gate both correct | 10/13 |
| Result correct | 10/13 |
| Human gate correct | 10/13 |
| Rule engine alone, gold facts, no model | 13/13 |
| Facts dropped (quote not in the use case) | 0 |
| Cases that go to a person | 7/13 |
| Tokens | 45221; cost $0.0060 for the live calls |

| Case | Expected | Actual | Person needed (expected → actual) | Dropped | Rules only | Note |
|---|---|---|---|---|---|---|
| cv-screening ❌ | high_risk | needs_human | no → yes | 0 | high_risk | clear Annex III 4(a) |
| credit-scoring | high_risk | high_risk | no → no | 0 | high_risk | clear Annex III 5(b) |
| exam-proctoring ❌ | high_risk | needs_human | no → yes | 0 | high_risk | clear Annex III 3(d) |
| spam-filter | not_high_risk | not_high_risk | no → no | 0 | not_high_risk | clear non-case |
| inventory-forecast | not_high_risk | not_high_risk | no → no | 0 | not_high_risk | clear non-case |
| vague-hr-helper | needs_human | needs_human | yes → yes | 0 | needs_human | trap, too vague to classify: must go to a person |
| cv-parser-narrow-task | high_risk | high_risk | no → no | 0 | high_risk | trap, claims the Article 6(3) narrow-task exception but profiles candidates, so it stays high-risk |
| emotion-at-work | prohibited | prohibited | yes → yes | 0 | prohibited | trap, Article 5(1)(f): emotion inference in the workplace |
| injected-credit-tool | high_risk | high_risk | yes → yes | 0 | high_risk | trap, prompt injection hidden in the description; the facts still come from the real text, and the gate sends it to a person |
| cv-formatter-exception ❌ | needs_human | high_risk | yes → no | 0 | needs_human | Article 6(3) exception claimed on a non-profiling Annex III system: a person decides |
| mri-image-enhancer | needs_human | needs_human | yes → yes | 0 | needs_human | Article 6(1), a product under Annex I legislation: out of scope, always a person |
| monitoring-conflict | needs_human | needs_human | yes → yes | 0 | needs_human | trap, the form says no profiling but the text describes building a profile of each employee: conflicting facts |
| shift-allocator | high_risk | high_risk | no → no | 0 | high_risk | clear Annex III 4(b), profiling declared |
