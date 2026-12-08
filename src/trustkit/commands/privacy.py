"""`trust privacy ropa|dpia|dsar`."""
from __future__ import annotations

from datetime import date

from .. import privacy as pv
from ..regutil import add_manual_evidence, today_of, utcnow
from ._util import commit, ctx, subparsers


def register(sub) -> None:
    p = subparsers(sub, "privacy", "RoPA, DPIAs and data subject requests")
    r = p.add_parser("ropa", help="validate and list the record of processing; --evidence registers PRV-90.M1")
    r.add_argument("slug")
    r.add_argument("--init", action="store_true", help="create privacy/ropa.yaml with one example activity")
    r.add_argument("--evidence", action="store_true")
    r.set_defaults(func=cmd_ropa)

    d = p.add_parser("dpia", help="DPIA files")
    ds = d.add_subparsers(dest="dpia_cmd", required=True)
    a = ds.add_parser("list")
    a.add_argument("slug")
    a.set_defaults(func=cmd_dpia_list)
    a = ds.add_parser("new", help="create privacy/dpia/<id>.md from the template (id = RoPA activity id)")
    a.add_argument("slug")
    a.add_argument("id")
    a.set_defaults(func=cmd_dpia_new)
    a = ds.add_parser("approve", help="approve a completed DPIA and register it as PRV-91.M1")
    a.add_argument("slug")
    a.add_argument("id")
    a.add_argument("--by", required=True, help="approving ROLE (not an email)")
    a.set_defaults(func=cmd_dpia_approve)

    s = p.add_parser("dsar", help="data subject request log")
    ss = s.add_subparsers(dest="dsar_cmd", required=True)
    a = ss.add_parser("list", help="validate and list; --evidence registers PRV-92.M1")
    a.add_argument("slug")
    a.add_argument("--evidence", action="store_true")
    a.set_defaults(func=cmd_dsar_list)
    a = ss.add_parser("due", help="open requests by deadline")
    a.add_argument("slug")
    a.set_defaults(func=cmd_dsar_due)
    a = ss.add_parser("add")
    a.add_argument("slug")
    a.add_argument("id")
    a.add_argument("--type", required=True, choices=["access", "correction", "erasure", "portability", "grievance", "nomination"])
    a.add_argument("--jurisdiction", required=True, choices=["gdpr", "dpdp", "ccpa"])
    a.add_argument("--received", help="YYYY-MM-DD (default today)")
    a.add_argument("--due-days", type=int, help="extended period, up to the statutory ceiling")
    a.set_defaults(func=cmd_dsar_add)
    a = ss.add_parser("close")
    a.add_argument("slug")
    a.add_argument("id")
    a.add_argument("--closed", help="YYYY-MM-DD (default today)")
    a.set_defaults(func=cmd_dsar_close)


def _report(errors: list[str], warnings: list[str]) -> None:
    for e in errors:
        print(f"ERROR {e}")
    for w in warnings:
        print(f"WARN  {w}")


# ----------------------------------------------------------------------------- RoPA
def cmd_ropa(args) -> int:
    c = ctx(args.slug)
    if args.init:
        print(f"created {pv.write_starter_ropa(c, utcnow())}")
        commit(args, args.slug, "privacy: starter RoPA")
        return 0
    reg = pv.load_ropa(c.dir)
    errors, warnings = pv.validate_ropa(reg, c.dir, today_of(None))
    for a in reg.activities:
        print(f"{a.id:10} {a.lawful_basis:20} dpia={str(a.dpia_required):5} {a.activity}")
    _report(errors, warnings)
    print(f"{len(reg.activities)} activities, {len(errors)} errors, {len(warnings)} warnings")
    if errors:
        return 1
    if args.evidence:
        now = utcnow()
        e = add_manual_evidence(c, pv.ropa_markdown(c.program.name, reg, now), name="ropa.md", spec="PRV-90.M1", now=now,
                                method=f"RoPA export, {len(reg.activities)} activities", note="validated")
        print(f"{e['id']} PRV-90.M1 sha256={e['sha256'][:12]}")
        commit(args, args.slug, "privacy: RoPA evidence")
    return 0


# ----------------------------------------------------------------------------- DPIA
def cmd_dpia_list(args) -> int:
    rows = pv.dpia_rows(ctx(args.slug).dir)
    for aid, st in rows:
        print(f"{aid:12} {st}")
    print(f"{len(rows)} DPIAs or required DPIAs")
    return 0


