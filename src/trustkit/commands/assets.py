"""`trust assets <slug>`: asset register report + AST-93.M1 evidence."""
from __future__ import annotations

from .. import assets as at
from ..regutil import add_manual_evidence, utcnow, write_report
from ._util import commit, ctx


def register(sub) -> None:
    p = sub.add_parser("assets", help="build the asset register from snapshots + assets/manual.yaml (AST-93)")
    p.add_argument("slug")
    p.set_defaults(func=cmd_assets)


def cmd_assets(args) -> int:
    c = ctx(args.slug)
    now = utcnow()
    text, counts = at.build(c, now)
    out = write_report(c, "assets", text, now)
    e = add_manual_evidence(c, out.read_text(encoding="utf-8"), name=out.name, spec="AST-93.M1", now=now,
                            method=f"asset register, {counts['total']} assets", note="latest snapshots plus manual list")
    print(out)
    print(f"{counts['total']} assets ({counts['devices']} devices, {counts['repos']} repos, {counts['apps']} apps, "
          f"{counts['systems']} systems, {counts['manual']} manual)")
    print(f"{e['id']} AST-93.M1 sha256={e['sha256'][:12]}")
    commit(args, args.slug, f"assets: {out.name}")
    return 0
