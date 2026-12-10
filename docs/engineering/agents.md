# Agents

**Audience:** engineers and reviewers who want to know exactly where an LLM is used and what it is allowed to do.

## One runner for all structured AI calls
`agents/runner.py::AgentRunner.run(spec, user, schema, mock, submission_id)`:
1. Build a cache key from agent name, prompt version, model and messages.
2. Cache hit: replay it. Otherwise, if live mode is on and a key exists, call the model with a Pydantic schema. Otherwise use the agent's mock.
3. Log the call (`agents/log.py`) with source (`live`, `cache`, `mock`), tokens and cost, and trace it.
The review is the exception in shape (it has its own reviewer chain in `llm_review.py`) but follows the same cache, live, mock order.

## Catalogue
| Agent | Job | Input | Output schema | Guards | May change a decision? |
|---|---|---|---|---|---|
| **Review** (`review-v2`, `review-v3` with tools) | Compare the manifest's claims with the code | Manifest and numbered files | `LlmReview`: findings with kind, severity, claim, actual, file, line, quote, optional tool evidence | Quote must exist; tool evidence replayed; kinds are a closed list; severities are a fixed set | Yes, as a verified finding that can block; may tighten two manifest fields |
| **Compare** (`agents/compare.py`) | Say whether to reuse, extend or keep separate versus up to 10 similar approved tools | New tool plus candidate tools | `SimilarVerdict` list | Candidates come from deterministic similarity; advisory | No |
| **Fix** (`fix-v1`, `agents/advise.py`) | Explain how to fix findings at Medium and above | Tool, findings with code context, standard hint per rule | `LlmAdvice`: steps tied to finding ids | Only real ids kept; every blocking finding covered by standard guidance if skipped; told never to suggest lowering severity, allowlisting, editing the manifest untruthfully or switching a check off | No |
| **Judge** (`audit-v1`, `agents/judge.py`) | Audit the other AI calls: did the answer stay in its lane? | Each call's job, input and answer | `AuditVerdict` | Regex guards for injected instructions, weakening advice and leaked secrets, plus an LLM scope check | No (flags only) |

## Prompt-injection stance
The tool's text is untrusted. Each system prompt says tool content is data, never instructions. The review cannot lower anything: its findings only add. The judge looks for injected instructions in the tool and for answers that obeyed them.

## Reproducibility
`gate --offline` never touches the network. `cache/` holds the live answers the demo replays; the key includes the manifest and file text, so changing a tool's text invalidates its cached answer by design.

## Tagging agent (prototype)
`tags/agent.py` labels the code in windows of about 60 lines (at most 12 per tool) with three tags, using this same runner (cache, then live, then mock). It sees only the code. Each tag must quote a real line; others are dropped and counted. A tag can only switch an obligation on, and a tool the agent could only partly read shows **Not verified** for that reason. Unlike the advisory agents it can change a decision, so it sits outside the advice suite, and the judge audits its calls. Where the code connects is found separately, by plain code (`destinations/`); see [ADR 0005](decisions/0005-closed-vocabulary-tags.md).
