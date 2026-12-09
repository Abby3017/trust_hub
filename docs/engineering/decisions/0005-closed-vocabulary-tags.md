# ADR 0005: Behaviour tags from a closed vocabulary (proposed)

## Status
Proposed. The prototype is the next milestone; nothing here is built yet.

## Context
Country-law rules cannot see what the code does, and an LLM given the whole law is neither accurate nor auditable.

## Decision
Split the work. An LLM labels what code does using a fixed list of tags, without seeing the rules, and every tag must carry a verified quote. Legal-owned pack rules written in tag terms decide what the tags mean. A tag can raise an obligation but never clear one, and obligations that no tag can confirm or deny show as Not verified instead of Passed.

## Consequences
- Tagging cost is per tool, not per law: a new country is a new pack.
- The risk is a missed tag (false pass). Tag precision and recall must be measured before the tags are trusted.
- A free-text tag could not be matched by rules, hence the closed list.
