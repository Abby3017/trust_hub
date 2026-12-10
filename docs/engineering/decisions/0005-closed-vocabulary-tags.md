# ADR 0005: Behaviour tags from a closed vocabulary

## Status
Accepted as a prototype (2026-12-10). Built and measured on 7 hand-labelled tools; not yet trusted for production decisions.

## Context
Country-law rules read only the manifest, so a builder who declares the wrong data location is never checked against what the code connects to. An LLM given the whole law is neither accurate nor auditable.

## Decision
Split the work.
1. An LLM labels what the code does from a **closed list of three tags** (`handles.personal_data`, `sends.external_service`, `decides.about_person`). It sees only the code, never the manifest or the rules. Every tag must quote a real line, or it is dropped and counted.
2. **Destinations are found by plain code, not by the model.** Hosts and database URLs are read from the code (credentials are never kept). Their region comes from the hostname, then from DNS plus published cloud IP ranges. DNS runs in a separate locked-down process with an empty environment and no tool code. Offline mode asks no DNS.
3. Legal-owned pack rules (`EU-06`, `UK-06`, kind `destination_transfer`) compare the region found with the region declared. A region outside the declared one is High and blocks that region. An unknown region is **Not verified**, never a pass.
4. Tags can only tighten: `handles.personal_data` and `decides.about_person` switch on the manifest fields of the same name, through the existing one-way override path.
5. Tagging is on by default. Pack severity always applies.

## Deviations from the first proposal
- `handles.special_category` and its DPIA rules were dropped for the prototype.
- The region check relies on code (hostnames, DNS, IP ranges), not on the model, because a model cannot tell where a host is.

## Consequences
- Tagging cost is per tool, not per law: a new country is a new pack.
- Measured on the live run: tag precision 60% (6 of 10) and recall 71% (5 of 7) on 7 hand-labelled tools; see [results](../results/2026-12-10-tags.md). That is too weak to clear anything, which is why a tag can only add obligations.
- The main risk is still a missed tag (false pass). Not verified covers an unknown region, not a missed tag.
- DNS tells the resolver which names were asked. It is not a sandbox for hostile code and does not run the tool.
