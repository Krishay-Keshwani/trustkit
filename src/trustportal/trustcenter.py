"""Public trust center + gated document access requests. Never exposes percentages, evidence, accounts or systems."""
from __future__ import annotations

import hashlib
from datetime import timedelta
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse

from . import content
from .core import EMAIL_RE, Portal
from .views import requests_page, terms_html, trust_headline
from .web import Auth, client_ip, portal_of, post_form, redirect, render, require, ensure_session

router = APIRouter()
DEFAULT_NDA = ("The documents you request contain confidential security information. By continuing you agree to use them "
               "only to assess our security posture, not to share them with third parties, and to delete them on request.")


def nda_text(p: Portal) -> str:
    f = p.dir / "trustcenter" / "nda.md"
    return f.read_text(encoding="utf-8") if f.exists() else DEFAULT_NDA


def framework_labels(p: Portal) -> list[dict]:
    c = p.ctx()
    avail = set(p.cfg.trustcenter.report_available)
    return [{"name": c.catalog.frameworks[fw].name,
             "label": "report available on request" if fw in avail else "program in progress"} for fw in c.program.frameworks]


@router.get("/", response_class=HTMLResponse)
def home(request: Request):
    p = portal_of(request)
    docs = [{"id": d["id"], "title": d["title"], "gated": d["gated"]} for d in content.trust_docs(p)]
    return render(request, "trust_home.html", frameworks=framework_labels(p), docs=docs,
                  headline=trust_headline(p.ctx().program.name, docs))


def _find_doc(p: Portal, doc_id: str) -> dict:
    d = next((x for x in content.trust_docs(p) if x["id"] == doc_id), None)
    if not d:
        raise HTTPException(404, "document not found")
    return d


def _serve(d: dict) -> FileResponse:
    root = d["path"].parent.resolve()
    f = d["path"].resolve()
    if root not in f.parents:
        raise HTTPException(404, "document not found")
    return FileResponse(f, filename=d["file"], content_disposition_type="attachment")


@router.get("/docs/{doc_id}")
def public_doc(doc_id: str, request: Request):
    p = portal_of(request)
    d = _find_doc(p, doc_id)
    if d["gated"]:
        return redirect(request, f"/request-access?doc={doc_id}")
    p.audit(None, "trust.download_public", doc_id)
    return _serve(d)


@router.get("/request-access", response_class=HTMLResponse)
def request_form(request: Request):
    p = portal_of(request)
    doc = _find_doc(p, request.query_params.get("doc", ""))
    return render(request, "trust_request.html", forms=True, doc=doc, nda_html=terms_html(nda_text(p)))


def request_field_errors(name: str, company: str, email: str, accepted: bool) -> dict[str, str]:
    """Display only: which field of the access request failed the route's own check, in words beside that field.
    The same rules as the check in request_submit; it decides nothing."""
    errs = {}
    if not 1 <= len(name) <= 100:
        errs["name"] = "Enter your name, up to 100 characters." if name else "Enter your name."
    if not 1 <= len(company) <= 100:
        errs["company"] = "Enter your company, up to 100 characters." if company else "Enter your company."
    if not EMAIL_RE.match(email.lower()):
        errs["email"] = "Enter a work email address, like name@company.com." if email else "Enter your work email address."
    if not accepted:
        errs["accept"] = "Accept the confidentiality terms to send the request."
    return errs


@router.post("/request-access")
def request_submit(request: Request, form=Depends(post_form)):
    p = portal_of(request)
    doc = _find_doc(p, str(form.get("doc", "")))
    if not p.rate_allow("access-request-ip", client_ip(request), p.cfg.limits.access_requests_per_ip):
        raise HTTPException(429, "Too many requests. Try again later.")
    name, company, email = (str(form.get(k, "")).strip() for k in ("name", "company", "email"))
    if not (1 <= len(name) <= 100 and 1 <= len(company) <= 100 and EMAIL_RE.match(email.lower())) or form.get("accept") != "on":
        return render(request, "trust_request.html", status_code=400, forms=True, doc=doc,
                      nda_html=terms_html(nda_text(p)),
                      error="Please complete every field and accept the confidentiality terms.",
                      errors=request_field_errors(name, company, email, form.get("accept") == "on"),
                      values={"name": name[:100], "company": company[:100], "email": email[:254]})
    email = email.lower()
    dup = p.db.one("SELECT id FROM access_requests WHERE email=? AND doc_id=? AND status IN ('pending','approved')", (email, doc["id"]))
    if not dup:
        rid = p.db.run("INSERT INTO access_requests(name, company, email, doc_id, nda_sha256, requested_at) VALUES (?,?,?,?,?,?)",
                       (name, company, email, doc["id"], hashlib.sha256(nda_text(p).encode()).hexdigest(), p.iso()))
        p.audit(None, "trust.request", str(rid))
    return render(request, "trust_requested.html")


