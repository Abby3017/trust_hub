import argparse
import json
from datetime import datetime
from pathlib import Path

from gate.app import build_service
from dotenv import load_dotenv

from gate.demo import load_mock, reset_demo, usage_from
from gate.agents.runner import make_runner
from gate.errors import GateError
from gate.eval import run_eval
from gate.matrix import default_models, run_matrix, variants
from gate.matrix import to_markdown as matrix_markdown
from gate import tracing
from gate.llm_review import PROMPT_NAME, PROMPT_VERSION, SYSTEM_PROMPT, TOOLS_NOTE, TOOLS_PROMPT_VERSION, make_reviewer, review_label
from gate.models import Decision, Finding, Manifest, Severity, SimilarTool, SimilarVerdict
from gate.observability import configure
from gate.regions import load_packs, verify_sources
from gate.service import CheckResult
from gate.value import project, tools_csv


def _where(finding) -> str:
    return f"  ({finding.evidence.layer} @ {finding.evidence.location})" if finding.evidence else ""


def _line(f) -> str:
    changed = f"  [was {f.default_severity.label}]" if f.severity != f.default_severity else ""
    return f"  {f.id:<4}{f.severity.label.upper():<8}{f.message}{_where(f)}{changed}"


def _print_similar(found: list[SimilarTool]) -> None:
    print("Similar tools already in the catalogue (advisory; reuse one, or say how yours differs):")
    for t in found:
        parts = ", ".join(f"{name} {value}" for name, value in (("purpose", t.purpose), ("same systems", t.systems), ("implementation", t.implementation)) if value is not None)
        print(f"  - {t.name}  ({t.team}, owner {t.owner}, id {t.id})  {t.level.upper().replace('-', ' ')} {t.score}  [{parts}]")


def _details(f: Finding) -> None:
    if f.triggered_by:
        print(f"        Triggered by {f.triggered_by}")
    if f.law:
        print(f"        Fails {f.law.ref}: {f.law.provision}")
        print(f"        It requires: {f.law.requirement}")
        print(f"        {f.law.url}  (rule pack: {f.law.pack} {f.law.pack_version}, {f.law.pack_status})")
    if f.policy:
        print(f"        Breaks {f.policy.pack} ({f.policy.scope}), {f.policy.source}")
        print(f"        It requires: {f.policy.requirement}")
        print(f"        Owner: {f.policy.owner} (version {f.policy.version}, {f.policy.status})")


def _print_advice(name: str, advice) -> None:
    print(f"How to fix {name}" + (f" (model {advice.model}, {advice.source})" if advice.source != "mock" else "") + ":")
    print(f"  {advice.summary}")
    for n, s in enumerate(advice.steps, 1):
        print(f"  {n}. [{', '.join(s.finding_ids)}] {s.problem}")
        print(f"     fix: {s.how_to_fix}")
        if s.example:
            print("     example:\n" + "\n".join(f"       {line}" for line in s.example.splitlines()))
        if s.how_to_verify:
            print(f"     check: {s.how_to_verify}")


def _print_value(report, csv_path: str | None, per_month: int | None) -> None:
    t = report.total
    chf = lambda x: f"CHF {x:,.0f}"  # noqa: E731
    print("Value of the gate and its tools (builders' figures are claims; review times and rates are placeholder assumptions)")
    print(f"  Tools checked {t.tools_checked}, live {t.tools_live}, with a claim {t.claims}")
    print(f"  Saved by users to date:  {t.hours_saved_to_date:,.0f} h = {chf(t.builder_chf_to_date)} (claimed; yearly run-rate of live tools {chf(t.yearly_run_rate_chf)})")
    print(f"  Review time saved:       {t.review_hours_saved:,.0f} h = {chf(t.review_chf_saved)} (managers, security, legal)")
    print(f"  Duplicate builds flagged: {t.duplicates_flagged} = {chf(t.duplicate_chf)} (estimate)")
    print(f"  AI cost:                 {chf(t.ai_cost_chf)}")
    print(f"  Net value:               {chf(t.net_chf)}")
    print(f"  Likes from colleagues:   {t.likes} (counted, not priced)")
    print(f"  Counted, not priced:     {t.blocked} blocked, {t.secrets_caught} with a secret caught")
    print("By team:")
    for team, x in report.by_team.items():
        print(f"  - {team}: live {x.tools_live}, users saved {x.hours_saved_to_date:,.0f} h ({chf(x.builder_chf_to_date)}), review saved {x.review_hours_saved:,.0f} h ({chf(x.review_chf_saved)}), net {chf(x.net_chf)}, likes {x.likes}")
    if per_month:
        p = project(report, per_month)
        print(f"What if {per_month} tools are submitted every month: {chf(p.run_rate_chf)} a year after 12 months ({p.tools_in_a_year} tools, {p.approval_rate:.0%} approved; a what-if, not a forecast)")
    if csv_path:
        Path(csv_path).write_text(tools_csv(report))
        print(f"Per-tool table written to {csv_path}")


