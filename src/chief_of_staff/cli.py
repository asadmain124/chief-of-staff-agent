"""`cos` command line."""
from __future__ import annotations

import argparse
import getpass
import json
import sys
import threading
import time
from datetime import date
from pathlib import Path

import yaml

from .approvals import Gate, GateError, LocalOutboxExecutor
from .audit import AuditLog
from .chief import combined_brief, conflicts, export_share_out, propose_slots, role_brief
from .hermes import write_profiles
from .pipeline import Pipeline, TemplateDrafter
from .paths import app_home, ensure_home
from .roles import RoleConfigError, load_roles
from .router import Item
from .settings import load_settings

def _executor(settings: dict):
    if settings["delivery"] == "local":
        return LocalOutboxExecutor()
    from .sync import ConnectorExecutor
    return ConnectorExecutor(settings["delivery"])


def _drafter(settings: dict):
    from .llm import make_drafter
    return make_drafter(settings, TemplateDrafter())


def _utf8_console() -> None:
    """Windows consoles default to a legacy code page; briefs and names need UTF-8."""
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


def _exports(pipe: Pipeline) -> list[dict]:
    return [export_share_out(pipe.ctx(r.id)) for r in pipe.registry]


def _sync_all(pipe: Pipeline, day: str) -> None:
    from .sync import sync_role
    for rid in pipe.registry.ids():
        stats = sync_role(pipe, rid, day)
        errors = f", errors: {'; '.join(stats['errors'])}" if stats["errors"] else ""
        print(f"{rid}: {stats['new']} new{errors}", flush=True)


