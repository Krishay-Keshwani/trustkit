"""trust soa <slug>: ISO/IEC 27001:2022 Statement of Applicability."""
from __future__ import annotations

from ..soa import generate_soa
from ._util import commit, ctx


def register(sub) -> None:
    p = sub.add_parser("soa", help="ISO 27001:2022 Statement of Applicability (md + csv, registered as GOV-95.M1)")
    p.add_argument("slug")
    p.set_defaults(func=cmd_soa)


def cmd_soa(args) -> int:
    c = ctx(args.slug)
    out = generate_soa(c)
    print(c.dir / out["md"])
    print(c.dir / out["csv"])
    print(f"evidence {', '.join(out['evidence'])} for GOV-95.M1")
    commit(args, args.slug, f"soa: {out['md']}")
    return 0