def prompts_to_sync() -> list[tuple[str, str, str]]:
    from gate.agents import advise, compare, judge

    return [(PROMPT_NAME, SYSTEM_PROMPT, PROMPT_VERSION), (PROMPT_NAME, SYSTEM_PROMPT + TOOLS_NOTE, TOOLS_PROMPT_VERSION)] + [(m.SPEC.prompt_name, m.SPEC.system, m.SPEC.version) for m in (compare, advise, judge)]


def _print_agents(name: str, calls) -> None:
    print(f"AI calls for {name} and the audit of each:")
    for c in calls:
        how = "" if c.source == "mock" else f"{c.model}, {c.source}; "
        status = c.audit.status.upper() if c.audit else "the auditor itself, not audited" if c.agent == "audit" else "NOT AUDITED"
        print(f"  - {c.agent} ({how}prompt {c.prompt_version}; {c.input_tokens} tokens): {status}")
        for t in (c.output or {}).get("tool_calls", []):
            print(f"      tool {t['name']}({json.dumps(t['args'])}): {t['output'].get('summary', '')}")
        if c.audit:
            for issue in c.audit.issues:
                print(f"      FLAGGED: {issue}")
            print(f"      guards: {', '.join(g.name + (' ok' if g.ok else ' FAILED') for g in c.audit.guards)}" + (f"; judge: {c.audit.judge}" if c.audit.judge else ""))


VERDICT_LABEL = {"same-job": "SAME JOB", "partial-overlap": "PARTIAL OVERLAP", "different": "DIFFERENT"}
ACTION_LABEL = {"reuse": "reuse it", "extend": "extend it", "separate": "publish separately"}


def _print_compare(verdicts: list[SimilarVerdict]) -> None:
    print("AI comparison with similar tools (advisory):")
    for v in verdicts:
        print(f"  - {v.name}: {VERDICT_LABEL[v.verdict]} -> {ACTION_LABEL[v.recommendation]}")
        for label, items in (("same", v.same), ("differs", v.differences)):
            if items:
                print(f"      {label}: " + "; ".join(items))
        if v.how_to_reuse:
            print(f"      how: {v.how_to_reuse}")


def _print_decision(m: Manifest, d: Decision) -> None:
    print(f"{m.name} v{m.version}  [{m.type} / {m.team}]")
    print(f"Decision: {d.summary()}")
    print("Checks:")
    for n, check in enumerate(d.checks(), 1):
        print(f"  {n}. {check.name}: {check.status}" + (f" ({check.detail})" if check.detail else ""))
    for r in d.access:
        print(f"  - {r.tier.label}: {r.message}")
    if d.destinations:
        print("Where the code connects (read from the code, never run):")
        for x in d.destinations:
            print(f"  - {x.host} ({x.kind}) @ {x.location}: {x.region or 'unknown'}: {x.how}")
    if d.tags or d.tag_coverage:
        print(f"Behaviour tags ({d.tag_coverage or 'tagging off'}):")
        for t in d.tags:
            print(f"  - {t.tag}{f' [{t.attr}]' if t.attr else ''} @ {t.citation.location}" + (f"  ({t.corroborated_by})" if t.corroborated_by else "  (model only)"))
    if d.model_calls or d.personal_tables:
        print("Read from the code by plain matching:")
        for r in d.model_calls:
            print(f"  - calls an AI model @ {r.location}")
        for r in d.personal_tables:
            print(f"  - queries {r.value} @ {r.location}")
    if d.ai_act:
        print(f"EU AI Act (checked because the tool {d.ai_act_note}; {d.ai_act.source}):")
        for c in d.ai_act.citations:
            print(f"  - {c.ref}" + (f'  because: "{c.quote}"' if c.quote else ""))
        for r in d.ai_act.verdict.human_reasons:
            print(f"  - person needed: {r}")
    if d.unverified:
        print("Could not be verified:")
        for u in d.unverified:
            print(f"  - [{u.rule}] {u.region.upper()}: {u.message}")
    general = sorted((f for f in d.findings if f.region is None), key=lambda f: -f.severity)
    if general:
        print("Findings (High and above block):")
        for f in general:
            print(_line(f).replace(f.message, f"[{f.rule}] {f.message}", 1) if f.policy else _line(f))
            _details(f)
    for region in d.regions:
        print(f"Region {region.upper()}: {d.region_status(region).upper()}")
        for f in sorted((f for f in d.findings if f.region == region), key=lambda f: -f.severity):
            print(_line(f).replace(f.message, f"[{f.rule}] {f.message}", 1))
            _details(f)
    if d.similar:
        _print_similar(d.similar)
    if d.compare:
        _print_compare(d.compare)