# ------------------------------------------------------------------ admin
@router.get("/admin/requests", response_class=HTMLResponse)
def admin_requests(request: Request, a: Auth = Depends(require("admin"))):
    p = portal_of(request)
    return render(request, "admin_requests.html", forms=True, page=requests_page(p), default_days=p.cfg.trustcenter.default_access_days)


@router.post("/admin/requests/{rid}/approve")
def approve(rid: int, request: Request, form=Depends(post_form), a: Auth = Depends(require("admin"))):
    p = portal_of(request)
    r = p.db.one("SELECT * FROM access_requests WHERE id=?", (rid,))
    if not r or r["status"] != "pending":
        raise HTTPException(404, "no such pending request")
    try:
        days = max(1, min(int(str(form.get("days", p.cfg.trustcenter.default_access_days))), 90))
    except ValueError:
        days = p.cfg.trustcenter.default_access_days
    expires = p.iso(p.now() + timedelta(days=days))
    existing = p.user_by_email(r["email"])
    if existing is None or existing["role"] == "guest":
        p.add_user(r["email"], "guest", name=r["name"], expires_at=expires, actor=a.uid)
    p.db.run("UPDATE access_requests SET status='approved', decided_by=?, decided_at=?, expires_at=? WHERE id=?",
             (a.uid, p.iso(), expires, rid))
    p.audit(a.uid, "trust.approve", str(rid))
    p.mailer.send(r["email"], "Your document request was approved",
                  f"Your request was approved until {expires}. Sign in with this email address at "
                  f"{p.cfg.base_url or ''}/login to receive a one-time code, then download from 'My downloads'.")
    return redirect(request, "/admin/requests", flash=f"Request {rid} approved for {days} days.")


@router.post("/admin/requests/{rid}/deny")
def deny(rid: int, request: Request, form=Depends(post_form), a: Auth = Depends(require("admin"))):
    p = portal_of(request)
    if not p.db.one("SELECT 1 FROM access_requests WHERE id=? AND status='pending'", (rid,)):
        raise HTTPException(404, "no such pending request")
    p.db.run("UPDATE access_requests SET status='denied', decided_by=?, decided_at=? WHERE id=?", (a.uid, p.iso(), rid))
    p.audit(a.uid, "trust.deny", str(rid))
    return redirect(request, "/admin/requests", flash=f"Request {rid} denied.")


# ------------------------------------------------------------------ requester downloads (logged-in OTP session)
def _grants(p: Portal, a: Auth) -> set[str]:
    rows = p.db.q("SELECT doc_id FROM access_requests WHERE email=? AND status='approved' AND expires_at > ?",
                  (a.user["email"], p.iso()))
    return {r["doc_id"] for r in rows}


@router.get("/trust/downloads", response_class=HTMLResponse)
def downloads(request: Request, a: Auth = Depends(require("guest", "employee", "owner", "admin", "auditor", "vendor"))):
    p = portal_of(request)
    grants = _grants(p, a)
    docs = [d for d in content.trust_docs(p) if d["id"] in grants]
    return render(request, "trust_downloads.html", docs=docs)


@router.get("/trust/download/{doc_id}")
def download(doc_id: str, request: Request, a: Auth = Depends(require("guest", "employee", "owner", "admin", "auditor", "vendor"))):
    p = portal_of(request)
    d = _find_doc(p, doc_id)
    if doc_id not in _grants(p, a):
        p.audit(a.uid, "trust.download_denied", doc_id)
        raise HTTPException(403, "no approved access request for this document (or it has expired)")
    p.audit(a.uid, "trust.download", doc_id)
    return _serve(d)
