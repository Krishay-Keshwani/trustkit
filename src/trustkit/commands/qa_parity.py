"""trust parity [--row N] [--json]: evaluate the parity scorecard (catalog/parity.yaml)."""
from __future__ import annotations

import json
from pathlib import Path

from ..catalog import catalog_dir
from ..parity import evaluate, load_parity, render, summary_line, to_json


def register(sub) -> None:
    p = sub.add_parser("parity", help="evaluate the parity scorecard; exit 0 only when every row is green")
    p.add_argument("--row", type=int, action="append", default=[], help="evaluate only this row (repeatable)")
    p.add_argument("--json", action="store_true")
    p.add_argument("-v", "--verbose", action="store_true", help="show every check, not just the first failure")
    p.add_argument("--file", default=None, help="alternative parity.yaml")
    p.add_argument("--root", default=None, help="repo root for commands and file globs (default: parent of catalog/)")
    p.set_defaults(func=cmd_parity)


def cmd_parity(args) -> int:
    pf = load_parity(Path(args.file) if args.file else None)
    rows = pf.rows
    if args.row:
        unknown = [n for n in args.row if n not in {r.id for r in rows}]
        if unknown:
            raise ValueError(f"no such parity row(s): {', '.join(map(str, unknown))}")
        rows = [r for r in rows if r.id in args.row]
    root = Path(args.root) if args.root else catalog_dir().parent
    results = evaluate(rows, root=root)
    if args.json:
        print(json.dumps(to_json(results), indent=2))
    else:
        print(render(results, args.verbose))
    return 0 if all(r.ok for r in results) else 1
