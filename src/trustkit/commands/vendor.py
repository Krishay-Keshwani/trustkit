"""`trust vendor init|list|due|score|review`."""
from __future__ import annotations

import json
from dataclasses import asdict

from .. import vendors as vd
from ..regutil import add_manual_evidence, today_of, utcnow, write_report
from ._util import commit, ctx, subparsers


def register(sub) -> None:
    p = subparsers(sub, "vendor", "vendor register and risk score")
    for name, fn, h in (("init", cmd_init, "create a register with one example vendor"),
                        ("list", cmd_list, "vendors with tier, data and review date"),
                        ("due", cmd_due, "tier-1 without assurance, stale SOC reports, overdue reviews, carve-outs without CUECs"),
                        ("score", cmd_score, "risk score 0-100 with every component (docs/vendor-score.md)"),
                        ("review", cmd_review, "write the vendor review report; --evidence registers VEN-01.M1")):
        a = p.add_parser(name, help=h)
        a.add_argument("slug")
        if name == "score":
            a.add_argument("--json", action="store_true")
        if name == "review":
            a.add_argument("--evidence", action="store_true", help="register the report as evidence VEN-01.M1")
        a.set_defaults(func=fn)


def cmd_init(args) -> int:
    c = ctx(args.slug)
    path = vd.write_starter(c, utcnow())
    print(f"created {path}")
    commit(args, args.slug, "vendors: starter register")
    return 0


def cmd_list(args) -> int:
    reg = vd.load(ctx(args.slug).dir)
    for v in reg.vendors:
        print(f"T{v.tier} {v.name:32} {v.service:24} personal={str(v.personal_data):5} ai={v.ai_usage:24} review {v.next_review}")
    print(f"{len(reg.vendors)} vendors")
    return 0


def cmd_due(args) -> int:
    reg = vd.load(ctx(args.slug).dir)
    flags = vd.due(reg.vendors, today_of(None))
    for f in flags:
        print(f"{f.vendor}: {f.kind}: {f.detail}")
    print(f"{len(flags)} items due across {len(reg.vendors)} vendors")
    return 0


def cmd_score(args) -> int:
    reg = vd.load(ctx(args.slug).dir)
    scores = sorted((vd.score(v, today_of(None)) for v in reg.vendors), key=lambda s: (-s.total, s.vendor))
    if args.json:
        print(json.dumps([asdict(s) for s in scores], indent=2, default=str))
        return 0
    for s in scores:
        print(f"{s.vendor}: {s.total}/100 {s.band}")
        for comp in s.components:
            print(f"    {comp.name:17} {comp.points:2}/{comp.max:<2} {comp.reason}")
    return 0


def cmd_review(args) -> int:
    c = ctx(args.slug)
    reg = vd.load(c.dir)
    now = utcnow()
    text = vd.review_markdown(c.program.name, reg, now)
    out = write_report(c, "vendor-review", text, now)
    print(out)
    if args.evidence:
        e = add_manual_evidence(c, out.read_text(encoding="utf-8"), name=out.name, spec="VEN-01.M1", now=now,
                                method=f"vendor register and scores, {len(reg.vendors)} vendors",
                                note="score method docs/vendor-score.md")
        print(f"{e['id']} VEN-01.M1 sha256={e['sha256'][:12]}")
    commit(args, args.slug, f"vendor: review {out.name}")
    return 0
