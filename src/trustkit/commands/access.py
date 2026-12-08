"""`trust client access <slug> [--set LEVEL]`: per-client agent data-access level."""
from __future__ import annotations

import re

from ..access import DESCRIPTION
from ..client import client_dir, load_program
from ._util import commit, subparsers

LEVELS = list(DESCRIPTION)


def register(sub) -> None:
    cl = subparsers(sub, "client", "client programs")
    p = cl.add_parser("access", help="show or set what the AI agent may read for this client")
    p.add_argument("slug")
    p.add_argument("--set", dest="level")
    p.set_defaults(func=cmd_access)


def cmd_access(args) -> int:
    program = load_program(args.slug)
    if not args.level:
        print(f"{args.slug}: agent_access = {program.agent_access} ({DESCRIPTION[program.agent_access]})")
        return 0
    if args.level not in LEVELS:
        raise ValueError(f"level must be one of {', '.join(LEVELS)}")
    f = client_dir(args.slug) / "program.yaml"
    text = f.read_text(encoding="utf-8")
    line = f"agent_access: {args.level}"
    text = re.sub(r"(?m)^agent_access:.*$", line, text) if re.search(r"(?m)^agent_access:", text) \
        else text.rstrip("\n") + "\n" + line + "\n"
    f.write_text(text, encoding="utf-8")
    load_program(args.slug)                       # re-validate
    print(f"{args.slug}: agent_access = {args.level} ({DESCRIPTION[args.level]})")
    commit(args, args.slug, f"agent access: {args.level}")
    return 0
