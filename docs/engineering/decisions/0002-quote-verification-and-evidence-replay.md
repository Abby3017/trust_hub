# ADR 0002: Verify every AI claim against the tool

## Context
A model can cite a line that is not in the file, or a tool result it never obtained.

## Decision
An AI finding must name a file and line and quote the line. `citations.py` keeps it only if the quote appears in the tool (whitespace-normalised) and recomputes the line number itself, because models often quote correctly but number wrongly. If a finding cites a read-only tool call (`declared_vs_used`, `tables_touched`, `lookup_rule`), the gate re-runs the call and drops the finding when the call was not in the model's own transcript or gives a different answer. Dropped findings are counted and logged.

## Consequences
- A fabricated quote cannot affect a decision.
- The quote proves the text exists; it does not prove the severity is right. Severity chosen by the model still decides whether a verified finding blocks. Mitigations: a manager can re-rank with a logged reason; a future change could require a deterministic fact behind any AI Blocker.
- The real drop rate is not yet measured on a large set.
