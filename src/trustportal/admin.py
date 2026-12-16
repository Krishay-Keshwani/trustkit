"""Admin dashboard, user management, audit-log view."""
from __future__ import annotations

import json
import logging
import subprocess
import threading
from collections import Counter, defaultdict
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse

from .core import mask_email
from .db import ROLES
from .views import (audit_view, ctx_for, damaged_manifest_line, entries_for, people_page, readiness_brief, status_for,
                    unreadable_brief)
from .web import Auth, portal_of, post_form, redirect, render, require

router = APIRouter()
log = logging.getLogger("trustportal.admin")
NOT_OK = ("fail", "error", "stale", "no-evidence")


_TREND_CACHE: dict[tuple[str, int], tuple[str, list[dict]]] = {}      # (client dir, limit) -> (HEAD commit id, points)
_TREND_CACHE_MAX = 16
_TREND_LOCK = threading.Lock()


def readiness_trend(client_dir: Path, limit: int = 30) -> list[dict]:
    """Readiness over time from the git history of status/latest.json (empty when there is no history): the last
    `limit` commits that touched it, oldest first, however old they are (callers apply any date window). The history of
    a path only changes with a new commit, so the result is kept per client repository and `limit` and reused while
    HEAD is the same commit: one `git rev-parse` instead of one `git log` and up to `limit` `git show` calls."""
    d = Path(client_dir)
    if not (d / ".git").exists():
        return []
    try:
        head = subprocess.run(["git", "-C", str(d), "rev-parse", "HEAD"], capture_output=True, text=True, timeout=20)
        head_id = head.stdout.strip() if head.returncode == 0 else ""
        if not head_id:                                  # no commits yet: no history
            return []
        key = (str(d), limit)
        with _TREND_LOCK:                                # views run in a thread pool: read, evict and insert under it
            hit = _TREND_CACHE.get(key)
            if hit and hit[0] == head_id:
                return [dict(pt) for pt in hit[1]]
        points = _read_trend(d, limit)                   # a failed read raises and is not cached; git runs outside the lock
        with _TREND_LOCK:
            _TREND_CACHE.pop(key, None)
            for stale in list(_TREND_CACHE)[:max(0, len(_TREND_CACHE) - _TREND_CACHE_MAX + 1)]:     # oldest first
                _TREND_CACHE.pop(stale, None)
            _TREND_CACHE[key] = (head_id, points)
        return [dict(pt) for pt in points]
    except (OSError, ValueError, subprocess.SubprocessError):
        return []


def _read_trend(d: Path, limit: int) -> list[dict]:
    """The uncached read: one `git log`, then one `git show` per commit found (ValueError on a damaged snapshot)."""
    log = subprocess.run(["git", "-C", str(d), "log", f"-n{limit}", "--format=%H", "--", "status/latest.json"],
                         capture_output=True, text=True, timeout=20)
    points, seen = [], set()
    for h in reversed(log.stdout.split()):
        show = subprocess.run(["git", "-C", str(d), "show", f"{h}:status/latest.json"],
                              capture_output=True, text=True, timeout=20)
        if show.returncode != 0:
            continue
        st = json.loads(show.stdout)
        at = st.get("generated_at", h[:8])
        if at in seen:
            continue
        seen.add(at)
        points.append({"at": at, "readiness": {fw: f["readiness"] for fw, f in st.get("frameworks", {}).items()}})
    return points


@router.get("/admin", response_class=HTMLResponse)
def dashboard(request: Request, a: Auth = Depends(require("admin"))):
    p = portal_of(request)
    c = ctx_for(request)                     # one ctx and one compute() per request, shared with the masthead counts
    workload = defaultdict(Counter)
    line = damaged_manifest_line(c.store)    # a line that is not JSON, not an object, or lacks an entry's keys
    st = entries = None
    if line is None:
        try:
            entries = entries_for(request)   # the manifest is parsed once per request
            st = status_for(request)
        except (ValueError, AttributeError, KeyError, TypeError):
            # damaged in a way the line check does not name: same page, no line number. Logged with its traceback so a
            # code bug cannot pass for a damaged store; the traceback may quote a malformed timestamp, never evidence
            # contents or emails.
            log.warning("admin dashboard: evidence store unreadable", exc_info=True)
            st = None
    if st is None:                           # say so (status code and audit entry as for any view)
        brief = unreadable_brief(p, c, line)
    else:
        for cid, ctl in sorted(st["controls"].items()):
            if ctl["status"] in NOT_OK:
                workload[c.catalog.controls[cid].owner_role][ctl["status"]] += 1
        brief = readiness_brief(p, st, c, readiness_trend(c.dir), entries)
    p.audit(a.uid, "admin.view_dashboard", "")
    return render(request, "admin_dashboard.html", brief=brief,
                  workload={k: dict(v) for k, v in sorted(workload.items())})


@router.get("/admin/users", response_class=HTMLResponse)
def users_page(request: Request, a: Auth = Depends(require("admin"))):
    p = portal_of(request)
    c = ctx_for(request)
    owner_roles = sorted({x.owner_role for x in c.catalog.controls_for(c.program.frameworks)})
    return render(request, "admin_users.html", forms=True, people=people_page(p, a.uid), roles=ROLES, owner_roles=owner_roles)


@router.post("/admin/users")
def users_add(request: Request, form=Depends(post_form), a: Auth = Depends(require("admin"))):
    p = portal_of(request)
    role = str(form.get("role", ""))
    if role not in ROLES or role == "guest":
        raise HTTPException(422, "invalid role")
    try:
        u = p.add_user(str(form.get("email", "")), role, name=str(form.get("name", ""))[:100],
                       owner_roles=[x.strip() for x in str(form.get("owner_roles", "")).split(",") if x.strip()],
                       expires_at=str(form.get("expires", "")) or None, actor=a.uid)
    except ValueError as exc:
        return redirect(request, "/admin/users", flash=f"Could not add user: {exc}")
    if role == "auditor":
        p.mailer.send(u["email"], "You have been invited as an auditor",
                      f"You have read-only auditor access for {p.ctx().program.name}. Sign in with your email at "
                      f"{p.cfg.base_url or ''}/login to receive a one-time code.")
    return redirect(request, "/admin/users", flash=f"User {mask_email(u['email'])} saved as {role}.")


@router.post("/admin/users/{uid}/revoke")
def users_revoke(uid: int, request: Request, form=Depends(post_form), a: Auth = Depends(require("admin"))):
    p = portal_of(request)
    if uid == a.uid:
        return redirect(request, "/admin/users", flash="You cannot revoke yourself.")
    if not p.revoke_user_id(uid, actor=a.uid):
        raise HTTPException(404, "no such user")
    return redirect(request, "/admin/users", flash="Access revoked.")


@router.get("/admin/audit", response_class=HTMLResponse)
def audit_page(request: Request, a: Auth = Depends(require("admin"))):
    return render(request, "admin_audit.html", audit=audit_view(portal_of(request)))
