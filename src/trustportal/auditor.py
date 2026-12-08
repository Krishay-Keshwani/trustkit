"""Auditor workspace: framework matrices, evidence metadata and downloads. Every view/download is audit-logged."""
from __future__ import annotations

import hashlib
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse

from trustkit import audits as audits_mod
from trustkit.export import build_export
from trustkit.reports import framework_matrix_md
from trustkit.status import compute

from .core import Portal
from .web import Auth, md_html, portal_of, render, require

router = APIRouter()
NEVER = {"_identities.jsonl", ".salt"}          # identity map and HMAC salt: never visible to auditors


def _forbidden_hashes(p: Portal) -> set[str]:
    out = set()
    for f in (p.dir / "datasets" / "_identities.jsonl", p.dir / "datasets" / ".salt"):
        if f.exists():
            out.add(hashlib.sha256(f.read_bytes()).hexdigest())
    return out


def visible_entries(p: Portal) -> list[dict]:
    bad = _forbidden_hashes(p)
    out = []
    for e in p.ctx().store.entries():
        names = {Path(str(e.get("path", ""))).name, Path(str(e.get("snapshot", ""))).name}
        if names & NEVER or any("_identities" in str(e.get(k, "")) or ".salt" in str(e.get(k, "")) for k in ("path", "snapshot", "name")):
            continue
        if e.get("sha256") in bad:
            continue
        out.append(e)
    return out


@router.get("/auditor", response_class=HTMLResponse)
def home(request: Request, a: Auth = Depends(require("auditor"))):
    p = portal_of(request)
    c = p.ctx()
    p.audit(a.uid, "auditor.view_home", "")
    return render(request, "auditor_home.html", frameworks=[(fw, c.catalog.frameworks[fw].name) for fw in c.program.frameworks],
                  expires=a.user["expires_at"])


@router.get("/auditor/framework/{fw}", response_class=HTMLResponse)
def matrix(fw: str, request: Request, a: Auth = Depends(require("auditor"))):
    p = portal_of(request)
    c = p.ctx()
    if fw not in c.program.frameworks:
        raise HTTPException(404, "framework not in scope")
    st = compute(c.catalog, c.program, c.store.entries(), now=p.now())
    p.audit(a.uid, "auditor.view_matrix", fw)
    return render(request, "auditor_matrix.html", fw=fw, html=md_html(framework_matrix_md(c.catalog, c.program, st, fw, c.store.head())))


@router.get("/auditor/evidence", response_class=HTMLResponse)
def evidence_list(request: Request, a: Auth = Depends(require("auditor"))):
    p = portal_of(request)
    rows = [{"id": e["id"], "collected_at": e["collected_at"], "ref": e.get("spec") or e.get("check") or e.get("dataset", ""),
             "source": e.get("source", ""), "sha256": e["sha256"], "method": e.get("method", ""), "result": e.get("result", "")}
            for e in visible_entries(p)]
    p.audit(a.uid, "auditor.view_evidence_list", str(len(rows)))
    return render(request, "auditor_evidence.html", rows=rows)


@router.get("/auditor/evidence/{eid}/download")
def download(eid: str, request: Request, a: Auth = Depends(require("auditor"))):
    p = portal_of(request)
    entry = next((e for e in visible_entries(p) if e["id"] == eid), None)     # lookup by id only, never by client-supplied path
    if not entry:
        raise HTTPException(404, "evidence not found")
    root = (p.dir / "evidence").resolve()
    path = (root / entry["path"]).resolve()
    if root not in path.parents or not path.is_file():
        raise HTTPException(404, "evidence not found")
    p.audit(a.uid, "auditor.download", eid)
    return FileResponse(path, filename=Path(entry["path"]).name.split("_", 2)[-1] or eid, media_type="application/octet-stream",
                        content_disposition_type="attachment")


@router.get("/auditor/audits", response_class=HTMLResponse)
def audit_requests(request: Request, a: Auth = Depends(require("auditor"))):
    """Read-only view of audit engagements and their PBC (provided-by-client) requests (trustkit.audits)."""
    p = portal_of(request)
    c = p.ctx()
    today = p.now().date()
    items = [{"audit": x, "rows": audits_mod.pbc_rows(x, today)} for x in audits_mod.list_audits(c)]
    p.audit(a.uid, "auditor.view_audits", str(len(items)))
    return render(request, "auditor_audits.html", items=items)


@router.get("/auditor/framework/{fw}/export")
def export_pack(fw: str, request: Request, a: Auth = Depends(require("auditor"))):
    """Evidence pack for one framework (trustkit.export: emails masked, no identity map, no salt)."""
    p = portal_of(request)
    if fw not in p.ctx().program.frameworks:
        raise HTTPException(404, "framework not in scope")
    with p.lock:
        res = build_export(p.ctx(), fw, reidentify=False, now=p.now())
    p.audit(a.uid, "auditor.export", f"{fw}:{len(res['evidence'])}")
    return FileResponse(res["path"], filename=Path(res["path"]).name, media_type="application/zip",
                        content_disposition_type="attachment")
