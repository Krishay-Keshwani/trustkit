"""trust export <slug> --framework X [--audit ID] [--reidentify]: auditor evidence zip."""
from __future__ import annotations

import sys

from ..export import build_export
from ._util import commit, ctx


def register(sub) -> None:
    p = sub.add_parser("export", help="auditor export zip: matrix, latest evidence, manifest, verify output")
    p.add_argument("slug")
    p.add_argument("--framework", required=True)
    p.add_argument("--audit", help="audit id: adds its PBC list and the evidence linked to its requests")
    p.add_argument("--reidentify", action="store_true",
                   help="LOCAL USE ONLY: add people-mapping.csv (person_id -> email). Default: no emails anywhere")
    p.set_defaults(func=cmd_export)


def cmd_export(args) -> int:
    c = ctx(args.slug)
    if args.reidentify:
        print("WARNING: --reidentify adds real email addresses (people-mapping.csv). Keep this zip local; "
              "do not upload it to external services or share it beyond the auditor.", file=sys.stderr)
    r = build_export(c, args.framework, args.audit, args.reidentify)
    print(r["path"])
    print(f"{len(r['evidence'])} evidence files, chain head {r['head']}, {len(r['problems'])} integrity problems"
          + (f", {len(r['redacted'])} files with emails masked" if r["redacted"] else ""))
    commit(args, args.slug, f"export: {r['path'].name}")
    return 0
