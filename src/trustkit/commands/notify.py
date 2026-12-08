"""`trust notify digest|send`: owner digests into <client>/outbox and SMTP delivery (dry run by default)."""
from __future__ import annotations

from .. import notifications, outbox
from ..status import compute
from ._util import commit, ctx, subparsers


def register(sub) -> None:
    n = subparsers(sub, "notify", "owner digests and outbox delivery")
    d = n.add_parser("digest", help="build one digest per owner role into <client>/outbox/")
    d.add_argument("slug")
    d.set_defaults(func=cmd_digest)
    s = n.add_parser("send", help="send the outbox (dry run unless --send)")
    s.add_argument("slug")
    s.add_argument("--send", action="store_true", help="actually deliver via SMTP (settings from notify.yaml)")
    s.set_defaults(func=cmd_send)


def cmd_digest(args) -> int:
    c = ctx(args.slug)
    st = compute(c.catalog, c.program, c.store.entries())
    paths, unaddressed = notifications.write_digests(c, st)
    print(f"[{args.slug}] {len(paths)} digest(s) written to outbox ({unaddressed} without recipients in owners.yaml)")
    commit(args, args.slug, "notify digest")      # outbox/ and owners.yaml are gitignored; only .gitignore can change
    return 0


def cmd_send(args) -> int:
    c = ctx(args.slug)
    r = notifications.send_outbox(c, send=args.send)
    if not args.send:
        print(f"[{args.slug}] dry run: {r.messages} message(s) in outbox, {r.recipients} recipient(s), "
              f"{r.skipped_no_recipient} without recipients; use --send to deliver")
        return 0
    print(f"[{args.slug}] sent {r.sent}/{r.messages} message(s) to {r.recipients} recipient(s); "
          f"{r.skipped_no_recipient} without recipients, {r.failed} failed")
    return 1 if r.failed else 0