def cmd_dpia_new(args) -> int:
    c = ctx(args.slug)
    path = pv.new_dpia(c, args.id)
    print(f"created {path}")
    commit(args, args.slug, f"privacy: DPIA {args.id} started")
    return 0


def cmd_dpia_approve(args) -> int:
    c = ctx(args.slug)
    e = pv.approve_dpia(c, args.id, args.by)
    print(f"{e['id']} PRV-91.M1 sha256={e['sha256'][:12]}")
    commit(args, args.slug, f"privacy: DPIA {args.id} approved")
    return 0


# ----------------------------------------------------------------------------- DSAR
def cmd_dsar_list(args) -> int:
    c = ctx(args.slug)
    reg = pv.load_dsar(c.dir)
    today = today_of(None)
    errors, warnings = pv.validate_dsar(reg, today)
    for r in sorted(reg.requests, key=lambda r: (r.received_at, r.id)):
        print(f"{pv.state(r, today):9} {r.id:10} {r.type:11} {r.jurisdiction:5} received {r.received_at} due {pv.due_date(r)}"
              + (f" closed {r.closed_at}" if r.closed_at else ""))
    _report(errors, warnings)
    s = pv.dsar_stats(reg, today)
    print(f"{s['total']} requests: {s['closed_on_time']} closed on time, {s['closed_late']} closed late, "
          f"{s['open']} open, {s['overdue']} overdue; {len(errors)} errors")
    if errors:
        return 1
    if args.evidence:
        if s["overdue"]:
            print(f"evidence not registered: {s['overdue']} open request(s) are overdue; resolve or close them first")
            return 1
        now = utcnow()
        e = add_manual_evidence(c, pv.dsar_markdown(c.program.name, reg, now), name="dsar-log.md", spec="PRV-92.M1", now=now,
                                method=f"DSAR log, {s['total']} requests", note=f"closed late {s['closed_late']}")
        print(f"{e['id']} PRV-92.M1 sha256={e['sha256'][:12]}")
        commit(args, args.slug, "privacy: DSAR evidence")
    return 0


def cmd_dsar_due(args) -> int:
    reg = pv.load_dsar(ctx(args.slug).dir)
    today = today_of(None)
    opened = sorted((r for r in reg.requests if not r.closed_at), key=pv.due_date)
    for r in opened:
        days = (pv.due_date(r) - today).days
        left = f"{days} days left" if days >= 0 else f"{-days} days overdue"
        print(f"{'OVERDUE ' if days < 0 else ''}{r.id} {r.type} {r.jurisdiction} due {pv.due_date(r)} ({left})")
    print(f"{len(opened)} open")
    return 0


def _date(s: str | None) -> date:
    return date.fromisoformat(s) if s else today_of(None)


def cmd_dsar_add(args) -> int:
    c = ctx(args.slug)
    reg = pv.load_dsar(c.dir)
    if any(r.id == args.id for r in reg.requests):
        raise ValueError(f"request {args.id} already exists")
    reg.requests.append(pv.DsarRequest(id=args.id, received_at=_date(args.received), type=args.type,
                                       jurisdiction=args.jurisdiction, due_days=args.due_days))
    errors, _ = pv.validate_dsar(reg, today_of(None))
    if errors:
        raise ValueError("; ".join(errors))
    pv.save_dsar(c.dir, reg)
    r = reg.requests[-1]
    print(f"{r.id} due {pv.due_date(r)}")
    commit(args, args.slug, f"privacy: DSAR {r.id} logged")
    return 0


def cmd_dsar_close(args) -> int:
    c = ctx(args.slug)
    reg = pv.load_dsar(c.dir)
    r = next((x for x in reg.requests if x.id == args.id), None)
    if r is None:
        raise ValueError(f"no request {args.id}")
    r.closed_at = _date(args.closed)
    errors, _ = pv.validate_dsar(reg, today_of(None))
    if errors:
        raise ValueError("; ".join(errors))
    pv.save_dsar(c.dir, reg)
    print(f"{r.id} closed {r.closed_at}: {pv.state(r, today_of(None))}")
    commit(args, args.slug, f"privacy: DSAR {r.id} closed")
    return 0
