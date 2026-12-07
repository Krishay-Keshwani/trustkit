"""trust access-review create|decide|complete|list|show: access review campaigns. Never revokes anything."""
from __future__ import annotations

from .. import accessreview as AR
from ._util import commit, ctx, subparsers


def register(sub) -> None:
    ar = subparsers(sub, "access-review", "access review campaigns built from the accounts dataset")
    cr = ar.add_parser("create", help="build a campaign from the latest accounts snapshot of one system")
    cr.add_argument("slug")
    cr.add_argument("--system", required=True)
    cr.add_argument("--reviewer-role")
    cr.set_defaults(func=cmd_create)

    ls = ar.add_parser("list")
    ls.add_argument("slug")
    ls.set_defaults(func=cmd_list)

    sh = ar.add_parser("show")
    sh.add_argument("slug")
    sh.add_argument("id")
    sh.set_defaults(func=cmd_show)

    de = ar.add_parser("decide", help="record keep/revoke for one item")
    de.add_argument("slug")
    de.add_argument("id")
    de.add_argument("--item", required=True, type=int)
    g = de.add_mutually_exclusive_group(required=True)
    g.add_argument("--keep", dest="decision", action="store_const", const="keep")
    g.add_argument("--revoke", dest="decision", action="store_const", const="revoke")
    de.add_argument("--note", default="")
    de.set_defaults(func=cmd_decide)

    co = ar.add_parser("complete", help="finalise (all items decided), write IAM-02.M1 evidence, print the revoke list")
    co.add_argument("slug")
    co.add_argument("id")
    co.add_argument("--by", required=True, metavar="ROLE")
    co.set_defaults(func=cmd_complete)


def cmd_create(args) -> int:
    c = ctx(args.slug)
    camp = AR.create_campaign(c, args.system, args.reviewer_role)
    print(f"created {camp.id}: {len(camp.items)} accounts on {camp.system} for {camp.reviewer_role} "
          f"({sum(i.is_admin for i in camp.items)} admin)")
    commit(args, args.slug, f"access-review: create {camp.id}")
    return 0


def cmd_list(args) -> int:
    camps = AR.list_campaigns(ctx(args.slug))
    for k in camps:
        done = sum(i.decision is not None for i in k.items)
        print(f"{k.id:32} {k.status:9} {k.system:12} {done}/{len(k.items)} decided  reviewer: {k.reviewer_role}")
    print(f"{len(camps)} campaigns")
    return 0


def cmd_show(args) -> int:
    k = AR.load_campaign(ctx(args.slug), args.id)
    print(f"{k.id}: {k.system} / {k.reviewer_role} / {k.status}")
    for i in k.items:
        print(f"  {i.n:4} {i.decision or '-':7} {i.username or '-':24} {i.person_id or '-':18} "
              f"{'ADMIN' if i.is_admin else '     '} last_login={i.last_login or 'never'}"
              + (f"  # {i.note}" if i.note else ""))
    return 0


def cmd_decide(args) -> int:
    c = ctx(args.slug)
    k = AR.decide(c, args.id, args.item, args.decision, args.note)
    print(f"item {args.item}: {args.decision}; {len(AR.undecided(k))} undecided")
    commit(args, args.slug, f"access-review: {k.id} item {args.item} {args.decision}")
    return 0


def cmd_complete(args) -> int:
    c = ctx(args.slug)
    k, revoke = AR.complete(c, args.id, args.by)
    print(f"completed {k.id}: evidence {k.evidence_id} for {AR.SPEC}; {len(k.items) - len(revoke)} kept, "
          f"{len(revoke)} to revoke")
    if revoke:
        print(f"REVOKE LIST for {k.system} (the platform never revokes access; action these in the system, "
              "then record the ticket as evidence):")
        for i in revoke:
            print(f"  REVOKE {k.system} {i.username or '-'} (person_id {i.person_id or '-'})"
                  + (" [ADMIN]" if i.is_admin else "") + (f"  # {i.note}" if i.note else ""))
    commit(args, args.slug, f"access-review: complete {k.id}")
    return 0
