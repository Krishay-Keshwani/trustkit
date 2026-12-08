"""`trust policy init|list|approve|due|ack`."""
from __future__ import annotations

from .. import policies as pol
from ..regutil import today_of
from ._util import commit, ctx, subparsers


def register(sub) -> None:
    p = subparsers(sub, "policy", "policy pack: templates, approval, review dates")
    a = p.add_parser("init", help="copy policy templates into the client (never overwrites)")
    a.add_argument("slug")
    a.set_defaults(func=cmd_init)
    a = p.add_parser("list", help="policies with version and approval state")
    a.add_argument("slug")
    a.set_defaults(func=cmd_list)
    a = p.add_parser("approve", help="approve a policy and register it as evidence")
    a.add_argument("slug")
    a.add_argument("policy_id")
    a.add_argument("--by", required=True, help="approving ROLE (not an email)")
    a.set_defaults(func=cmd_approve)
    a = p.add_parser("due", help="policies overdue for review or never approved")
    a.add_argument("slug")
    a.set_defaults(func=cmd_due)
    a = p.add_parser("ack", help="record acknowledgements (person_ids) as POL-01.M2 evidence")
    a.add_argument("slug")
    a.add_argument("policy_id")
    a.add_argument("--person", action="append", required=True, help="person_id (repeatable)")
    a.set_defaults(func=cmd_ack)


def cmd_init(args) -> int:
    c = ctx(args.slug)
    created, skipped = pol.init_policies(c)
    for n in created:
        print(f"created policies/{n}")
    if skipped:
        print(f"skipped {len(skipped)} existing: {', '.join(skipped)}")
    commit(args, args.slug, f"policies: init {len(created)} from templates")
    return 0


def cmd_list(args) -> int:
    c = ctx(args.slug)
    items = pol.load_policies(c.dir)
    for p in items:
        state = f"approved {p.meta.approved_at} by {p.meta.approved_by}, review {p.review_due}" if p.approved else "DRAFT"
        print(f"{p.meta.id:10} v{p.meta.version:6} {p.meta.title}  [{state}]")
    print(f"{len(items)} policies, {sum(p.approved for p in items)} approved")
    return 0


def cmd_approve(args) -> int:
    c = ctx(args.slug)
    p, entries, warnings = pol.approve_policy(c, args.policy_id, args.by)
    print(f"{p.meta.id} approved by {p.meta.approved_by} on {p.meta.approved_at}, version {p.meta.version}")
    for e in entries:
        print(f"{e['id']} {e['spec']} sha256={e['sha256'][:12]}")
    for w in warnings:
        print(f"WARN {w}")
    commit(args, args.slug, f"policy: approve {p.meta.id} v{p.meta.version}")
    return 0


def cmd_due(args) -> int:
    c = ctx(args.slug)
    rows = pol.due_policies(pol.load_policies(c.dir), today_of(None))
    for kind, p, due in rows:
        print(f"{kind} {p.meta.id} {p.meta.title}" + (f" (due {due}, cycle {p.meta.review_cycle_months} months)" if due else ""))
    print(f"{len(rows)} policies need attention")
    return 0


def cmd_ack(args) -> int:
    c = ctx(args.slug)
    e = pol.record_acknowledgements(c, args.policy_id, args.person)
    print(f"{e['id']} {e['spec']} sha256={e['sha256'][:12]}")
    commit(args, args.slug, f"policy: acknowledgements {args.policy_id}")
    return 0
