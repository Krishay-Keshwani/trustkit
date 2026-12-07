"""`trust` command-line interface."""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from .catalog import Catalog
from .checks import run_check
from .client import client_dir, git_commit, init_client, load_program
from .evidence import EvidenceStore
from .readonly import WriteAttempt
from .redact import redact
from .reports import framework_matrix_md
from .status import compute, diff

TEXT_SUFFIXES = {".json", ".txt", ".csv", ".md", ".yaml", ".yml", ".log"}


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="trust", description="Local-first multi-framework compliance engine")
    p.add_argument("--no-git", action="store_true", help="do not commit in the client repo")
    sub = p.add_subparsers(dest="cmd", required=True)
    cat = sub.add_parser("catalog").add_subparsers(dest="sub", required=True)
    cat.add_parser("validate")
    cat.add_parser("coverage").add_argument("framework")
    cl = sub.add_parser("client").add_subparsers(dest="sub", required=True)
    ini = cl.add_parser("init")
    ini.add_argument("slug")
    ini.add_argument("--name", required=True)
    ini.add_argument("--frameworks", required=True, help="comma-separated framework ids")
    ini.add_argument("--board", action="store_true", help="also create kanban board grc-<slug>")
    ck = sub.add_parser("check").add_subparsers(dest="sub", required=True)
    run = ck.add_parser("run")
    run.add_argument("slug")
    run.add_argument("--only", action="append", default=[])
    ev = sub.add_parser("evidence").add_subparsers(dest="sub", required=True)
    add = ev.add_parser("add")
    add.add_argument("slug")
    add.add_argument("file")
    add.add_argument("--spec", required=True)
    add.add_argument("--note", default="")
    ev.add_parser("verify").add_argument("slug")
    st = sub.add_parser("status")
    st.add_argument("slug")
    st.add_argument("--json", action="store_true")
    rp = sub.add_parser("report")
    rp.add_argument("slug")
    rp.add_argument("--framework", required=True)
    sub.add_parser("monitor").add_argument("slug")
    tk = sub.add_parser("task")
    tk.add_argument("slug")
    tk.add_argument("title")
    tk.add_argument("body")
    return p


def _commit(args, slug: str, msg: str) -> None:
    if not args.no_git:
        git_commit(client_dir(slug), msg)


def _run_checks(cat: Catalog, prog, store: EvidenceStore, only: list[str], echo: bool) -> list[str]:
    """Run every in-scope automated check. Returns error lines (always reported)."""
    configured = {k for k, v in prog.systems.model_dump().items() if v}
    wanted = sorted({s.check for c in cat.controls_for(prog.frameworks) for s in c.evidence if s.kind == "automated"})
    errors = []
    for cid in [w for w in wanted if not only or w in only]:
        chk = cat.checks[cid]
        if chk.connector not in configured:
            if echo:
                print(f"SKIP  {cid} (no {chk.connector} system in program.yaml)")
            continue
        try:
            e = run_check(chk, prog, store)
        except ValueError as exc:
            errors.append(f"CHECK-ERROR {cid}: {exc}")
            continue
        if echo:
            print(f"{e['result'].upper():5} {cid}  {e['id']}")
    return errors


def cmd_validate(args, cat):
    errs = cat.validate()
    for e in errs:
        print(e)
    print(f"{len(cat.frameworks)} frameworks, {len(cat.controls)} controls, {len(cat.checks)} checks, {len(errs)} errors")
    return 1 if errs else 0


def cmd_coverage(args, cat):
    if args.framework not in cat.frameworks:
        raise ValueError(f"unknown framework {args.framework}")
    cov = cat.coverage(args.framework)
    unmapped = [r for r, cs in cov.items() if not cs]
    for r in unmapped:
        print(f"UNMAPPED {r}  {cat.frameworks[args.framework].requirements[r]}")
    print(f"{len(cov) - len(unmapped)}/{len(cov)} requirements mapped")
    return 0


def cmd_init(args, cat):
    fws = [f.strip() for f in args.frameworks.split(",") if f.strip()]
    d = init_client(args.slug, args.name, fws, cat, run_git=not args.no_git)
    print(f"created {d}")
    if args.board:
        subprocess.run(["hermes", "kanban", "boards", "create", f"grc-{args.slug}", "--name", f"GRC - {args.name}",
                        "--description", f"Compliance program for {args.name}. Tasks run in the client folder.",
                        "--default-workdir", d.as_posix()], check=True)
    print(f"next: edit {d / 'program.yaml'} (systems), then: trust check run {args.slug}")
    return 0


