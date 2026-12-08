"""`trust risk init|validate|list|report`."""
from __future__ import annotations

from .. import risks as rk
from ..regutil import add_manual_evidence, today_of, utcnow, write_report
from ._util import commit, ctx, subparsers


def register(sub) -> None:
    p = subparsers(sub, "risk", "risk register")
    for name, fn, h in (("init", cmd_init, "create a starter register with 10 common SaaS risks"),
                        ("validate", cmd_validate, "check controls, residual <= inherent, acceptance, review dates"),
                        ("list", cmd_list, "risks with scores"),
                        ("report", cmd_report, "heat maps + effectiveness flags; registers evidence RSK-01.M1")):
        a = p.add_parser(name, help=h)
        a.add_argument("slug")
        a.set_defaults(func=fn)


def cmd_init(args) -> int:
    c = ctx(args.slug)
    path = rk.write_starter(c, utcnow())
    print(f"created {path}")
    commit(args, args.slug, "risks: starter register")
    return 0


def _checked(c):
    reg = rk.load(c.dir)
    errors, warnings = rk.validate(reg, c.catalog, today_of(None))
    for line in errors:
        print(f"ERROR {line}")
    for line in warnings:
        print(f"WARN  {line}")
    return reg, errors, warnings


def cmd_validate(args) -> int:
    c = ctx(args.slug)
    reg, errors, warnings = _checked(c)
    print(f"{len(reg.risks)} risks, {len(errors)} errors, {len(warnings)} warnings")
    return 1 if errors else 0


def cmd_list(args) -> int:
    reg = rk.load(ctx(args.slug).dir)
    for r in reg.risks:
        print(f"{r.id:6} {r.status:6} inherent {r.inherent:2} {rk.level(r.inherent):8} -> residual {r.residual:2} "
              f"{rk.level(r.residual):8} {r.treatment:8} {r.title}")
    print(f"{len(reg.risks)} risks")
    return 0


def cmd_report(args) -> int:
    c = ctx(args.slug)
    reg, errors, _ = _checked(c)
    if errors:
        print("report not written: fix the errors above first")
        return 1
    now = utcnow()
    text = rk.build_report(c, reg, now)
    out = write_report(c, "risk-register", text, now)
    e = add_manual_evidence(c, out.read_text(encoding="utf-8"), name=out.name, spec="RSK-01.M1", now=now,
                            method=f"risk register report with {len(reg.risks)} risks",
                            note="heat maps and treatment-effectiveness flags")
    print(out)
    print(f"{e['id']} RSK-01.M1 sha256={e['sha256'][:12]}")
    commit(args, args.slug, f"risk: report {out.name}")
    return 0
