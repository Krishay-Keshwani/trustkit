"""trust audit create|list|show|request add|provide|close|pbc."""
from __future__ import annotations

from datetime import date, datetime, timezone

from .. import audits as A
from ._util import commit, ctx, subparsers

TYPES = list(A.AuditType.__args__)
STATUSES = list(A.AuditStatus.__args__)


def _date(s: str) -> date:
    try:
        return date.fromisoformat(s)
    except ValueError:
        raise ValueError(f"expected YYYY-MM-DD, got {s!r}") from None


def register(sub) -> None:
    au = subparsers(sub, "audit", "audit engagements and PBC request lists")
    cr = au.add_parser("create", help="create an audit engagement")
    cr.add_argument("slug")
    cr.add_argument("id")
    cr.add_argument("--framework", required=True)
    cr.add_argument("--type", required=True, choices=TYPES)
    cr.add_argument("--firm", required=True)
    cr.add_argument("--period-start", type=_date)
    cr.add_argument("--period-end", type=_date)
    cr.add_argument("--status", choices=STATUSES, default="planning")
    cr.set_defaults(func=cmd_create)
    ls = au.add_parser("list", help="list audits")
    ls.add_argument("slug")
    ls.set_defaults(func=cmd_list)
    sh = au.add_parser("show", help="show one audit and its requests")
    sh.add_argument("slug")
    sh.add_argument("id")
    sh.set_defaults(func=cmd_show)
    pb = au.add_parser("pbc", help="export the PBC list (md + csv) with SLA status")
    pb.add_argument("slug")
    pb.add_argument("id")
    pb.set_defaults(func=cmd_pbc)

    rq = au.add_parser("request", help="manage PBC requests")
    rs = rq.add_subparsers(dest="req_sub", required=True)
    ad = rs.add_parser("add")
    ad.add_argument("slug")
    ad.add_argument("audit_id")
    ad.add_argument("--text", required=True)
    ad.add_argument("--due", required=True, type=_date)
    ad.add_argument("--controls", default="", help="comma-separated control ids")
    ad.add_argument("--id", dest="request_id")
    ad.set_defaults(func=cmd_req_add)
    pv = rs.add_parser("provide", help="link existing evidence ids and mark the request provided")
    pv.add_argument("slug")
    pv.add_argument("audit_id")
    pv.add_argument("request_id")
    pv.add_argument("--evidence", required=True, help="comma-separated evidence ids, e.g. EV-000012,EV-000013")
    pv.add_argument("--notes", default="")
    pv.set_defaults(func=cmd_req_provide)
    cl = rs.add_parser("close", help="accept (default) or reject a provided request")
    cl.add_argument("slug")
    cl.add_argument("audit_id")
    cl.add_argument("request_id")
    grp = cl.add_mutually_exclusive_group()
    grp.add_argument("--accept", dest="accepted", action="store_true", default=True)
    grp.add_argument("--reject", dest="accepted", action="store_false")
    cl.add_argument("--notes", default="")
    cl.set_defaults(func=cmd_req_close)


def _csv(s: str) -> list[str]:
    return [x.strip() for x in s.split(",") if x.strip()]


def cmd_create(args) -> int:
    c = ctx(args.slug)
    a = A.create_audit(c, args.id, args.framework, args.type, args.firm, args.period_start, args.period_end,
                       args.status)
    print(f"created audit {a.id} ({a.type}, {a.framework}, {a.firm})")
    commit(args, args.slug, f"audit: create {a.id}")
    return 0


def cmd_list(args) -> int:
    c = ctx(args.slug)
    today = datetime.now(timezone.utc).date()
    audits = A.list_audits(c)
    for a in audits:
        open_n = sum(r.status in ("open", "rejected") for r in a.requests)
        over = sum(A.sla_status(r, today).startswith(("overdue", "rework needed (overdue")) for r in a.requests)
        print(f"{a.id:24} {a.type:17} {a.framework:16} {a.status:10} {a.firm}  "
              f"requests={len(a.requests)} open={open_n} overdue={over}")
    print(f"{len(audits)} audits")
    return 0


def cmd_show(args) -> int:
    c = ctx(args.slug)
    a = A.load_audit(c, args.id)
    today = datetime.now(timezone.utc).date()
    print(f"{a.id}: {a.type} / {a.framework} / {a.firm} / {a.status}  period {a.period_start or '-'}..{a.period_end or '-'}")
    for r in A.pbc_rows(a, today):
        print(f"  {r['id']:9} {r['status']:9} due {r['due']} [{r['sla']}] {r['request']}"
              + (f"  evidence: {r['evidence_ids']}" if r["evidence_ids"] else ""))
    return 0


def cmd_pbc(args) -> int:
    c = ctx(args.slug)
    out = A.export_pbc(c, args.id)
    print(c.dir / out["md"])
    print(c.dir / out["csv"])
    commit(args, args.slug, f"audit: pbc export {args.id}")
    return 0


def cmd_req_add(args) -> int:
    c = ctx(args.slug)
    r = A.add_request(c, args.audit_id, args.text, args.due, _csv(args.controls), args.request_id)
    print(f"added {r.id} (due {r.due})")
    commit(args, args.slug, f"audit: {args.audit_id} add {r.id}")
    return 0


def cmd_req_provide(args) -> int:
    c = ctx(args.slug)
    r = A.provide(c, args.audit_id, args.request_id, _csv(args.evidence), args.notes)
    print(f"{r.id} provided with {', '.join(r.evidence_ids)}")
    commit(args, args.slug, f"audit: {args.audit_id} provide {r.id}")
    return 0


def cmd_req_close(args) -> int:
    c = ctx(args.slug)
    r = A.close_request(c, args.audit_id, args.request_id, args.accepted, args.notes)
    print(f"{r.id} {r.status}")
    commit(args, args.slug, f"audit: {args.audit_id} {r.status} {r.id}")
    return 0
