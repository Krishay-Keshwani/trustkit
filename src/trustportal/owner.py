"""Owner task inbox: controls for the user's owner roles, with manual-evidence upload."""
from __future__ import annotations

import json
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse

from trustkit.commands.core import TEXT_SUFFIXES

from .web import Auth, portal_of, post_form, redirect, render, require

router = APIRouter()
UPLOAD_SUFFIXES = TEXT_SUFFIXES | {".pdf", ".png", ".jpg", ".jpeg", ".docx", ".xlsx", ".pptx"}


def my_controls(p, a: Auth, ctx=None) -> list:
    c = ctx if ctx is not None else p.ctx()
    ctls = c.catalog.controls_for(c.program.frameworks)
    if a.role == "admin":
        return ctls
    mine = {r.lower() for r in json.loads(a.user["owner_roles"])}
    return [x for x in ctls if x.owner_role.lower() in mine]


@router.get("/owner", response_class=HTMLResponse)
def inbox(request: Request, a: Auth = Depends(require("owner", "admin"))):
    from .views import ctx_for, date_text, owner_headline, owner_rows, status_for   # views imports this module
    p = portal_of(request)
    # status and ctx are computed once per request (the masthead count for owners uses the same ones)
    rows = owner_rows(p, a, status_for(request), ctx_for(request))
    for r in rows:
        ff, le = r["first_failed"], r["last_evidence"]
        r["failing_since"] = date_text(ff) if ff and r["status"] in ("fail", "error") else ""
        r["last_text"] = date_text(le["collected_at"]) if le else ""
    order = ("fail", "error", "stale", "no-evidence", "pass")
    counts = [{"token": t, "n": n} for t in order if (n := sum(1 for r in rows if r["status"] == t))]
    mb = p.cfg.upload_max_bytes
    return render(request, "owner_inbox.html", forms=True, rows=rows, status_counts=counts, role=a.role,
                  headline=owner_headline(rows, a.role), roles=sorted({r["owner_role"] for r in rows}),
                  accept=",".join(sorted(UPLOAD_SUFFIXES)), accepted=", ".join(sorted(UPLOAD_SUFFIXES)),
                  max_size=f"{mb // 1048576} MB" if mb >= 1048576 and mb % 1048576 == 0 else f"{max(1, mb // 1024)} KB",
                  as_of=date_text(p.now(), True))


@router.post("/owner/upload")
async def upload(request: Request, form=Depends(post_form), a: Auth = Depends(require("owner", "admin"))):
    from starlette.concurrency import run_in_threadpool
    return await run_in_threadpool(_upload, request, form, a)


def _upload(request: Request, form, a: Auth):
    p = portal_of(request)
    spec_id = str(form.get("spec", ""))
    f = form.get("file")
    if not hasattr(f, "filename") or not f.filename:
        return redirect(request, "/owner", flash="Choose a file to upload.")
    owned = {s.id for ctl in my_controls(p, a) for s in ctl.evidence if s.kind == "manual"}
    if spec_id not in owned:
        raise HTTPException(403, "you do not own that evidence spec")
    name = Path(f.filename.replace("\\", "/")).name
    if Path(name).suffix.lower() not in UPLOAD_SUFFIXES:
        return redirect(request, "/owner", flash="That file type is not accepted.")
    data = f.file.read(p.cfg.upload_max_bytes + 1)
    if len(data) > p.cfg.upload_max_bytes:
        raise HTTPException(413, "file too large")
    if not data:
        return redirect(request, "/owner", flash="The file is empty.")
    text = Path(name).suffix.lower() in TEXT_SUFFIXES
    e = p.add_manual_evidence(data, name=name, spec=spec_id, text=text, method=f"uploaded {name} via portal",
                              note=str(form.get("note", ""))[:500], extra={"uploaded_by": a.user["person_id"]})
    p.audit(a.uid, "evidence.upload", e["id"])
    return redirect(request, "/owner", flash=f"Evidence {e['id']} recorded for {spec_id}.")
