"""Admin dashboard, user management, audit-log view."""
from __future__ import annotations

import json
import subprocess
from collections import Counter, defaultdict
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse

from trustkit.status import compute

from .core import mask_email
from .db import ROLES
from .web import Auth, portal_of, post_form, redirect, render, require

router = APIRouter()
NOT_OK = ("fail", "error", "stale", "no-evidence")


def readiness_trend(client_dir: Path, limit: int = 30) -> list[dict]:
    """Readiness over time from the git history of status/latest.json (empty when there is no history)."""
    d = Path(client_dir)
    if not (d / ".git").exists():
        return []
    try:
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
    except (OSError, ValueError, subprocess.SubprocessError):
        return []


def _svg_lines(points: list[dict], w: int = 560, h: int = 140) -> list[dict]:
    fws = sorted({fw for p in points for fw in p["readiness"]})
    out = []
    n = max(len(points) - 1, 1)
    for fw in fws:
        pts = [f"{round(i * w / n, 1)},{round(h - (p['readiness'].get(fw, 0) * h / 100), 1)}"
               for i, p in enumerate(points) if fw in p["readiness"]]
        out.append({"fw": fw, "points": " ".join(pts)})
    return out


@router.get("/admin", response_class=HTMLResponse)
def dashboard(request: Request, a: Auth = Depends(require("admin"))):
    p = portal_of(request)
    c = p.ctx()
    st = compute(c.catalog, c.program, c.store.entries(), now=p.now())
    problems, workload = [], defaultdict(Counter)
    for cid, ctl in sorted(st["controls"].items()):
        if ctl["status"] in NOT_OK:
            cat = c.catalog.controls[cid]
            problems.append({"id": cid, "title": cat.title, "status": ctl["status"], "owner_role": cat.owner_role,
                             "specs": {k: v["status"] for k, v in ctl["specs"].items() if v["status"] in NOT_OK}})
            workload[cat.owner_role][ctl["status"]] += 1
    fws = [{"id": fw, "name": c.catalog.frameworks[fw].name, "readiness": f["readiness"],
            "counts": dict(Counter(r["status"] for r in f["requirements"].values()))}
           for fw, f in st["frameworks"].items()]
    trend = readiness_trend(c.dir)
    p.audit(a.uid, "admin.view_dashboard", "")
    return render(request, "admin_dashboard.html", frameworks=fws, problems=problems,
                  workload={k: dict(v) for k, v in sorted(workload.items())}, trend=trend, lines=_svg_lines(trend),
                  generated_at=st["generated_at"])


@router.get("/admin/users", response_class=HTMLResponse)
def users_page(request: Request, a: Auth = Depends(require("admin"))):
    p = portal_of(request)
    users = [{**u, "owner_roles": json.loads(u["owner_roles"]), "active": p.user_active(u)} for u in p.list_users()]
    c = p.ctx()
    owner_roles = sorted({x.owner_role for x in c.catalog.controls_for(c.program.frameworks)})
    return render(request, "admin_users.html", forms=True, users=users, roles=ROLES, owner_roles=owner_roles)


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
    p = portal_of(request)
    rows = p.audit_rows()[-300:][::-1]
    return render(request, "admin_audit.html", rows=rows, chain_ok=not p.audit_verify())