def cmd_check_run(args, cat):
    prog = load_program(args.slug)
    errors = _run_checks(cat, prog, EvidenceStore(client_dir(args.slug)), args.only, echo=True)
    for line in errors:
        print(line)
    _commit(args, args.slug, "checks run")
    return 1 if errors else 0


def cmd_evidence_add(args, cat):
    prog = load_program(args.slug)
    spec = cat.evidence_spec(args.spec)
    if spec.kind != "manual":
        raise ValueError(f"{args.spec} is automated; it is produced by 'trust check run'")
    src = Path(args.file)
    if not src.is_file():
        raise FileNotFoundError(f"no such file: {src}")
    data = src.read_bytes()
    if src.suffix.lower() in TEXT_SUFFIXES:
        data = redact(data.decode("utf-8", errors="replace"), prog.redact_emails).encode("utf-8")
    e = EvidenceStore(client_dir(args.slug)).add_bytes(data, name=src.name, meta={
        "source": "manual", "spec": spec.id, "method": f"uploaded {src.name}", "note": args.note})
    print(f"{e['id']} {spec.id} sha256={e['sha256'][:12]}")
    _commit(args, args.slug, f"evidence: {e['id']} {spec.id}")
    return 0


def cmd_verify(args, cat):
    store = EvidenceStore(client_dir(args.slug))
    problems = store.verify()
    for p in problems:
        print(f"INTEGRITY {p}")
    print(f"{len(store.entries())} entries checked, {len(problems)} problems")
    return 1 if problems else 0


def cmd_status(args, cat):
    prog = load_program(args.slug)
    st = compute(cat, prog, EvidenceStore(client_dir(args.slug)).entries())
    if args.json:
        print(json.dumps(st, indent=2))
        return 0
    for fw, f in st["frameworks"].items():
        counts = Counter(r["status"] for r in f["requirements"].values())
        print(f"{fw}: readiness {f['readiness']}%  " + "  ".join(f"{k}={v}" for k, v in sorted(counts.items())))
    for cid, c in sorted(st["controls"].items()):
        if c["status"] not in ("pass", "excluded"):
            print(f"  {c['status']:12} {cid} {cat.controls[cid].title}")
    return 0


def cmd_report(args, cat):
    prog = load_program(args.slug)
    if args.framework not in prog.frameworks:
        raise ValueError(f"{args.framework} is not in scope for {args.slug}")
    store = EvidenceStore(client_dir(args.slug))
    st = compute(cat, prog, store.entries())
    out = client_dir(args.slug) / "reports" / f"{args.framework}-{datetime.now(timezone.utc):%Y%m%d-%H%M%S}.md"
    out.write_text(framework_matrix_md(cat, prog, st, args.framework, store.head()), encoding="utf-8")
    print(out)
    _commit(args, args.slug, f"report: {out.name}")
    return 0


def cmd_monitor(args, cat):
    """Run checks, compare with last snapshot, print ONLY changes (empty output = silent cron)."""
    prog = load_program(args.slug)
    d = client_dir(args.slug)
    store = EvidenceStore(d)
    errors = _run_checks(cat, prog, store, [], echo=False)
    st = compute(cat, prog, store.entries())
    latest = d / "status" / "latest.json"
    old = json.loads(latest.read_text(encoding="utf-8")) if latest.exists() else {}
    lines = [f"INTEGRITY {p}" for p in store.verify()] + errors + diff(old, st)
    latest.write_text(json.dumps(st, indent=2), encoding="utf-8")
    _commit(args, args.slug, f"monitor: {len(lines)} notable lines")
    for line in lines:
        print(f"[{args.slug}] {line}")
    return 0


def cmd_task(args, cat):
    load_program(args.slug)
    d = client_dir(args.slug).as_posix()
    body = (f"Client: {args.slug}. Work only inside {d}; read program.yaml and engagement.md first. "
            f"Use the `trust` CLI for evidence and status; never write evidence files by hand. {args.body}")
    return subprocess.run(["hermes", "kanban", "--board", f"grc-{args.slug}", "create", args.title,
                           "--assignee", "grc", "--workspace", f"dir:{d}", "--max-retries", "1",
                           "--body", body]).returncode


HANDLERS = {
    ("catalog", "validate"): cmd_validate, ("catalog", "coverage"): cmd_coverage,
    ("client", "init"): cmd_init, ("check", "run"): cmd_check_run,
    ("evidence", "add"): cmd_evidence_add, ("evidence", "verify"): cmd_verify,
    ("status", None): cmd_status, ("report", None): cmd_report,
    ("monitor", None): cmd_monitor, ("task", None): cmd_task,
}


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        return HANDLERS[(args.cmd, getattr(args, "sub", None))](args, Catalog())
    except (ValueError, FileExistsError, FileNotFoundError, WriteAttempt) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
