"""Core commands: catalog, client, check, evidence, status, report, monitor, task."""
from __future__ import annotations

import json
import subprocess
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from ..catalog import Catalog
from ..client import client_dir, init_client, load_program
from ..redact import redact
from ..reports import framework_matrix_md
from ..status import compute, diff
from . import _util
from ._util import commit, ctx, subparsers

TEXT_SUFFIXES = {".json", ".txt", ".csv", ".md", ".yaml", ".yml", ".log"}


def register(sub) -> None:
    cat = subparsers(sub, "catalog", "inspect and validate the control catalog")
    cat.add_parser("validate").set_defaults(func=cmd_validate)
    cov = cat.add_parser("coverage")
    cov.add_argument("framework")
    cov.set_defaults(func=cmd_coverage)
    ls = cat.add_parser("list")
    ls.add_argument("--mapped", action="store_true")
    ls.add_argument("--digitised", action="store_true")
    ls.set_defaults(func=cmd_list)

    cl = subparsers(sub, "client", "client programs")
    ini = cl.add_parser("init")
    ini.add_argument("slug")
    ini.add_argument("--name", required=True)
    ini.add_argument("--frameworks", required=True, help="comma-separated framework ids")
    ini.add_argument("--board", action="store_true", help="also create kanban board grc-<slug>")
    ini.set_defaults(func=cmd_init)

    ck = subparsers(sub, "check", "automated checks")
    run = ck.add_parser("run")
    run.add_argument("slug")
    run.add_argument("--only", action="append", default=[])
    run.set_defaults(func=cmd_check_run)

    ev = subparsers(sub, "evidence", "evidence store")
    add = ev.add_parser("add")
    add.add_argument("slug")
    add.add_argument("file")
    add.add_argument("--spec", required=True)
    add.add_argument("--note", default="")
    add.set_defaults(func=cmd_evidence_add)
    ver = ev.add_parser("verify")
    ver.add_argument("slug")
    ver.set_defaults(func=cmd_verify)

    st = sub.add_parser("status", help="readiness per framework")
    st.add_argument("slug")
    st.add_argument("--json", action="store_true")
    st.set_defaults(func=cmd_status)

    rp = sub.add_parser("report", help="framework readiness matrix")
    rp.add_argument("slug")
    rp.add_argument("--framework", required=True)
    rp.set_defaults(func=cmd_report)

    mo = sub.add_parser("monitor", help="sync, check, diff; prints only changes")
    mo.add_argument("slug")
    mo.set_defaults(func=cmd_monitor)

    tk = sub.add_parser("task", help="queue a kanban task for the grc agent in the client folder")
    tk.add_argument("slug")
    tk.add_argument("title")
    tk.add_argument("body")
    tk.set_defaults(func=cmd_task)


# ---------------------------------------------------------------- catalog
def cmd_validate(args) -> int:
    cat = Catalog()
    errs = cat.validate()
    for e in errs:
        print(e)
    extra = f", {len(cat.sqlchecks)} sql checks, {len(cat.connectors)} connectors" if (cat.sqlchecks or cat.connectors) else ""
    print(f"{len(cat.frameworks)} frameworks, {len(cat.controls)} controls, {len(cat.checks)} checks{extra}, {len(errs)} errors")
    return 1 if errs else 0


def cmd_coverage(args) -> int:
    cat = Catalog()
    if args.framework not in cat.frameworks:
        raise ValueError(f"unknown framework {args.framework}")
    cov = cat.coverage(args.framework)
    unmapped = [r for r, cs in cov.items() if not cs]
    for r in unmapped:
        print(f"UNMAPPED {r}  {cat.frameworks[args.framework].requirements[r]}")
    print(f"{len(cov) - len(unmapped)}/{len(cov)} requirements mapped")
    return 0


def cmd_list(args) -> int:
    cat = Catalog()
    ids = cat.mapped_frameworks() if args.mapped else cat.digitised_frameworks() if args.digitised else sorted(cat.frameworks)
    for fw in ids:
        f = cat.frameworks[fw]
        state = f"{cat.coverage_pct(fw)}% mapped" if cat.mappings.get(fw) else "digitised"
        print(f"{fw:28} {state:14} {len(f.requirements):4} reqs  {f.jurisdiction:6} {f.name}")
    print(f"{len(ids)} frameworks")
    return 0


