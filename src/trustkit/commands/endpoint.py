"""Endpoint commands: trust endpoint ingest <slug> <file.json>..."""
from __future__ import annotations

from pathlib import Path

from ..datasets import latest_snapshots, read_snapshot, write_snapshot
from ..endpoint import SOURCE, decode_payload, merge_devices, parse_payload, validate_records
from ._util import commit, ctx, subparsers


def register(sub) -> None:
    ep = subparsers(sub, "endpoint", "endpoint-agent posture reports")
    ing = ep.add_parser("ingest", help="validate agent JSON files and write the merged devices snapshot")
    ing.add_argument("slug")
    ing.add_argument("files", nargs="+", metavar="file.json")
    ing.set_defaults(func=cmd_ingest)


def previous_rows(client_dir: Path) -> list[dict]:
    for snap in latest_snapshots(client_dir, "devices"):
        if snap.parent.name == SOURCE:
            return read_snapshot(snap)
    return []


def cmd_ingest(args) -> int:
    c = ctx(args.slug)
    incoming: list[dict] = []
    errors: list[str] = []
    for f in args.files:
        path = Path(f)
        if not path.is_file():
            raise FileNotFoundError(f"no such file: {path}")
        try:
            items = parse_payload(decode_payload(path.read_bytes()))
        except (ValueError, UnicodeDecodeError) as exc:
            errors.append(f"{path.name}: {exc}")
            continue
        good, errs = validate_records(items, origin=path.name)
        incoming += [r.row() for r in good]
        errors += errs
    for e in errors:
        print(f"INVALID {e}")
    if not incoming:
        print("no valid device records; nothing written")
        return 1
    prev = previous_rows(c.dir)
    rows = merge_devices(prev, incoming)
    e = write_snapshot(c.dir, c.store, c.program, "devices", SOURCE, rows,
                       method=f"endpoint-agent ingest of {len(args.files)} file(s): "
                              f"{len(incoming)} valid record(s), merged with {len(prev)} previous")
    print(f"{e['id']} devices/{SOURCE}: {len(rows)} devices ({len(incoming)} ingested, {len(errors)} invalid)")
    commit(args, args.slug, f"endpoint ingest: {len(rows)} devices")
    return 1 if errors else 0
