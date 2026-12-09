# ADR 0004: Cache, then live, then mock

## Context
A demo or a review must give the same answer without a network or a key, and live calls cost money.

## Decision
Every AI call goes through a cache keyed by agent, prompt version, model and exact input. With no hit it calls the model only when a key exists and live mode is on; otherwise it uses a built-in mock. The decision records which reviewer answered. The browser app is offline by default; the command line uses a key whenever one is set, and `gate --offline` forces replay.

## Consequences
- The committed `cache/` makes the demo and CI deterministic and free.
- Editing a tool's text invalidates its cached answer, by design; renaming the sample company required regenerating it.
- Pitfall: `uv run --offline` is a package-manager flag and does not stop the gate calling the model; use `gate --offline`.
