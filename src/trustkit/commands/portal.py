"""`trust portal ...`: serve the per-client web portal, manage portal users, export the audit log as evidence."""
from __future__ import annotations

import hashlib
import json
import os

from ..client import client_dir, load_program
from . import _util
from ._util import commit, subparsers

LOOPBACK = {"127.0.0.1", "localhost", "::1"}


def register(sub) -> None:
    pt = subparsers(sub, "portal", "per-client web portal (employees, owners, auditors, vendors, trust center)")
    sv = pt.add_parser("serve", help="run the portal for one client (local only: binds 127.0.0.1 unless --allow-remote)")
    sv.add_argument("slug")
    sv.add_argument("--host", default="127.0.0.1")
    sv.add_argument("--port", type=int, default=8800)
    sv.add_argument("--allow-remote", action="store_true",
                    help="permit a non-loopback bind (e.g. 0.0.0.0). Not used in the current local-only deployment")
    sv.set_defaults(func=cmd_serve)

    ux = pt.add_parser("user", help="manage portal users")
    us = ux.add_subparsers(dest="user_cmd", required=True)
    add = us.add_parser("add", help="add or update a user")
    add.add_argument("slug")
    add.add_argument("email")
    add.add_argument("--role", required=True, choices=["admin", "owner", "employee", "auditor", "vendor"])
    add.add_argument("--owner-roles", default="", help="comma-separated control owner roles (for owners)")
    add.add_argument("--name", default="")
    add.add_argument("--expires", default=None, help="YYYY-MM-DD (end of day UTC); recommended for auditors")
    add.set_defaults(func=cmd_user_add)
    ls = us.add_parser("list")
    ls.add_argument("slug")
    ls.set_defaults(func=cmd_user_list)
    rv = us.add_parser("revoke")
    rv.add_argument("slug")
    rv.add_argument("email")
    rv.set_defaults(func=cmd_user_revoke)

    ae = pt.add_parser("audit-export", help="write new portal audit-log rows to the evidence store (run nightly)")
    ae.add_argument("slug")
    ae.set_defaults(func=cmd_audit_export)

    th = pt.add_parser("token-hash", help="print the sha256 of the token held in an env var (for api.token_sha256)")
    th.add_argument("--env", required=True, help="NAME of the env var")
    th.set_defaults(func=cmd_token_hash)


def _portal(slug: str):
    from trustportal.core import Portal
    load_program(slug)
    return Portal(client_dir(slug), slug)


def cmd_serve(args) -> int:
    from trustportal.app import create_app
    from trustportal.config import load_config

    load_program(args.slug)
    cfg = load_config(client_dir(args.slug))
    loop = args.host in LOOPBACK
    if not loop and not args.allow_remote:
        raise ValueError(f"refusing to bind {args.host}: the portal runs local-only (127.0.0.1). "
                         "Pass --allow-remote only for a deliberate hosted deployment (see docs/deploy-portal.md)")
    if not cfg.cookie_secure and not loop:
        raise ValueError("cookie_secure: false is only allowed when binding loopback for local development")
    import uvicorn

    from trustportal.logsafe import install_on_uvicorn
    install_on_uvicorn()          # server errors are logged as type + frames: an exception message may hold personal data
    uvicorn.run(create_app(args.slug), host=args.host, port=args.port, log_level="info", proxy_headers=False,
                server_header=False)
    return 0


def cmd_user_add(args) -> int:
    p = _portal(args.slug)
    roles = [r.strip() for r in args.owner_roles.split(",") if r.strip()]
    u = p.add_user(args.email, args.role, owner_roles=roles, name=args.name, expires_at=args.expires)
    print(f"user {u['id']} saved as {u['role']}" + (f" (expires {u['expires_at']})" if u["expires_at"] else ""))
    return 0


def cmd_user_list(args) -> int:
    from trustportal.core import mask_email
    p = _portal(args.slug)
    for u in p.list_users():
        state = "revoked" if u["revoked_at"] else "expired" if not p.user_active(u) else "active"
        print(f"{u['id']:4} {mask_email(u['email']):28} {u['role']:9} {state:8} owner_roles={u['owner_roles']}"
              + (f" expires={u['expires_at']}" if u["expires_at"] else ""))
    return 0


def cmd_user_revoke(args) -> int:
    p = _portal(args.slug)
    if not p.revoke_user(args.email):
        raise ValueError("no such user")
    print("access revoked")
    return 0


def export_audit(p) -> dict | None:
    """New audit rows since the last export, as hash-chained JSONL evidence. Returns the evidence entry or None."""
    row = p.db.one("SELECT value FROM meta WHERE key='audit_export_last_id'")
    last = int(row[0]) if row else 0
    rows = p.audit_rows(after_id=last)
    if not rows:
        return None
    data = "".join(json.dumps(r, sort_keys=True) + "\n" for r in rows).encode("utf-8")
    with p.lock:
        c = p.ctx()
        e = c.store.add_bytes(data, name="portal-audit-log.jsonl", now=p.now(), meta={
            "source": "portal", "method": "audit-export", "records": len(rows), "audit_from": rows[0]["id"],
            "audit_to": rows[-1]["id"], "audit_head": rows[-1]["entry_hash"],
            "note": "append-only portal audit log; hash chain continues from the previous export"})
    p.db.run("INSERT INTO meta(key, value) VALUES ('audit_export_last_id', ?) "
             "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (str(rows[-1]["id"]),))
    return e


def cmd_audit_export(args) -> int:
    p = _portal(args.slug)
    e = export_audit(p)
    if not e:
        print("nothing new to export")
        return 0
    print(f"{e['id']} audit rows {e['audit_from']}..{e['audit_to']} ({e['records']} records)")
    commit(args, args.slug, f"portal: audit export {e['id']}")
    return 0


def cmd_token_hash(args) -> int:
    v = os.environ.get(args.env)
    if not v:
        raise ValueError(f"env var {args.env} is not set")
    print(hashlib.sha256(v.encode()).hexdigest())
    return 0
