"""`trust automation list|test`; registers the monitor hook that fires <client>/automations.yaml rules."""
from __future__ import annotations

from .. import automations
from . import core
from ._util import ctx, subparsers

if automations.monitor_hook not in core.MONITOR_HOOKS:
    core.MONITOR_HOOKS.append(automations.monitor_hook)


def register(sub) -> None:
    au = subparsers(sub, "automation", "automation rules reacting to monitor changes")
    ls = au.add_parser("list", help="show the rules in <client>/automations.yaml")
    ls.add_argument("slug")
    ls.set_defaults(func=cmd_list)
    t = au.add_parser("test", help="dry run: show what would fire for a hypothetical change")
    t.add_argument("slug")
    t.add_argument("--control", required=True)
    t.add_argument("--to", required=True)
    t.add_argument("--from", dest="from_status", default="pass")
    t.set_defaults(func=cmd_test)


def cmd_list(args) -> int:
    c = ctx(args.slug)
    auto = automations.load(c.dir)
    for r in auto.rules:
        w = r.when
        frm = f" from={','.join(w.from_)}" if w.from_ else ""
        fw = f" framework={w.framework}" if w.framework else ""
        print(f"{r.id}: control={w.control} to={','.join(w.to)}{frm}{fw} -> {', '.join(a.kind for a in r.do)}")
    print(f"{len(auto.rules)} rule(s)")
    return 0


def cmd_test(args) -> int:
    c = ctx(args.slug)
    if args.control not in c.catalog.controls:
        raise ValueError(f"unknown control {args.control}")
    status = {"frameworks": {fw: {"requirements": {r: {"controls": cs} for r, cs in c.catalog.coverage(fw).items()}}
                             for fw in c.program.frameworks if fw in c.catalog.frameworks}}
    line = f"{args.control}: {args.from_status} -> {args.to}"
    todo = automations.plan(c, status, [line])
    print(f"dry run: {line}")
    for rule, action, v in todo:
        if action.kind == "create_task":
            t = action.create_task
            print(f"  {rule.id}: would create task {automations.render(t.title, v)!r}")  # type: ignore[union-attr]
        elif action.kind == "notify_owner":
            print(f"  {rule.id}: would write outbox message to role {v['owner_role']!r}")
        else:
            print(f"  {rule.id}: would log the change")
    print(f"{len(todo)} action(s) would fire; nothing was executed")
    return 0
