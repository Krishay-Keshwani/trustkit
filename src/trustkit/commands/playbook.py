"""`trust playbook list|run`: expand a playbook template into kanban tasks on board grc-<slug>."""
from __future__ import annotations

import os

from .. import playbooks
from ..client import client_dir, load_program
from ._util import subparsers


def register(sub) -> None:
    pb = subparsers(sub, "playbook", "repeatable engagement playbooks as kanban task graphs")
    pb.add_parser("list", help="list playbook templates").set_defaults(func=cmd_list)
    r = pb.add_parser("run", help="create the playbook's tasks on board grc-<slug>")
    r.add_argument("slug")
    r.add_argument("playbook")
    r.add_argument("--dry-run", action="store_true", help="print the hermes commands instead of running them")
    r.add_argument("--approver", default=os.environ.get("TRUST_APPROVER", playbooks.DEFAULT_APPROVER),
                   help="human assignee for approval steps (default: krishay)")
    r.set_defaults(func=cmd_run)


def cmd_list(args) -> int:
    books = playbooks.load_all()
    for pb in books.values():
        approvals = sum(s.kind == "approval" for s in pb.steps)
        print(f"{pb.id:26} {len(pb.steps):2} steps ({approvals} approvals)  {pb.title}")
    print(f"{len(books)} playbooks")
    return 0


def cmd_run(args) -> int:
    load_program(args.slug)                       # unknown client -> error
    pb = playbooks.get(args.playbook)
    workdir = client_dir(args.slug).as_posix()
    return playbooks.run(args.slug, workdir, pb, approver=args.approver, dry_run=args.dry_run)
