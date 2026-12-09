# Metrics and kill criteria

**Audience:** product and engineering leads. The point of this page: say in advance what would make us stop or redesign.

## Three assumptions the product depends on
| # | Assumption | If false |
|---|---|---|
| A1 | People want to build, share and run each other's tools | Drop catalogue and deploy features; keep a light security check, or stop |
| A2 | Reviewers trust the gate's evidence and it reduces their work | Demote the AI to explaining scanner and rule findings; re-run build vs buy |
| A3 | Teams really build duplicate tools and will reuse | Remove reuse features; keep a security-only gate |

## Kill metrics (decided at month 6 of a pilot)
| Metric | Definition | Redesign or stop if |
|---|---|---|
| **K1 Real use** | Share of published tools run weekly by someone other than the builder; active builders per month | below 30% run weekly by others, or builders flat for 3 months |
| **K2 Trust and burden** | Override rate (reviewer changes the gate's outcome), AI block precision, manager trust score (1 to 5), median review time against a manual baseline | override above 30%, AI block precision below 50%, trust below 3.5, or review time not at least 30% lower; stop at once on any incident traced to a gate-approved Tier 2 tool |
| **K3 Reuse** | Share of submissions that adopt or improve an existing tool; share of catalogue tools used by 2+ teams | below 10% adopt or improve and below 20% have 2+ teams |

Decision rule: K1 fails, drop the catalogue; K2 fails, redesign the AI part; K3 fails, shrink to security only; K1 and K2 fail, shut down.

## Engineering quality metrics (tracked today by `gate eval`)
| Metric | Meaning | Latest offline result |
|---|---|---|
| Tier correct | Gate tier equals the hand-written label in `data/labels.json` | 8 of 9 |
| Blocking cases caught | Planted unsafe tools that end Blocked | 6 of 6 |
| False blocks on clean tools | Clean tools wrongly blocked | 1 (see [evaluation](../engineering/evaluation.md): `s4`) |
| Country-law status correct | Per-region status matches labels | 3 of 3 |
| AI citations verified / dropped | Findings whose quote is in the file / not | 13 / 1 |
| AI review cost | Tokens and USD per submission | about $0.0003 per tool in the one live run |

## Instrumentation status
The audit log records submissions, checks, reviews, severity changes and fact overrides. Fields for trust score, review timing and the duplicate-choice reason were not in place when this was last checked; verify against `src/gate/audit.py` before relying on K2 or K3.

Run all the numbers on real tools in a **shadow mode** first (the gate checks but blocks nothing) so a baseline exists before any pilot.
