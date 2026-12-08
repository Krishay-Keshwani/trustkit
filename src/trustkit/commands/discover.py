"""trust discover <slug> [--csv file --kind oauth|sso|expense --map ...]  (proposals only)."""
from __future__ import annotations

from pathlib import Path

from ..discovery import KINDS, import_discovery_csv, run_discovery
from ._util import commit, ctx


def register(sub) -> None:
    d = sub.add_parser("discover", help="classify discovered SaaS/AI apps; writes vendors/ and ai-systems/ proposals")
    d.add_argument("slug")
    d.add_argument("--csv", help="optional export to import first (OAuth grants, SSO apps or expenses)")
    d.add_argument("--kind", choices=sorted(KINDS), help="what the CSV is (required with --csv)")
    d.add_argument("--map", action="append", default=[], metavar='FIELD="CSV Column"',
                   help="fields: app, vendor, users, user, first_seen (columns are auto-detected when omitted)")
    d.set_defaults(func=cmd_discover)


def cmd_discover(args) -> int:
    c = ctx(args.slug)
    if args.csv:
        if not args.kind:
            raise ValueError("--kind oauth|sso|expense is required with --csv")
        mapping = {}
        for item in args.map:
            if "=" not in item:
                raise ValueError(f"--map expects field=\"CSV Column\", got {item!r}")
            k, v = item.split("=", 1)
            mapping[k.strip()] = v.strip().strip('"')
        e = import_discovery_csv(c, Path(args.csv), args.kind, mapping)
        print(f"{e['id']} vendors_discovered/discovery-{args.kind}: {e['records']} apps")
    elif args.map or args.kind:
        raise ValueError("--kind/--map only apply together with --csv")
    props, ai = run_discovery(c)
    tiers = {t: sum(1 for p in props if p["suggested_tier"] == t) for t in (1, 2, 3)}
    unknown = sum(1 for p in props if not p["known"])
    print(f"{len(props)} vendor proposals (tier 1: {tiers[1]}, tier 2: {tiers[2]}, tier 3: {tiers[3]}; "
          f"{unknown} unclassified), {len(ai)} AI system proposals")
    print("written: vendors/proposed.yaml, ai-systems/proposed.yaml (proposals only; the registers are untouched)")
    commit(args, args.slug, f"discovery proposals: {len(props)} vendors, {len(ai)} AI")
    return 0
