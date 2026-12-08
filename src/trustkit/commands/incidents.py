"""trust incident add|list|due|report|update|export: incident register with regulator clocks."""
from __future__ import annotations

from datetime import datetime, timezone

from .. import incidents as I
from . import core
from ._util import commit, ctx, subparsers


def _ts(s: str) -> datetime:
    try:
        t = datetime.fromisoformat(s)
    except ValueError:
        raise ValueError(f"expected ISO timestamp like 2026-11-01T10:30:00Z, got {s!r}") from None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def _regulator(spec: str) -> I.RegulatorReport:
    """NAME[:required|:optional][@ISO_TIMESTAMP]  e.g. cert-in:required@2026-11-01T10:30:00Z"""
    head, _, at = spec.partition("@")
    name, _, flag = head.partition(":")
    if name not in I.CLOCK_HOURS:
        raise ValueError(f"unknown regulator {name!r}; use one of {', '.join(I.CLOCK_HOURS)}")
    if flag not in ("", "required", "optional"):
        raise ValueError(f"regulator flag must be required or optional, got {flag!r}")
    return I.RegulatorReport(name=name, required=flag != "optional", reported_at=_ts(at) if at else None)


def register(sub) -> None:
    inc = subparsers(sub, "incident", "incident register and regulator notification clocks")
    ad = inc.add_parser("add", help="record an incident")
    ad.add_argument("slug")
    ad.add_argument("--title", required=True)
    ad.add_argument("--severity", required=True, choices=list(I.Severity.__args__))
    ad.add_argument("--detected-at", required=True, type=_ts)
    ad.add_argument("--contained-at", type=_ts)
    ad.add_argument("--resolved-at", type=_ts)
    ad.add_argument("--customers-notified-at", type=_ts)
    ad.add_argument("--personal-data-breach", action="store_true")
    ad.add_argument("--regulator", action="append", default=[], type=_regulator, metavar="NAME[:optional][@TS]",
                    help="repeatable; cert-in, dpdp-board, gdpr-sa, sec, other")
    ad.add_argument("--no-auto-regulators", action="store_true",
                    help="do not add regulators listed in program.yaml 'regulators'")
    ad.add_argument("--id", dest="incident_id")
    ad.add_argument("--root-cause")
    ad.add_argument("--lessons")
    ad.set_defaults(func=cmd_add)

    ls = inc.add_parser("list", help="list incidents")
    ls.add_argument("slug")
    ls.set_defaults(func=cmd_list)

    du = inc.add_parser("due", help="regulator reports that are overdue or still pending")
    du.add_argument("slug")
    du.add_argument("--all", action="store_true", help="also show reports already made (on-time / late)")
    du.add_argument("--fail-on-overdue", action="store_true", help="exit 1 when something is overdue")
    du.set_defaults(func=cmd_due)

    rp = inc.add_parser("report", help="record that a regulator was notified")
    rp.add_argument("slug")
    rp.add_argument("incident_id")
    rp.add_argument("--regulator", required=True, choices=list(I.CLOCK_HOURS))
    rp.add_argument("--at", required=True, type=_ts)
    rp.add_argument("--detailed", action="store_true", help="dpdp-board detailed (72h) report")
    rp.set_defaults(func=cmd_report)

    up = inc.add_parser("update", help="update containment/resolution/notification/lessons")
    up.add_argument("slug")
    up.add_argument("incident_id")
    up.add_argument("--contained-at", type=_ts)
    up.add_argument("--resolved-at", type=_ts)
    up.add_argument("--customers-notified-at", type=_ts)
    up.add_argument("--root-cause")
    up.add_argument("--lessons")
    up.set_defaults(func=cmd_update)

    ex = inc.add_parser("export", help="write the register as dataset 'incidents' and as INC-96.M1 evidence")
    ex.add_argument("slug")
    ex.set_defaults(func=cmd_export)


def cmd_add(args) -> int:
    c = ctx(args.slug)
    inc = I.add_incident(c, args.title, args.severity, args.detected_at, incident_id=args.incident_id,
                         contained_at=args.contained_at, resolved_at=args.resolved_at,
                         personal_data_breach=args.personal_data_breach, regulators=args.regulator,
                         auto_regulators=not args.no_auto_regulators,
                         customers_notified_at=args.customers_notified_at, root_cause=args.root_cause,
                         lessons=args.lessons)
    print(f"recorded {inc.id} ({inc.severity})")
    for x in I.clocks(inc, datetime.now(timezone.utc)):
        print("  " + I.describe(x))
    commit(args, args.slug, f"incident: add {inc.id}")
    return 0


def cmd_list(args) -> int:
    reg = I.load_register(ctx(args.slug))
    for i in sorted(reg.incidents, key=lambda x: x.detected_at):
        print(f"{i.id:14} {i.severity} {I._status(i):9} {i.detected_at:%Y-%m-%d %H:%MZ} "
              f"{'PDB ' if i.personal_data_breach else '    '}{i.title}")
    print(f"{len(reg.incidents)} incidents")
    return 0


def cmd_due(args) -> int:
    reg = I.load_register(ctx(args.slug))
    items = I.due_items(reg, datetime.now(timezone.utc), include_done=args.all)
    for x in items:
        print(I.describe(x))
    overdue = sum(x["state"] == "overdue" for x in items)
    print(f"{len(items)} items, {overdue} overdue")
    return 1 if (overdue and args.fail_on_overdue) else 0


def cmd_report(args) -> int:
    c = ctx(args.slug)
    inc = I.record_report(c, args.incident_id, args.regulator, args.at, args.detailed)
    for x in I.clocks(inc, datetime.now(timezone.utc)):
        if x["regulator"] == args.regulator:
            print(I.describe(x))
    commit(args, args.slug, f"incident: {inc.id} reported to {args.regulator}")
    return 0


def cmd_update(args) -> int:
    c = ctx(args.slug)
    inc = I.update_incident(c, args.incident_id, contained_at=args.contained_at, resolved_at=args.resolved_at,
                            customers_notified_at=args.customers_notified_at, root_cause=args.root_cause,
                            lessons=args.lessons)
    print(f"updated {inc.id}")
    commit(args, args.slug, f"incident: update {inc.id}")
    return 0


def cmd_export(args) -> int:
    c = ctx(args.slug)
    r = I.export_register(c)
    if r["snapshot"]:
        print(f"dataset incidents: {r['snapshot']['id']} ({r['snapshot']['records']} records)")
    else:
        print("no incidents recorded: dataset snapshot skipped")
    print(f"evidence {r['evidence']['id']} for {I.SPEC}; {r['overdue']} overdue, {r['late']} reported late")
    commit(args, args.slug, f"incident: export register ({r['evidence']['id']})")
    return 0


def _monitor_hook(c, old, new, changes) -> list[str]:
    try:
        reg = I.load_register(c)
    except Exception as exc:       # a broken register must not break monitoring; log type only, no content
        return [f"INCIDENT register unreadable ({type(exc).__name__})"]
    return ["INCIDENT " + I.describe(x) for x in I.due_items(reg, datetime.now(timezone.utc))
            if x["state"] in ("overdue", "asap")]


if _monitor_hook not in core.MONITOR_HOOKS:
    core.MONITOR_HOOKS.append(_monitor_hook)
