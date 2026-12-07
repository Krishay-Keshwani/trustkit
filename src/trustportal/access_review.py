"""Access review campaigns. The portal never revokes anything: it records decisions and lists what the client must revoke."""
from __future__ import annotations

import json
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse

from trustkit import datasets
from trustkit.redact import redact

from .core import Portal, mask_email
from .web import Auth, portal_of, post_form, redirect, render, require

router = APIRouter()
REVIEWERS = ("owner", "admin")


def _accounts(p: Portal) -> list[tuple[str, dict]]:
    """(snapshot relative path, row) for the latest accounts snapshot of every source."""
    out = []
    for path in datasets.latest_snapshots(p.dir, "accounts"):
        rel = Path(path).relative_to(p.dir).as_posix()
        for r in datasets.read_snapshot(path):
            r.setdefault("system", Path(path).parent.name)
            out.append((rel, r))
    return out


def systems_available(p: Portal) -> list[str]:
    return sorted({r["system"] for _, r in _accounts(p) if r.get("system")})


def _public_account(username: str) -> str:
    return mask_email(username) if "@" in username else username


def complete_campaign(p: Portal, cid: int, actor: int) -> dict:
    camp = p.db.one("SELECT * FROM campaigns WHERE id=?", (cid,))
    items = p.db.q("SELECT * FROM campaign_items WHERE campaign_id=? ORDER BY id", (cid,))
    decisions = [{"person_id": i["person_id"], "account": _public_account(i["username"]), "status": i["account_status"],
                  "is_admin": None if i["is_admin"] is None else bool(i["is_admin"]), "decision": i["decision"],
                  "note": redact(i["note"], mask_emails=True), "reviewer_user_id": i["decided_by"],
                  "decided_at": i["decided_at"]} for i in items]
    reviewers = sorted({i["decided_by"] for i in items if i["decided_by"]})
    now = p.iso()
    doc = {"campaign_id": cid, "system": camp["system"], "source_snapshot": camp["source_snapshot"],
           "created_at": camp["created_at"], "completed_at": now, "reviewer_user_ids": reviewers,
           "accounts_reviewed": len(decisions), "decisions": decisions,
           "revoke_list": [{"person_id": d["person_id"], "account": d["account"]} for d in decisions if d["decision"] == "revoke"],
           "note": "The portal does not change any system. The client must apply the revocations in the listed system."}
    e = p.add_json_evidence(doc, name=f"access-review-{camp['system']}-{cid}.json", spec="IAM-02.M1",
                            method=f"access review campaign {cid} for {camp['system']}",
                            note=f"{len(doc['revoke_list'])} revocations requested")
    p.db.run("UPDATE campaigns SET status='completed', completed_at=?, evidence_id=? WHERE id=?", (now, e["id"], cid))
    p.audit(actor, "access_review.complete", f"{cid}:{e['id']}")
    return e


@router.get("/admin/campaigns", response_class=HTMLResponse)
def campaigns(request: Request, a: Auth = Depends(require("admin"))):
    p = portal_of(request)
    rows = p.db.q("SELECT c.*, (SELECT COUNT(*) FROM campaign_items i WHERE i.campaign_id=c.id) AS total, "
                  "(SELECT COUNT(*) FROM campaign_items i WHERE i.campaign_id=c.id AND i.decision IS NOT NULL) AS decided "
                  "FROM campaigns c ORDER BY c.id DESC")
    return render(request, "campaigns.html", forms=True, campaigns=[dict(r) for r in rows], systems=systems_available(p))


