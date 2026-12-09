# User journeys

**Audience:** anyone who needs to see the product end to end. All names are mock data from `data/org.json`.

## 1. Builder: a clean tool passes
Omar uploads a month-end accrual workflow (`demo_uploads/2-good-workflow-omar/`). He reads from the ERP, waits for a manager approval step, then posts journals through the approved write connector.
- The workflow walker sees the write comes *after* an approval node, so it is not flagged.
- All four checks pass; the tool is Tier 2 (it writes) and goes to a manager.

## 2. Builder: a risky tool is blocked, and he learns how to fix it
Ravi uploads a staff-cost exporter (`demo_uploads/3-bad-python-ravi/`). His manifest says "read-only", `personal_data: false`.
- Scanners find a hard-coded key, a post to an unknown host, and an SQL `UPDATE`.
- The AI review quotes the lines that contradict the manifest and notices the HR roster call implies personal data.
- That correction re-runs the country-law checks: the UK and EU packs fail (data goes to the US with no transfer mechanism, no lawful basis), the US pack only warns.
- Result: **Blocked**. Each finding shows its line, the rule, and the law or policy section. Ravi asks the fix agent for steps, fixes the tool and resubmits.

## 3. Manager: review with evidence
Priya opens the queue. For a tool awaiting review she sees the tier, four check results, per-region status, similar existing tools and the AI's quoted evidence. She can:
- approve (refused automatically if the tool is blocked);
- reject with a comment;
- re-rank one finding, which requires a written reason and is logged.

## 4. Anyone: reuse before building
Before pushing, a builder can run the similarity check. The gate lists existing approved tools that look alike and a compare agent suggests reuse, extend or keep separate. This is advice only.

## Failure and edge paths worth knowing
- **No AI key:** the gate replays cached AI answers, then falls back to a built-in mock, and says which reviewer answered.
- **AI quotes a line that is not in the file:** the finding is dropped and counted.
- **Region with no rule pack:** a Medium `NO-PACK` finding; never silently approved.