def _run_app(base: Path, args) -> int:
    """The local app: pages on this computer only, a background check for new items, and the browser opened for you."""
    import webbrowser

    from .app import AppState
    from .web import make_server
    ensure_home(base)
    state = AppState(args.roles, args.data_dir, args.settings)
    server, token = make_server(state, host="127.0.0.1", port=args.port)
    url = f"http://127.0.0.1:{server.server_address[1]}/login?token={token}"
    print(f"Chief of Staff is running. Files: {base}\nOpen: {url}\nPress Ctrl+C to stop.", flush=True)

    def loop():
        while True:
            time.sleep(max(1, int(state.settings.get("sync_minutes", 15))) * 60)
            if state.pipe is not None and state.settings["delivery"] != "local":
                try:
                    state.sync_now()
                except Exception as e:
                    print(f"background check failed: {type(e).__name__}", flush=True)

    threading.Thread(target=loop, daemon=True).start()
    if not args.no_browser:
        threading.Timer(0.5, webbrowser.open, [url]).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("Stopped.")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="cos", description="Role-segmented chief of staff")
    ap.add_argument("--home", help="folder holding roles/, data/ and cos.yaml (default: this folder if it has roles/, "
                                   "otherwise your per-user app folder)")
    ap.add_argument("--roles", help="directory of role profiles")
    ap.add_argument("--data-dir", help="local state directory")
    ap.add_argument("--settings", help="non-secret settings file")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("app", help="start the local app and open it in your browser")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--no-browser", action="store_true")
    sub.add_parser("where", help="show where the app keeps its files")

    sub.add_parser("validate", help="validate all role profiles")
    p = sub.add_parser("onboard", help="generate role profiles from your accounts")
    p.add_argument("accounts", nargs="+", metavar="ADDRESS:PROVIDER[:KIND]",
                   help="e.g. me@acme.com:google  me@board.org:microsoft:board  me@gmail.com:google:personal")
    p.add_argument("--name", default="", help="name for signatures")
    p.add_argument("--overwrite", action="store_true")
    p = sub.add_parser("secret", help="store a secret in the OS keychain")
    p.add_argument("op", choices=["set"])
    p.add_argument("name")
    p = sub.add_parser("ingest", help="route a JSON file of inbound items")
    p.add_argument("file")
    p = sub.add_parser("sync", help="pull new mail, chat and busy time from every connected account")
    p.add_argument("--date", default=date.today().isoformat())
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
    p = sub.add_parser("web", help="approval page in your browser")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8765)
    p = sub.add_parser("serve", help="approval page plus a sync loop (hosted mode)")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8765)
    p = sub.add_parser("brief", help="write morning briefs as Markdown")
    p.add_argument("--date", default=date.today().isoformat())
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
    p.add_argument("--direct", action="store_true", help="Phase 0: connect the agent straight to Google, read + draft only")
    p = sub.add_parser("meeting", help="add meeting notes or a transcript to a role")
    p.add_argument("op", choices=["add"])
    p.add_argument("file")
    p.add_argument("--role", required=True)
    p.add_argument("--title", required=True)
    p.add_argument("--date", default=date.today().isoformat())
    p = sub.add_parser("apps", help="list other apps bound to each role, or show the catalog of vetted servers")
    p.add_argument("op", choices=["list", "catalog", "tools"])
    p.add_argument("--role")
    p.add_argument("--app")
    p = sub.add_parser("mcp-serve", help="role-scoped tool server for the agent engine")
    p.add_argument("--role", required=True)
    args = ap.parse_args(argv)
    _utf8_console()
    base = Path(args.home).expanduser() if args.home else (Path.cwd() if Path("roles").is_dir() else app_home())
    args.roles = args.roles or str(base / "roles")
    args.data_dir = args.data_dir or str(base / "data")
    args.settings = args.settings or str(base / "cos.yaml")
    if args.cmd == "where":
        print(f"home:     {base}\nroles:    {args.roles}\ndata:     {args.data_dir}\nsettings: {args.settings}")
        return 0
    if args.cmd == "app":
        return _run_app(base, args)

    if args.cmd == "onboard":
        from .onboard import write_roles
        kinds = {"board": "board_confidential", "personal": "personal", "work": "internal"}
        accounts = []
        for spec in args.accounts:
            parts = spec.split(":")
            if len(parts) not in (2, 3) or parts[1] not in ("google", "microsoft") or (len(parts) == 3 and parts[2] not in kinds):
                print(f"bad account '{spec}'; use ADDRESS:google|microsoft[:work|board|personal]", file=sys.stderr)
                return 2
            accounts.append((parts[0], parts[1], kinds[parts[2]] if len(parts) == 3 else None))
        try:
            for path in write_roles(accounts, Path(args.roles).resolve().parent, args.name, args.overwrite):
                print(path)
        except (ValueError, FileExistsError) as e:
            print(e, file=sys.stderr)
            return 1
        return 0
    if args.cmd == "secret":
        from .secrets import set_secret
        set_secret(args.name, getpass.getpass(f"value for {args.name}: "))
        print(f"stored {args.name}")
        return 0

    try:
        registry = load_roles(args.roles)
        settings = load_settings(args.settings)
    except RoleConfigError as e:
        print(e, file=sys.stderr)
        return 2

    if args.cmd == "mcp-serve":
        from .mcp_server import serve
        registry.get(args.role)
        serve(Pipeline(registry, args.data_dir), args.role)
        return 0

    try:
        pipe = Pipeline(registry, args.data_dir, _drafter(settings) if args.cmd in ("ingest", "sync") else None)
    except Exception as e:   # e.g. no API key saved for the chosen provider
        print(f"AI model is not ready: {e}", file=sys.stderr)
        return 2
    user = getpass.getuser()

    if args.cmd == "validate":
        print(f"OK: {len(registry)} role profiles valid: {', '.join(registry.ids())}")
    elif args.cmd == "ingest":
        counts = {"routed": 0, "review": 0}
        for raw in json.loads(Path(args.file).read_text(encoding="utf-8")):
            d = pipe.ingest(Item.from_dict(raw))
            counts["review" if d.needs_review else "routed"] += 1
        print(f"routed {counts['routed']}, sent to review {counts['review']}")
    elif args.cmd == "sync":
        _sync_all(pipe, args.date)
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
                        title = pr["payload"].get("subject", pr["payload"].get("title", ""))
                        print(f"[{rid}] {pr['id']}  {pr['action']}  {title!r}{flags}")
                return 0
            if not (args.role and args.id):
                print("--role and --id are required", file=sys.stderr)
                return 2
            gate = Gate(pipe.ctx(args.role), registry)
            if args.op == "show":
                print(json.dumps(gate.get(args.id), indent=2))
            elif args.op == "execute":
                print(gate.execute(args.id, _executor(settings)))
            else:
                edited = None
                if args.op == "edit":
                    edited = {**gate.get(args.id)["payload"], "body": args.body or ""}
                pr = gate.decide(args.id, args.op, user, edited_payload=edited, override_leak=args.override_leak)
                print(f"{pr['id']}: {pr['status']}")
        except GateError as e:
            print(e, file=sys.stderr)
            return 1
    elif args.cmd in ("web", "serve"):
        from .secrets import SecretNotFound, get_secret
        from .web import make_server
        token = None
        if args.cmd == "serve":
            try:
                token = get_secret("web-token")
            except SecretNotFound:
                pass
        from .app import AppState
        state = AppState(args.roles, args.data_dir, args.settings)
        server, token = make_server(state, host=args.host, port=args.port, token=token)
        print(f"Open: http://{args.host}:{args.port}/login?token={token}", flush=True)
        if args.cmd == "serve":
            def loop():
                while True:
                    try:
                        state.sync_now()
                    except Exception as e:
                        print(f"sync failed: {type(e).__name__}", flush=True)
                    time.sleep(int(settings["sync_minutes"]) * 60)
            threading.Thread(target=loop, daemon=True).start()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
    elif args.cmd == "brief":
        out = Path(args.out)
        out.mkdir(parents=True, exist_ok=True)
        for rid in ([args.role] if args.role else registry.ids()):
            path = out / f"{rid}-{args.date}.md"
            path.write_text(encoding="utf-8", data=role_brief(pipe.ctx(rid), args.date, pipe.waiting_on(rid)))
            print(path)
        if not args.role:
            path = out / f"combined-{args.date}.md"
            path.write_text(encoding="utf-8", data=combined_brief(_exports(pipe), {r.id: r.display_name for r in registry}, args.date))
            print(path)
    elif args.cmd == "meeting":
        from .meetings import add_meeting
        m = add_meeting(pipe.ctx(args.role), args.title, args.date, Path(args.file).read_text(encoding="utf-8"))
        note = " (flagged: no tasks created)" if m["flags"] else ""
        print(f"{len(m['actions'])} action items, {len(m['decisions'])} decisions{note}")
    elif args.cmd == "apps":
        if args.op == "list":
            from .apps import RoleApps
            for r in registry:
                for a in RoleApps(r).describe():
                    print(f"[{r.id}] {a['app']}: read {len(a['read_tools'])} tools, write {len(a['write_tools'])} tools")
        elif args.op == "tools":
            from .apps import RoleApps
            apps = RoleApps(registry.get(args.role))
            app = next((a for a in registry.get(args.role).raw.get("apps", []) if a["name"] == args.app), None)
            if app is None:
                print(f"role {args.role} has no app {args.app}", file=sys.stderr)
                return 1
            with apps._launch(app) as mcp:
                allowed = set(app["read_tools"]) | set(app.get("write_tools", []))
                for t in mcp.list_tools():
                    print(f"{'listed  ' if t in allowed else 'blocked '} {t}")
        else:
            catalog = Path(args.roles).resolve().parent / "apps" / "catalog.yaml"
            data = yaml.safe_load(catalog.read_text(encoding="utf-8"))
            for entry in data["apps"]:
                print(f"{entry['name']:12} {entry['license']:12} {entry['summary']}")
            for entry in data.get("hosted", []):
                print(f"{entry['name']:12} {'hosted':12} {entry['summary']}  [{entry['address']}]")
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
        for d in write_profiles(registry, args.out, args.only, direct=args.direct,
                                roles_dir=Path(args.roles).resolve(), data_dir=Path(args.data_dir).resolve()):
            print(d)
    return 0


if __name__ == "__main__":
    sys.exit(main())