# ---------------------------------------------------------------- client
def cmd_init(args) -> int:
    fws = [f.strip() for f in args.frameworks.split(",") if f.strip()]
    d = init_client(args.slug, args.name, fws, Catalog(), run_git=not args.no_git)
    print(f"created {d}")
    if args.board:
        subprocess.run(["hermes", "kanban", "boards", "create", f"grc-{args.slug}", "--name", f"GRC - {args.name}",
                        "--description", f"Compliance program for {args.name}. Tasks run in the client folder.",
                        "--default-workdir", d.as_posix()], check=True)
    print(f"next: edit {d / 'program.yaml'} (systems, integrations), then: trust monitor {args.slug}")
    return 0


# ---------------------------------------------------------------- checks
def run_cli_checks(c: _util.Ctx, only: list[str], echo: bool) -> list[str]:
    """Run in-scope CLI checks in every zone where their connector is configured."""
    from ..checks import run_check
    from ..status import zones_of

    wanted = sorted({s.check for ctl in c.catalog.controls_for(c.program.frameworks) for s in ctl.evidence
                     if s.kind == "automated" and s.check and s.check in c.catalog.checks})
    errors: list[str] = []
    for cid in [w for w in wanted if not only or w in only]:
        chk = c.catalog.checks[cid]
        ran = False
        for zid, systems in zones_of(c.program):
            if getattr(systems, chk.connector, None) is None:
                continue
            ran = True
            try:
                e = run_check(chk, c.program, c.store, zone=zid)
            except ValueError as exc:
                errors.append(f"CHECK-ERROR {cid}{'' if zid == 'main' else '@' + zid}: {exc}")
                continue
            if echo:
                print(f"{e['result'].upper():5} {cid}{'' if zid == 'main' else '@' + zid}  {e['id']}")
        if not ran and echo:
            print(f"SKIP  {cid} (no {chk.connector} system in program.yaml)")
    return errors


def run_sql_checks(c: _util.Ctx, only: list[str], echo: bool) -> list[str]:
    try:
        import duckdb

        from .. import sqlchecks as sqlchecks_mod
    except ImportError:  # pragma: no cover - duckdb missing
        return []
    from ..status import datasets_present

    present = datasets_present(c.store.entries())
    wanted = sorted({s.check for ctl in c.catalog.controls_for(c.program.frameworks) for s in ctl.evidence
                     if s.kind == "automated" and s.check and s.check in c.catalog.sqlchecks})
    errors: list[str] = []
    for cid in [w for w in wanted if not only or w in only]:
        q = c.catalog.sqlchecks[cid]
        if not c.catalog.check_applicable(cid, present):
            if echo:
                missing = [d for d in q.requires if f"dataset:{d}" not in present]
                print(f"SKIP  {cid} (no snapshot of {', '.join(missing)})")
            continue
        try:
            e = sqlchecks_mod.run_sql_check(q, c.dir, c.store, program=c.program)
        except (ValueError, duckdb.Error) as exc:     # one bad check must not abort the run
            errors.append(f"CHECK-ERROR {cid}: {type(exc).__name__}: {str(exc).splitlines()[0][:200]}")
            continue
        if echo:
            print(f"{e['result'].upper():5} {cid}  {e['id']} ({e.get('records', 0)} exceptions)")
    return errors


def cmd_check_run(args) -> int:
    c = ctx(args.slug)
    errors = run_cli_checks(c, args.only, echo=True) + run_sql_checks(c, args.only, echo=True)
    for line in errors:
        print(line)
    commit(args, args.slug, "checks run")
    return 1 if errors else 0


