"""`trust catalog show <ID> [--framework F]`: one control's mappings across ALL mapping files, or a requirement's controls.

Mappings for one framework are split over several files (e.g. soc2-2017.yaml, soc2-2017--security.yaml); this
command reads the merged catalog, so nobody (human or agent) has to grep individual files and miss entries.
"""
from __future__ import annotations

from ..catalog import Catalog
from ._util import subparsers


def register(sub) -> None:
    cat = subparsers(sub, "catalog", "inspect and validate the control catalog")
    p = cat.add_parser("show", help="a control's mapped requirements (all mapping files merged), or with "
                                    "--framework a requirement's controls")
    p.add_argument("id", help="control id (IAM-01) or, with --framework, a requirement id (A.8.15, CC6.1)")
    p.add_argument("--framework", help="limit to / look up in this framework id")
    p.set_defaults(func=cmd_show)


def cmd_show(args) -> int:
    cat = Catalog()
    key, fw = args.id.strip(), (args.framework or "").strip() or None
    if fw and fw not in cat.frameworks:
        raise ValueError(f"unknown framework {fw!r}")
    if key in cat.controls:
        ctl = cat.controls[key]
        print(f"{ctl.id} {ctl.title} (owner role: {ctl.owner_role}; frequency: {ctl.frequency})")
        print("evidence: " + ", ".join(f"{s.id} [{s.kind}]" for s in ctl.evidence))
        fws = [fw] if fw else sorted(f for f, m in cat.mappings.items() if key in m)
        for f in fws:
            print(f"{f}: " + " ".join(sorted(cat.mappings.get(f, {}).get(key, []))))
        if not fws:
            print("not mapped to any framework")
        return 0
    if not fw:
        raise ValueError(f"{key!r} is not a control id; for a requirement pass --framework")
    if key not in cat.frameworks[fw].requirements:
        raise ValueError(f"{key!r} is not a requirement of {fw}")
    print(f"{fw} {key}: {cat.frameworks[fw].requirements[key]}")
    print(f"controls: " + " ".join(sorted(cat.coverage(fw)[key])))
    return 0
