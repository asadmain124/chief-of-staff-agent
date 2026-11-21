"""`cos` command line: validate, ingest, review, approvals, briefs, scheduling, audit, Hermes profiles."""
from __future__ import annotations

import argparse
import getpass
import json
import sys
from pathlib import Path

from .approvals import Gate, GateError, LocalOutboxExecutor
from .audit import AuditLog
from .chief import combined_brief, conflicts, export_share_out, propose_slots, role_brief
from .hermes import write_profiles
from .pipeline import Pipeline
from .roles import RoleConfigError, load_roles
from .router import Item


def _exports(pipe: Pipeline) -> list[dict]:
    return [export_share_out(pipe.ctx(r.id)) for r in pipe.registry]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="cos", description="Role-segmented chief of staff: governance layer")
    ap.add_argument("--roles", default="roles", help="directory of role profiles")
    ap.add_argument("--data-dir", default="data", help="local state directory")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("validate", help="validate all role profiles")
    p = sub.add_parser("ingest", help="route a JSON file of inbound items")
    p.add_argument("file")
    p = sub.add_parser("review", help="list or resolve the review queue")
    p.add_argument("op", choices=["list", "keep"])
    p.add_argument("--role")
    p.add_argument("--item")
    p = sub.add_parser("approvals", help="approval queue")
    p.add_argument("op", choices=["list", "show", "approve", "edit", "reject", "execute"])
    p.add_argument("--role")
    p.add_argument("--id")
    p.add_argument("--body", help="replacement body for edit")
    p.add_argument("--override-leak", action="store_true")
    p = sub.add_parser("brief", help="write morning briefs as Markdown")
    p.add_argument("--date", required=True)
    p.add_argument("--role", help="one role; omit for every role plus the combined brief")
    p.add_argument("--out", default="briefs")
    p = sub.add_parser("schedule", help="conflicts and free slots across all calendars")
    p.add_argument("--date", required=True)
    p.add_argument("--minutes", type=int, default=30)
    p = sub.add_parser("audit", help="verify or export a role's audit log")
    p.add_argument("op", choices=["verify", "export"])
    p.add_argument("--role", required=True)
    p.add_argument("--format", choices=["csv", "json"], default="csv")
    p = sub.add_parser("hermes-profiles", help="generate one Hermes profile per role")
    p.add_argument("--out", default="build/hermes-profiles")
    p.add_argument("--only", nargs="*")
    args = ap.parse_args(argv)

    try:
        registry = load_roles(args.roles)
    except RoleConfigError as e:
        print(e, file=sys.stderr)
        return 2
    pipe = Pipeline(registry, args.data_dir)
    user = getpass.getuser()

    if args.cmd == "validate":
        print(f"OK: {len(registry)} role profiles valid: {', '.join(registry.ids())}")
    elif args.cmd == "ingest":
        counts = {"routed": 0, "review": 0}
        for raw in json.loads(Path(args.file).read_text()):
            d = pipe.ingest(Item.from_dict(raw))
            counts["review" if d.needs_review else "routed"] += 1
        print(f"routed {counts['routed']}, sent to review {counts['review']}")
    elif args.cmd == "review":
        if args.op == "list":
            for r in registry:
                for rec in pipe.ctx(r.id).read_json("review.json", []):
                    d = rec["decision"]
                    print(f"[{r.id}] {rec['item']['id']}  {rec['item']['subject']!r}  conf={d['confidence']}  {d['reason']}")
        else:
            pipe.assign_review(args.role, args.item, user)
            print(f"kept {args.item} in {args.role}")
    elif args.cmd == "approvals":
        roles = [args.role] if args.role else registry.ids()
        try:
            if args.op == "list":
                for rid in roles:
                    for pr in Gate(pipe.ctx(rid), registry).list("pending"):
                        flags = f"  FLAGS: {','.join(pr['flags'])}" if pr["flags"] else ""
                        print(f"[{rid}] {pr['id']}  {pr['action']}  {pr['payload'].get('subject', '')!r}{flags}")
                return 0
            if not (args.role and args.id):
                print("--role and --id are required", file=sys.stderr)
                return 2
            gate = Gate(pipe.ctx(args.role), registry)
            if args.op == "show":
                print(json.dumps(gate.get(args.id), indent=2))
            elif args.op == "execute":
                print(gate.execute(args.id, LocalOutboxExecutor()))
            else:
                edited = None
                if args.op == "edit":
                    edited = {**gate.get(args.id)["payload"], "body": args.body or ""}
                pr = gate.decide(args.id, args.op, user, edited_payload=edited, override_leak=args.override_leak)
                print(f"{pr['id']}: {pr['status']}")
        except GateError as e:
            print(e, file=sys.stderr)
            return 1
    elif args.cmd == "brief":
        out = Path(args.out)
        out.mkdir(parents=True, exist_ok=True)
        for rid in ([args.role] if args.role else registry.ids()):
            path = out / f"{rid}-{args.date}.md"
            path.write_text(role_brief(pipe.ctx(rid), args.date))
            print(path)
        if not args.role:
            path = out / f"combined-{args.date}.md"
            path.write_text(combined_brief(_exports(pipe), {r.id: r.display_name for r in registry}, args.date))
            print(path)
    elif args.cmd == "schedule":
        exports = _exports(pipe)
        day = [{**e, "busy": [b for b in e["busy"] if b["start"].startswith(args.date)]} for e in exports]
        print(json.dumps({"conflicts": conflicts(day), "free_slots": propose_slots(exports, args.date, args.minutes)}, indent=2))
    elif args.cmd == "audit":
        log = AuditLog(pipe.ctx(args.role))
        if args.op == "verify":
            ok, msg = log.verify()
            print(f"{args.role}: {msg} ({len(log.records())} records)")
            return 0 if ok else 1
        sys.stdout.write(log.export(args.format))
    elif args.cmd == "hermes-profiles":
        for d in write_profiles(registry, args.out, args.only):
            print(d)
    return 0


if __name__ == "__main__":
    sys.exit(main())
