"""Dataset and connector commands: trust dataset sync|import|list, trust connector list."""
from __future__ import annotations

import re
from pathlib import Path

from ..catalog import Catalog
from ..datasets import import_csv, latest_snapshots, read_snapshot, sync_connector
from ._util import commit, ctx, subparsers

DATASETS = ["people", "accounts", "devices", "repos", "changes", "findings", "incidents", "apps",
            "training", "bgv", "vendors_discovered"]


def register(sub) -> None:
    ds = subparsers(sub, "dataset", "normalised datasets (people, accounts, devices, ...)")
    sy = ds.add_parser("sync", help="pull every configured integration (read-only)")
    sy.add_argument("slug")
    sy.add_argument("--only", action="append", default=[])
    sy.set_defaults(func=cmd_sync)
    im = ds.add_parser("import", help="import a CSV export as a dataset snapshot")
    im.add_argument("slug")
    im.add_argument("dataset", choices=DATASETS)
    im.add_argument("file")
    im.add_argument("--map", action="append", default=[], metavar='FIELD="CSV Column"', required=True)
    im.add_argument("--source", required=True)
    im.set_defaults(func=cmd_import)
    ls = ds.add_parser("list", help="latest snapshot per dataset/source")
    ls.add_argument("slug")
    ls.set_defaults(func=cmd_list)

    cn = subparsers(sub, "connector", "connector catalog")
    cl = cn.add_parser("list")
    cl.add_argument("--verified", action="store_true")
    cl.set_defaults(func=cmd_connectors)


def cmd_sync(args) -> int:
    c = ctx(args.slug)
    if not c.program.integrations:
        print("no integrations configured in program.yaml")
        return 0
    failed = 0
    for cid, integ in c.program.integrations.items():
        if args.only and cid not in args.only:
            continue
        conn = c.catalog.connectors.get(cid)
        if conn is None:
            print(f"ERROR {cid}: no such connector (see 'trust connector list')")
            failed += 1
            continue
        try:
            for e in sync_connector(conn, integ, c.dir, c.store, c.program):
                print(f"OK    {cid}/{e['dataset']}  {e['records']} records  {e['id']}")
        except Exception as exc:
            print(f"ERROR {cid}: {exc}")
            failed += 1
    commit(args, args.slug, "dataset sync")
    return 1 if failed else 0


def cmd_import(args) -> int:
    c = ctx(args.slug)
    mapping = {}
    for item in args.map:
        if "=" not in item:
            raise ValueError(f"--map expects field=\"CSV Column\", got {item!r}")
        k, v = item.split("=", 1)
        mapping[k.strip()] = v.strip().strip('"')
    e = import_csv(c.dir, c.store, c.program, args.dataset, Path(args.file), mapping, source=args.source)
    print(f"{e['id']} {args.dataset}/{args.source}: {e['records']} rows")
    commit(args, args.slug, f"dataset import: {args.dataset}/{args.source}")
    return 0


def cmd_list(args) -> int:
    c = ctx(args.slug)
    n = 0
    for ds in DATASETS:
        for snap in latest_snapshots(c.dir, ds):
            print(f"{ds:20} {snap.parent.name:20} {snap.stem}  {len(read_snapshot(snap))} records")
            n += 1
    print(f"{n} snapshots")
    return 0


def verified_connectors(catalog: Catalog) -> set[str]:
    f = catalog.root / "connectors" / "VERIFIED.md"
    if not f.exists():
        return set()
    out = set()
    for line in f.read_text(encoding="utf-8").splitlines():
        m = re.match(r"\|\s*([a-z0-9_.-]+)\s*\|\s*\d{4}-\d{2}-\d{2}\s*\|", line)
        if m:
            out.add(m.group(1))
    return out


def cmd_connectors(args) -> int:
    cat = Catalog()
    verified = verified_connectors(cat)
    rows = sorted(cat.connectors.values(), key=lambda x: (x.category, x.id))
    cli_systems = sorted({chk.connector for chk in cat.checks.values()})
    shown = 0
    for conn in rows:
        v = conn.id in verified
        if args.verified and not v:
            continue
        print(f"{conn.id:24} {conn.category:14} {'verified' if v else 'fixture-tested':15} "
              f"{', '.join(d.name for d in conn.datasets)}")
        shown += 1
    print(f"{shown} connectors ({len(verified & set(cat.connectors))} verified); "
          f"CLI-based systems: {', '.join(cli_systems)}")
    return 0