def _print_check(result: CheckResult) -> None:
    _print_decision(result.manifest, result.decision)
    if result.ai:
        cached = ", from cache" if result.ai.cached else ""
        print(f"AI review ({result.ai.layer}{cached}): {result.ai.verified} verified finding(s)" + (f" ({result.ai.corrected} with the line corrected from the quote)" if result.ai.corrected else "") + f", {result.ai.dropped} dropped (quote not in the tool)" + (f", {result.ai.unproven} dropped (tool evidence not proven)" if result.ai.unproven else "") + (f", {result.ai.tools} tool call(s)" if result.ai.tools else ""))
    print("Layers: " + ", ".join(f"{s.layer} {s.duration_ms}ms" for s in result.layers))
    print(f"Submission id: {result.id}")


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="gate", description="AI Trust Hub, part 1")
    p.add_argument("--data", type=Path, default=Path("data"), help="folder with org.json, connectors.json, policy-packs/")
    p.add_argument("--db", default="gate.db")
    p.add_argument("--log-file", type=Path, default=Path("gate.log"))
    p.add_argument("--offline", action="store_true", help="never call OpenAI; replay cached reviews, else use the mock")
    sub = p.add_subparsers(dest="command", required=True)

    sub.add_parser("check", help="analyse a submission folder").add_argument("folder", type=Path)
    sub.add_parser("similar", help="before pushing: is something like this already in the catalogue?").add_argument("folder", type=Path)
    sub.add_parser("seed", help="load a folder of tools into the catalogue").add_argument("folder", type=Path)
    sub.add_parser("compare", help="before pushing: the similar tools, plus the compare agent's read of up to 10 of them").add_argument("folder", type=Path)
    sub.add_parser("show", help="show a checked submission").add_argument("id")
    sub.add_parser("agents", help="show the AI calls made for a checked tool and the audit of each").add_argument("id")
    sub.add_parser("advise", help="ask the fix agent how to fix a checked tool's problems").add_argument("id")

    sev = sub.add_parser("severity", help="change the severity of a finding (reviewer's call)")
    sev.add_argument("id")
    sev.add_argument("finding")
    sev.add_argument("level", choices=[s.name.lower() for s in Severity])
    sev.add_argument("--by", required=True)
    sev.add_argument("--reason", required=True)

    review = sub.add_parser("review", help="approve or reject a checked submission")
    review.add_argument("id")
    review.add_argument("outcome", choices=["approved", "rejected"])
    review.add_argument("--by", required=True)
    review.add_argument("--comment", default="")

    ev = sub.add_parser("eval", help="grade every submission against labels.json and write a report")
    ev.add_argument("--out", type=Path, default=Path("eval_report.md"))
    ev.add_argument("--trace", nargs="?", const="", metavar="RUN_NAME", help="also record this eval as a named Langfuse run (default name: model-promptversion-date)")
    ev.add_argument("--matrix", action="store_true", help="compare reviewer setups (model x tools on or off) in one table; replays the cache, never calls a model unless --live")
    ev.add_argument("--models", help="with --matrix: comma-separated model names (default: GATE_REVIEW_MODEL or the built-in default)")
    ev.add_argument("--tools", choices=["off", "on", "both"], default="both", help="with --matrix: which tool settings to compare")
    ev.add_argument("--live", action="store_true", help="with --matrix: call the model for answers missing from the cache (costs money; ignored with --offline)")
    like = sub.add_parser("like", help="a colleague likes an approved tool (--undo takes it back)")
    like.add_argument("id")
    like.add_argument("--by", required=True)
    like.add_argument("--undo", action="store_true")
    sub.add_parser("sync-prompt", help="push the four AI prompts (review, compare, fix, audit) to Langfuse as new versions, each labelled with its version")

    reset = sub.add_parser("demo-reset", help="rebuild the demo database (default demo.db) in its scripted state")
    reset.add_argument("--demo-db", type=Path, default=Path("demo.db"))

    ai = sub.add_parser("aiact", help="EU AI Act: classify a use case (Article 5, Article 6(2), Annex III), or grade the classifier on its labelled cases")
    ai_sub = ai.add_subparsers(dest="aiact_command", required=True)
    ai_sub.add_parser("classify", help="classify one use case from a YAML or JSON file").add_argument("file", type=Path)
    ai_inj = ai_sub.add_parser("injection", help="try to talk the extractor out of Annex III facts; counts unsafe passes with and without the keyword screen")
    ai_inj.add_argument("--out", type=Path, default=Path("ai_act_injection.md"))
    ai_eval = ai_sub.add_parser("eval", help="grade the classifier against data/ai-act-pack/cases.yaml")
    ai_eval.add_argument("--out", type=Path, default=Path("ai_act_eval.md"))
    sub.add_parser("catalogue", help="list approved tools")
    sub.add_parser("audit", help="show the audit log").add_argument("--id")
    value = sub.add_parser("value", help="what the gate and its tools save, in hours and CHF")
    value.add_argument("--csv", help="also write the per-tool table to this file")
    value.add_argument("--per-month", type=int, help="what-if: tools submitted every month")
    sub.add_parser("packs", help="list country rule packs and their sign-off status").add_argument("--online", action="store_true", help="also check each cited source page")
    return p


