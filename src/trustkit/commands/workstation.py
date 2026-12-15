"""`trust workstation snapshot|backup|check-dest`: make this machine reproducible without client data reaching git or
the cloud. See trustkit.workstation and docs/workstation-setup.md."""
from __future__ import annotations

import os
import shutil
from collections.abc import Mapping
from pathlib import Path

from ..client import trust_home
from ..workstation import SensitiveContent, backup, check_destination, hermes_home, snapshot

REPO = Path(__file__).resolve().parents[3]


def find_age(env: Mapping[str, str] | None = None) -> str:
    """age binary: $TRUST_AGE_BIN, then PATH, then winget's package folder (winget does not always add a PATH link)."""
    e: Mapping[str, str] = os.environ if env is None else env
    if e.get("TRUST_AGE_BIN"):
        return e["TRUST_AGE_BIN"]
    found = shutil.which("age")
    if found:
        return found
    local = e.get("LOCALAPPDATA")
    if local:
        hits = sorted(Path(local, "Microsoft", "WinGet", "Packages").glob("FiloSottile.age_*/age/age.exe"))
        if hits:
            return str(hits[-1])
    return "age"


def register(sub) -> None:
    p = sub.add_parser("workstation", help="reproducible setup: snapshot Hermes config into the repo; encrypted local backup")
    ws = p.add_subparsers(dest="ws_cmd", required=True)
    s = ws.add_parser("snapshot", help="copy the grc profile's non-sensitive config + skills manifest into hermes/")
    s.add_argument("--profile", default="grc")
    s.add_argument("--repo", default=str(REPO), help="platform repo root (default: this checkout)")
    s.set_defaults(func=cmd_snapshot)
    b = ws.add_parser("backup", help="encrypted (age) backup of all client repos + Hermes profile to LOCAL storage")
    b.add_argument("--dest", required=True, help="local folder, e.g. an external drive (never cloud-synced, never a repo)")
    b.add_argument("--recipient", default=os.environ.get("TRUST_BACKUP_AGE_RECIPIENT", ""),
                   help="age PUBLIC key (age1...); default $TRUST_BACKUP_AGE_RECIPIENT")
    b.add_argument("--profile", default="grc")
    b.add_argument("--age", default=find_age())
    b.set_defaults(func=cmd_backup)
    c = ws.add_parser("check-dest", help="say whether a folder is acceptable for client-data backups")
    c.add_argument("dest")
    c.set_defaults(func=cmd_check_dest)


def cmd_snapshot(args) -> int:
    try:
        r = snapshot(hermes_home(), Path(args.repo), args.profile)
    except SensitiveContent as exc:
        print(f"REFUSED: possible client data or secrets, nothing written: {exc}")
        return 1
    except FileNotFoundError as exc:
        print(exc)
        return 2
    hub = sum(len(v["hub"]) for v in r["manifest"]["profiles"].values())
    print(f"hermes/{r['profile']}/: {len(r['files'])} files; skills manifest: {hub} hub installs, "
          f"{len(r['manifest']['manual_copies'])} manual copies")
    return 0


def cmd_check_dest(args) -> int:
    probs = check_destination(Path(args.dest))
    for p in probs:
        print(f"NO   {p}")
    if not probs:
        print(f"OK   {args.dest} is local storage outside any git repo")
    return 1 if probs else 0


def cmd_backup(args) -> int:
    if not shutil.which(args.age) and not Path(args.age).exists():
        print("age is not installed (https://age-encryption.org). On Windows: winget install FiloSottile.age")
        return 2
    try:
        r = backup(Path(args.dest), args.recipient, trust_home=trust_home(), home=hermes_home(), profile=args.profile,
                   age_bin=args.age)
    except ValueError as exc:
        print(f"REFUSED: {exc}")
        return 1
    print(f"backup written: {r['archive']} ({r['bytes']:,} bytes; {len(r['clients'])} client repos; {r['files']} files)")
    print("Restore: age -d -i <private key> <archive> | tar -x ; then `trust evidence verify <slug>` for each client.")
    return 0
