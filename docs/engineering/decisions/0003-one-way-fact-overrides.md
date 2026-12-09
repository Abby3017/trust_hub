# ADR 0003: An AI finding may only tighten the manifest

## Context
Country-law checks read the manifest. A builder who writes `personal_data: false` switches them off, so the AI's discovery that the code handles personal data should re-run them.

## Decision
Only two kinds of verified finding correct the manifest, through `overrides.py`: `ai-personal-data` sets `personal_data` true and `ai-automated-decision` sets `privacy.automated_decision` true. The law and policy checks then run again on the corrected copy, and each new finding is tagged with the code line that caused it. The override can only move a value to the stricter setting.

## Consequences
- A wrong or injected AI answer cannot clear an obligation, only add one.
- Data location, transfer mechanism, lawful basis, retention and categories are still taken as declared. Closing that gap is the purpose of the behaviour-tag design in [scaling](../scaling.md).
