"""`trust commitments init|validate|list|report`: contract/DPA/SLA commitments mapped to controls (CMP-10)."""
from __future__ import annotations

from .. import commitments as cm
from ..regutil import add_manual_evidence, today_of, utcnow, write_report
from . import core
from ._util import commit, ctx, subparsers


def register(sub) -> None:
    p = subparsers(sub, "commitments", "contractual commitments mapped to controls")
    for name, fn, h in (("init", cmd_init, "create commitments/register.yaml with one example"),
                        ("validate", cmd_validate, "check ids, mapped controls and renewal dates"),
                        ("list", cmd_list, "active commitments (optionally only those that depend on --control)"),
                        ("report", cmd_report, "at-risk report; registers evidence CMP-10.M1")):
        a = p.add_parser(name, help=h)
        a.add_argument("slug")
        if name == "list":
            a.add_argument("--control", help="only commitments that depend on this control")
        a.set_defaults(func=fn)


def _commitments_monitor_hook(c, old, new, changes):
    if not cm.register_path(c.dir).exists():
        return []
    try:
        reg = cm.load(c.dir)
    except Exception as exc:       # a broken register must not break monitoring; type only, no content
        return [f"COMMITMENT register unreadable ({type(exc).__name__})"]
    return cm.newly_broken(reg, old, new)


if _commitments_monitor_hook not in core.MONITOR_HOOKS:
    core.MONITOR_HOOKS.append(_commitments_monitor_hook)


def cmd_init(args) -> int:
    path = cm.write_template(ctx(args.slug), utcnow())
    print(f"created {path}")
    commit(args, args.slug, "commitments: template register")
    return 0


def _checked(c):
    reg = cm.load(c.dir)
    errors, warnings = cm.validate(reg, c.catalog, today_of(None))
    for line in errors:
        print(f"ERROR {line}")
    for line in warnings:
        print(f"WARN  {line}")
    return reg, errors, warnings


def cmd_validate(args) -> int:
    reg, errors, warnings = _checked(ctx(args.slug))
    print(f"{len(reg.commitments)} commitments, {len(errors)} errors, {len(warnings)} warnings")
    return 1 if errors else 0


def cmd_list(args) -> int:
    reg = cm.load(ctx(args.slug).dir)
    items = cm.by_control(reg, args.control) if args.control else reg.commitments
    for x in items:
        print(f"{x.id:8} {x.status:7} {x.counterparty[:24]:24} {x.source:18} {', '.join(x.controls) or '-':20} {x.summary}")
    print(f"{len(items)} commitments" + (f" depend on {args.control}" if args.control else ""))
    return 0


def cmd_report(args) -> int:
    c = ctx(args.slug)
    reg, errors, _ = _checked(c)
    if errors:
        print("report not written: fix the errors above first")
        return 1
    now = utcnow()
    text, n_risk = cm.build_report(c, reg, now)
    out = write_report(c, "commitments", text, now)
    e = add_manual_evidence(c, out.read_text(encoding="utf-8"), name=out.name, spec="CMP-10.M1", now=now,
                            method=f"commitments register, {len(cm.active(reg))} active",
                            note=f"{n_risk} at risk (mapped control fail/error/stale/no-evidence)")
    print(out)
    print(f"{len(cm.active(reg))} active commitments, {n_risk} at risk")
    print(f"{e['id']} CMP-10.M1 sha256={e['sha256'][:12]}")
    commit(args, args.slug, f"commitments: report {out.name}")
    return 0
