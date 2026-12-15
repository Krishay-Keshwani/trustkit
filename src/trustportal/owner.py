"""Owner task inbox: controls for the user's owner roles, with manual-evidence upload."""
from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse

from trustkit.commands.core import TEXT_SUFFIXES

from .views import UPLOAD_SUFFIXES, ctx_for, my_controls, owner_page, status_for
from .web import Auth, portal_of, post_form, redirect, render, require

router = APIRouter()
__all__ = ["router", "my_controls", "UPLOAD_SUFFIXES"]      # my_controls lives in views; kept here for existing importers


@router.get("/owner", response_class=HTMLResponse)
def inbox(request: Request, a: Auth = Depends(require("owner", "admin"))):
    p = portal_of(request)
    # status and ctx are computed once per request (the masthead count for owners uses the same ones); the display
    # data is built by views.owner_page
    page = owner_page(p, a, status_for(request), ctx_for(request))
    return render(request, "owner_inbox.html", forms=True, role=a.role, **page)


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