# ---------------------------------------------------------------- evidence
def cmd_evidence_add(args) -> int:
    c = ctx(args.slug)
    spec = c.catalog.evidence_spec(args.spec)
    if spec.kind != "manual":
        raise ValueError(f"{args.spec} is automated; it is produced by 'trust check run'")
    src = Path(args.file)
    if not src.is_file():
        raise FileNotFoundError(f"no such file: {src}")
    data = src.read_bytes()
    if src.suffix.lower() in TEXT_SUFFIXES:
        data = redact(data.decode("utf-8", errors="replace"), c.program.redact_emails).encode("utf-8")
    e = c.store.add_bytes(data, name=src.name, meta={
        "source": "manual", "spec": spec.id, "method": f"uploaded {src.name}", "note": args.note})
    print(f"{e['id']} {spec.id} sha256={e['sha256'][:12]}")
    commit(args, args.slug, f"evidence: {e['id']} {spec.id}")
    return 0


def cmd_verify(args) -> int:
    c = ctx(args.slug)
    problems = c.store.verify()
    for p in problems:
        print(f"INTEGRITY {p}")
    print(f"{len(c.store.entries())} entries checked, {len(problems)} problems")
    return 1 if problems else 0


# ---------------------------------------------------------------- status / report
def cmd_status(args) -> int:
    c = ctx(args.slug)
    st = compute(c.catalog, c.program, c.store.entries())
    if args.json:
        print(json.dumps(st, indent=2))
        return 0
    for fw, f in st["frameworks"].items():
        counts = Counter(r["status"] for r in f["requirements"].values())
        print(f"{fw}: readiness {f['readiness']}%  " + "  ".join(f"{k}={v}" for k, v in sorted(counts.items())))
    for cid, ctl in sorted(st["controls"].items()):
        if ctl["status"] not in ("pass", "excluded"):
            print(f"  {ctl['status']:12} {cid} {c.catalog.controls[cid].title}")
    return 0


def cmd_report(args) -> int:
    c = ctx(args.slug)
    if args.framework not in c.program.frameworks:
        raise ValueError(f"{args.framework} is not in scope for {args.slug}")
    st = compute(c.catalog, c.program, c.store.entries())
    out = c.dir / "reports" / f"{args.framework}-{datetime.now(timezone.utc):%Y%m%d-%H%M%S}.md"
    out.write_text(framework_matrix_md(c.catalog, c.program, st, args.framework, c.store.head()), encoding="utf-8")
    print(out)
    commit(args, args.slug, f"report: {out.name}")
    return 0


# ---------------------------------------------------------------- monitor
MONITOR_HOOKS: list = []   # callables (ctx, old_status, new_status, lines) -> list[str]; registered by other modules


def cmd_monitor(args) -> int:
    """Sync datasets, run checks, compare with the last snapshot, print ONLY changes."""
    c = ctx(args.slug)
    lines: list[str] = []
    try:
        from ..datasets import sync_all
        lines += sync_all(c)
    except ImportError:  # pragma: no cover
        pass
    lines += run_cli_checks(c, [], echo=False)
    lines += run_sql_checks(c, [], echo=False)
    st = compute(c.catalog, c.program, c.store.entries())
    latest = c.dir / "status" / "latest.json"
    latest.parent.mkdir(parents=True, exist_ok=True)
    old = json.loads(latest.read_text(encoding="utf-8")) if latest.exists() else {}
    changes = diff(old, st)
    lines = [f"INTEGRITY {p}" for p in c.store.verify()] + lines + changes
    for hook in MONITOR_HOOKS:
        lines += hook(c, old, st, changes) or []
    latest.write_text(json.dumps(st, indent=2), encoding="utf-8")
    commit(args, args.slug, f"monitor: {len(lines)} notable lines")
    for line in lines:
        print(f"[{args.slug}] {line}")
    return 0


# ---------------------------------------------------------------- kanban
def cmd_task(args) -> int:
    from ..access import agent_rules

    program = load_program(args.slug)
    d = client_dir(args.slug).as_posix()
    body = (f"Client: {args.slug}. Work only inside {d}; read program.yaml and engagement.md first. "
            f"Use the `trust` CLI for evidence and status; never write evidence files by hand. "
            f"{agent_rules(program)} TASK: {args.body}")
    return subprocess.run(["hermes", "kanban", "--board", f"grc-{args.slug}", "create", args.title,
                           "--assignee", "grc", "--workspace", f"dir:{d}", "--max-retries", "1",
                           "--body", body]).returncode
