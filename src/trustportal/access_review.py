"""Access review campaigns, backed by trustkit.accessreview (campaign YAML in the client repo, IAM-02.M1 evidence).

The portal never revokes anything: it records decisions and lists what the client must revoke in its own systems.
Reviewer identity (portal user id) is kept in the portal audit log; the evidence carries person_id/role only.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse

from trustkit import accessreview as ar
from trustkit import datasets
from trustkit.redact import redact

from .core import Portal, mask_email
from .web import Auth, portal_of, post_form, redirect, render, require

router = APIRouter()
REVIEWERS = ("owner", "admin")


def systems_available(p: Portal) -> list[str]:
    out = set()
    for path in datasets.latest_snapshots(p.dir, "accounts"):
        for r in datasets.read_snapshot(path):
            if r.get("system") and str(r.get("status") or "").lower() != "deprovisioned":
                out.add(str(r["system"]))
    return sorted(out)


def _may_review(a: Auth, camp: ar.Campaign) -> bool:
    if a.user["role"] == "admin":
        return True
    import json
    roles = {x.strip().lower() for x in json.loads(a.user["owner_roles"] or "[]")}
    return camp.reviewer_role.strip().lower() in roles


def _load(p: Portal, cid: str, a: Auth) -> ar.Campaign:
    try:
        camp = ar.load_campaign(p.ctx(), cid)
    except (FileNotFoundError, ValueError):
        raise HTTPException(404, "campaign not found") from None
    if not _may_review(a, camp):
        raise HTTPException(403, "you are not a reviewer for this campaign")
    return camp


def _summary(camp: ar.Campaign) -> dict:
    return {"id": camp.id, "system": camp.system, "status": camp.status, "reviewer_role": camp.reviewer_role,
            "total": len(camp.items), "decided": sum(1 for i in camp.items if i.decision),
            "evidence_id": camp.evidence_id or ""}


@router.get("/admin/campaigns", response_class=HTMLResponse)
def campaigns(request: Request, a: Auth = Depends(require("admin"))):
    p = portal_of(request)
    return render(request, "campaigns.html", forms=True, systems=systems_available(p),
                  campaigns=[_summary(c) for c in reversed(ar.list_campaigns(p.ctx()))])


@router.post("/admin/campaigns")
def create_campaign(request: Request, form=Depends(post_form), a: Auth = Depends(require("admin"))):
    p = portal_of(request)
    system = str(form.get("system", ""))
    role = str(form.get("reviewer_role", "")).strip()[:80] or None
    if role and "@" in role:
        return redirect(request, "/admin/campaigns", flash="Reviewer must be a role, not an email address.")
    with p.lock:
        try:
            camp = ar.create_campaign(p.ctx(), system, role, now=p.now())
        except ValueError:
            return redirect(request, "/admin/campaigns", flash="No accounts found for that system in the latest dataset snapshot.")
        # usernames that are email addresses are masked in the campaign file (and therefore in the evidence)
        c = p.ctx()
        for i in camp.items:
            if i.username and "@" in i.username:
                i.username = mask_email(i.username)
        ar.save_campaign(c, camp)
        p.commit(f"portal: access review campaign {camp.id}")
    p.audit(a.uid, "access_review.create", camp.id)
    return redirect(request, f"/reviews/{camp.id}", flash=f"Campaign {camp.id} created with {len(camp.items)} accounts.")


@router.get("/reviews", response_class=HTMLResponse)
def my_reviews(request: Request, a: Auth = Depends(require(*REVIEWERS))):
    p = portal_of(request)
    mine = [c for c in ar.list_campaigns(p.ctx()) if _may_review(a, c)]
    return render(request, "reviews.html", campaigns=[_summary(c) for c in reversed(mine)])


@router.get("/reviews/{cid}", response_class=HTMLResponse)
def review(cid: str, request: Request, a: Auth = Depends(require(*REVIEWERS))):
    p = portal_of(request)
    camp = _load(p, cid, a)
    items = [{**i.model_dump(), "own": bool(i.person_id) and i.person_id == a.user["person_id"]} for i in camp.items]
    revoke = [i for i in items if i["decision"] == "revoke"] if camp.status == "completed" else []
    return render(request, "review.html", forms=True, camp=_summary(camp), items=items, revoke=revoke,
                  all_decided=not ar.undecided(camp))


@router.post("/reviews/{cid}/save")
def save_decisions(cid: str, request: Request, form=Depends(post_form), a: Auth = Depends(require(*REVIEWERS))):
    p = portal_of(request)
    camp = _load(p, cid, a)
    if camp.status != "open":
        raise HTTPException(409, "campaign is closed")
    n = 0
    with p.lock:
        c = p.ctx()
        for i in camp.items:
            d = str(form.get(f"d_{i.n}", ""))
            if d not in ("keep", "revoke") or (i.person_id and i.person_id == a.user["person_id"]):
                continue                                  # nobody reviews their own access
            note = redact(str(form.get(f"n_{i.n}", ""))[:500], mask_emails=True)
            ar.decide(c, cid, i.n, d, note, now=p.now())
            n += 1
        if n:
            p.commit(f"portal: access review {cid} decisions")
    p.audit(a.uid, "access_review.decide", f"{cid}:{n}")
    return redirect(request, f"/reviews/{cid}", flash=f"Saved {n} decisions.")


@router.post("/reviews/{cid}/complete")
def complete(cid: str, request: Request, form=Depends(post_form), a: Auth = Depends(require(*REVIEWERS))):
    p = portal_of(request)
    camp = _load(p, cid, a)
    if camp.status != "open":
        raise HTTPException(409, "campaign already completed")
    left = ar.undecided(camp)
    if left:
        return redirect(request, f"/reviews/{cid}", flash=f"{len(left)} accounts still need a decision.")
    with p.lock:
        done, revoke = ar.complete(p.ctx(), cid, by=f"portal-user-{a.uid} ({a.user['role']})", now=p.now())
        p.commit(f"portal: access review {cid} completed")
    p.audit(a.uid, "access_review.complete", f"{cid}:{done.evidence_id}")
    return redirect(request, f"/reviews/{cid}",
                    flash=f"Review completed; evidence {done.evidence_id} recorded for IAM-02.M1. {len(revoke)} to revoke.")