@router.post("/admin/campaigns")
def create_campaign(request: Request, form=Depends(post_form), a: Auth = Depends(require("admin"))):
    p = portal_of(request)
    system = str(form.get("system", ""))
    rel_rows = [(rel, r) for rel, r in _accounts(p) if r.get("system") == system and r.get("status") != "deprovisioned"]
    if not rel_rows:
        return redirect(request, "/admin/campaigns", flash="No accounts found for that system in the latest dataset snapshot.")
    with p.db.tx() as c:
        cid = c.execute("INSERT INTO campaigns(system, source_snapshot, created_by, created_at) VALUES (?,?,?,?)",
                        (system, rel_rows[0][0], a.uid, p.iso())).lastrowid
        for _, r in rel_rows:
            c.execute("INSERT INTO campaign_items(campaign_id, person_id, username, account_status, is_admin, mfa, last_login) "
                      "VALUES (?,?,?,?,?,?,?)",
                      (cid, str(r.get("person_id") or ""), str(r.get("username") or ""), str(r.get("status") or ""),
                       None if r.get("is_admin") is None else int(bool(r["is_admin"])),
                       None if r.get("mfa") is None else int(bool(r["mfa"])), r.get("last_login")))
    p.audit(a.uid, "access_review.create", str(cid))
    return redirect(request, f"/reviews/{cid}", flash=f"Campaign {cid} created with {len(rel_rows)} accounts.")


@router.get("/reviews", response_class=HTMLResponse)
def my_reviews(request: Request, a: Auth = Depends(require(*REVIEWERS))):
    p = portal_of(request)
    rows = p.db.q("SELECT c.*, (SELECT COUNT(*) FROM campaign_items i WHERE i.campaign_id=c.id) AS total, "
                  "(SELECT COUNT(*) FROM campaign_items i WHERE i.campaign_id=c.id AND i.decision IS NOT NULL) AS decided "
                  "FROM campaigns c ORDER BY c.id DESC")
    return render(request, "reviews.html", campaigns=[dict(r) for r in rows])


def _campaign(p: Portal, cid: int):
    camp = p.db.one("SELECT * FROM campaigns WHERE id=?", (cid,))
    if not camp:
        raise HTTPException(404, "campaign not found")
    return camp


@router.get("/reviews/{cid}", response_class=HTMLResponse)
def review(cid: int, request: Request, a: Auth = Depends(require(*REVIEWERS))):
    p = portal_of(request)
    camp = _campaign(p, cid)
    items = [dict(i) for i in p.db.q("SELECT * FROM campaign_items WHERE campaign_id=? ORDER BY id", (cid,))]
    for i in items:
        i["own"] = i["person_id"] == a.user["person_id"]
    revoke = [i for i in items if i["decision"] == "revoke"] if camp["status"] == "completed" else []
    return render(request, "review.html", forms=True, camp=dict(camp), items=items, revoke=revoke,
                  all_decided=all(i["decision"] for i in items))


@router.post("/reviews/{cid}/save")
def save_decisions(cid: int, request: Request, form=Depends(post_form), a: Auth = Depends(require(*REVIEWERS))):
    p = portal_of(request)
    camp = _campaign(p, cid)
    if camp["status"] != "open":
        raise HTTPException(409, "campaign is closed")
    n = 0
    with p.db.tx() as c:
        for i in c.execute("SELECT id, person_id FROM campaign_items WHERE campaign_id=?", (cid,)).fetchall():
            d = str(form.get(f"d_{i['id']}", ""))
            if d not in ("keep", "revoke") or i["person_id"] == a.user["person_id"]:   # nobody reviews their own access
                continue
            c.execute("UPDATE campaign_items SET decision=?, note=?, decided_by=?, decided_at=? WHERE id=?",
                      (d, str(form.get(f"n_{i['id']}", ""))[:500], a.uid, p.iso(), i["id"]))
            n += 1
    p.audit(a.uid, "access_review.decide", f"{cid}:{n}")
    return redirect(request, f"/reviews/{cid}", flash=f"Saved {n} decisions.")


@router.post("/reviews/{cid}/complete")
def complete(cid: int, request: Request, form=Depends(post_form), a: Auth = Depends(require(*REVIEWERS))):
    p = portal_of(request)
    camp = _campaign(p, cid)
    if camp["status"] != "open":
        raise HTTPException(409, "campaign already completed")
    left = p.db.one("SELECT COUNT(*) FROM campaign_items WHERE campaign_id=? AND decision IS NULL", (cid,))[0]
    if left:
        return redirect(request, f"/reviews/{cid}", flash=f"{left} accounts still need a decision.")
    e = complete_campaign(p, cid, a.uid)
    return redirect(request, f"/reviews/{cid}", flash=f"Review completed; evidence {e['id']} recorded for IAM-02.M1.")
