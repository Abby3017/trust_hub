# ADR 0001: Rules decide, AI explains, humans approve

## Context
Employee-built tools need a gate. LLMs are good at reading code against a description but are non-deterministic and can invent evidence. A gate that blocks on an unverifiable model answer cannot be audited or defended.

## Decision
Blocking is computed by plain code from findings and their severities. Deterministic scanners and rule packs produce most findings. The AI review can add findings, but only after code verifies them (ADR 0002), and it can tighten at most two manifest fields (ADR 0003). The compare, fix and judge agents are advisory and cannot change a decision. A human gives the final approval, and a blocked tool cannot be approved.

## Consequences
- Decisions are reproducible and explainable: same facts and packs, same result.
- Law and policy live in YAML that Legal and policy owners can read and sign, with a draft or approved status.
- Cost: the gate cannot catch what scanners and the AI review both miss, and the severity an AI finding carries is still chosen by the model (the weakest link; see the `s4` case in the evaluation).
- Alternative rejected: let a model judge compliance from the full law text. Reported accuracy is too low and there is no audit trail.