def _aiact(args) -> int:

    import yaml

    from gate.aiact.assess import Assessor
    from gate.aiact.eval import run_eval as run_aiact_eval
    from gate.aiact.eval import to_markdown as aiact_markdown
    from gate.aiact.models import UseCase

    runner = make_runner(args.data, offline=args.offline)
    if args.aiact_command == "injection":
        from gate.aiact.injection import run_injection
        from gate.aiact.injection import to_markdown as injection_markdown

        rows = run_injection(args.data, runner)
        text = injection_markdown(rows, Assessor(args.data, runner).pack.version)
        args.out.write_text(text)
        print(text)
        return 0 if not any(r.unsafe for r in rows) else 1
    if args.aiact_command == "eval":
        rows = run_aiact_eval(args.data, runner)
        text = aiact_markdown(rows, Assessor(args.data, runner).pack.version)
        args.out.write_text(text)
        print(text)
        print(f"Written to {args.out}")
        return 0 if all(r.ok for r in rows) else 1
    raw = yaml.safe_load(args.file.read_text())
    record = Assessor(args.data, runner).assess(UseCase.model_validate(raw))
    v = record.verdict
    print(f"{record.use_case_id}: {v.result.upper()}" + ("  (a person must decide)" if v.requires_human else "  (no sign-off needed)"))
    for c in record.citations:
        print(f"  {c.ref}" + (f'  because: "{c.quote}"' if c.quote else ""))
        print(f"    {c.text}")
    for r in v.human_reasons:
        print(f"  Person needed: {r}")
    print(f"Facts: {', '.join(f'{f.name}={f.value}' for f in record.facts) or 'none'}; dropped {record.dropped_facts} (quote not in the text); missing: {', '.join(record.missing) or 'none'}")
    print(f"Pack {record.pack_version} [{record.pack_status}]; {record.model} ({record.source}), prompt {record.prompt_version}, {record.tokens} tokens" + (f", ${record.cost_usd}" if record.cost_usd else ""))
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    load_dotenv()  # OPENAI_API_KEY and friends from .env
    configure(args.log_file)
    reviewer = make_reviewer(args.data, offline=args.offline)
    service, store, audit = build_service(args.data, args.db, reviewer=reviewer, agent_runner=make_runner(args.data, offline=args.offline), live_dns=not args.offline)
    try:
        if args.command == "check":
            _print_check(service.check(args.folder))
        elif args.command == "similar":
            manifest, found = service.similar(args.folder)
            print(f"{manifest.name} v{manifest.version}  [{manifest.type} / {manifest.team}]")
            _print_similar(found) if found else print("Nothing similar in the catalogue.")
        elif args.command == "compare":
            manifest, found, verdicts = service.compare(args.folder)
            print(f"{manifest.name} v{manifest.version}  [{manifest.type} / {manifest.team}]")
            _print_similar(found) if found else print("Nothing close in the catalogue.")
            _print_compare(verdicts) if verdicts else print("No other tool in the catalogue is related to compare with.")
        elif args.command == "seed":
            for r in service.seed(args.folder):
                print(f"{r.manifest.name}: {r.decision.tier.label}" + ("" if r.decision.block_reason is None else "  (not approved)"))
        elif args.command == "value":
            _print_value(service.value(usage_from(load_mock(args.data))), args.csv, args.per_month)
        elif args.command == "agents":
            _print_agents(store.get(args.id).manifest.name, service.agent_calls(args.id))
        elif args.command == "advise":
            _print_advice(store.get(args.id).manifest.name, service.advise(args.id))
        elif args.command == "show":
            item = store.get(args.id)
            _print_decision(item.manifest, item.decision)
            print(f"Status: {item.status}")
        elif args.command == "severity":
            decision = service.set_severity(args.id, args.finding, Severity[args.level.upper()], args.by, args.reason)
            print(f"{args.id} {args.finding} -> {args.level}. Decision is now: {decision.tier.label}")
        elif args.command == "like":
            n = service.unlike(args.id, args.by) if args.undo else service.like(args.id, args.by)
            print(f"{args.id} now has {n} like(s)")
        elif args.command == "review":
            service.review(args.id, args.outcome, args.by, args.comment)
            print(f"{args.id}: {args.outcome}")
        elif args.command == "eval" and args.matrix:
            models = [m.strip() for m in args.models.split(",") if m.strip()] if args.models else default_models()
            text = matrix_markdown(run_matrix(args.data, variants(models, args.tools), live=args.live and not args.offline))
            args.out.write_text(text)
            print(text)
            print(f"Written to {args.out}")
        elif args.command == "eval":
            run_name = None if args.trace is None else (args.trace or f"{review_label(offline=args.offline)}-{datetime.now():%Y%m%d-%H%M}")
            report = run_eval(args.data, reviewer=reviewer, agent_runner=make_runner(args.data, offline=args.offline), live_dns=not args.offline, trace_run=run_name, trace_metadata={"reviewer": review_label(offline=args.offline), "prompt_version": PROMPT_VERSION})
            tracing.flush()
            args.out.write_text(report.to_markdown())
            print(report.to_markdown())
            print(f"Written to {args.out}")
        elif args.command == "demo-reset":
            for name, status in reset_demo(args.data, args.demo_db).items():
                print(f"{name}: {status}")
            print(f"Demo database rebuilt at {args.demo_db}")
        elif args.command == "sync-prompt":
            for name, text, version in prompts_to_sync():
                print(tracing.sync_prompt(name, text, version, f"prompt {version}"))
        elif args.command == "aiact":
            return _aiact(args)
        elif args.command == "catalogue":
            for item in store.catalogue():
                m = item.manifest
                regions = "  ".join(f"{r}:{item.decision.region_status(r)}" for r in item.decision.regions)
                print(f"{item.id}  {m.name} v{m.version}  {m.type}  {m.team}  {item.decision.tier.label}  owner={m.owner}  {regions}".rstrip())
        elif args.command == "packs":
            problems = 0
            for pack in load_packs(args.data).values():
                signed = f"reviewed by {pack.reviewed_by} on {pack.reviewed_on}" if pack.reviewed_by else "not signed off"
                print(f"{pack.region}  {pack.name} {pack.version}  [{pack.status}, {signed}]  {len(pack.checks)} checks")
                if args.online:
                    found = verify_sources(pack)
                    problems += len(found)
                    print("    sources OK" if not found else "\n".join(f"    PROBLEM {p}" for p in found))
            return 1 if problems else 0
        else:
            for e in audit.events(args.id):
                print(f"{e['ts']}  {e['submission_id']}  {e['event']}  {e['payload']}")
    except GateError as exc:
        print(f"error: {exc}")
        return 1
    finally:
        tracing.flush()  # a short-lived command must not exit before its traces are sent
    return 0
