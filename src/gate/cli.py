import argparse
from pathlib import Path

from gate.app import build_service
from gate.errors import GateError
from gate.observability import configure
from gate.service import CheckResult


def _print_check(result: CheckResult) -> None:
    m = result.manifest
    print(f"{m.name} v{m.version}  [{m.type} / {m.team}]")
    print(f"Decision: {result.decision.tier.label}")
    for r in result.decision.reasons:
        where = f"  ({r.evidence.layer} @ {r.evidence.location})" if r.evidence else ""
        print(f"  - {r.tier.label}: {r.message}{where}")
    for region in result.decision.regions:
        print(f"Region {region.region.upper()}: {region.status.upper()}")
        for f in region.findings:
            print(f"  - [{f.rule}] {f.ref}: {f.message}")
    if result.ai:
        print(f"AI review: {result.ai.verified} verified finding(s), {result.ai.dropped} dropped (citation did not check out)")
    print("Layers: " + ", ".join(f"{s.layer} {s.duration_ms}ms" for s in result.layers))
    print(f"Submission id: {result.id}")


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="gate", description="AI Tool Gate, part 1")
    p.add_argument("--data", type=Path, default=Path("data"), help="folder with org.json and connectors.json")
    p.add_argument("--db", default="gate.db")
    p.add_argument("--log-file", type=Path, default=Path("gate.log"))
    sub = p.add_subparsers(dest="command", required=True)

    sub.add_parser("check", help="analyse a submission folder").add_argument("folder", type=Path)

    review = sub.add_parser("review", help="approve or reject a checked submission")
    review.add_argument("id")
    review.add_argument("outcome", choices=["approved", "rejected"])
    review.add_argument("--by", required=True)
    review.add_argument("--comment", default="")

    sub.add_parser("catalogue", help="list approved tools")
    sub.add_parser("audit", help="show the audit log").add_argument("--id")
    return p


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    configure(args.log_file)
    service, store, audit = build_service(args.data, args.db)
    try:
        if args.command == "check":
            _print_check(service.check(args.folder))
        elif args.command == "review":
            service.review(args.id, args.outcome, args.by, args.comment)
            print(f"{args.id}: {args.outcome}")
        elif args.command == "catalogue":
            for item in store.catalogue():
                m = item.manifest
                regions = "  ".join(f"{r.region}:{r.status}" for r in item.decision.regions)
                print(f"{item.id}  {m.name} v{m.version}  {m.type}  {m.team}  {item.decision.tier.label}  owner={m.owner}  {regions}".rstrip())
        else:
            for e in audit.events(args.id):
                print(f"{e['ts']}  {e['submission_id']}  {e['event']}  {e['payload']}")
    except GateError as exc:
        print(f"error: {exc}")
        return 1
    return 0
