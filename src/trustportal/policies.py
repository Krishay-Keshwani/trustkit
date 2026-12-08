"""Policies: employee acknowledgement + admin evidence recording (POL-01.M1 / POL-01.M2)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse

from . import content
from .core import Portal, mask_email
from .web import Auth, portal_of, post_form, redirect, render, require

router = APIRouter()
STAFF = ("employee", "owner", "admin")


def record_ack_evidence(p: Portal, actor: int | None) -> dict:
    """POL-01.M2: every acknowledgement to date, by person_id (HMAC with the client salt). Never emails."""
    rows = p.db.q("SELECT u.person_id, a.policy_id, a.version, a.ts FROM policy_acks a JOIN users u ON u.id=a.user_id "
                  "ORDER BY a.ts, a.id")
    acks = [{"person_id": r["person_id"], "policy_id": r["policy_id"], "version": r["version"], "acknowledged_at": r["ts"]}
            for r in rows]
    per_map: dict[tuple[str, str], int] = {}
    for a in acks:
        k = (a["policy_id"], a["version"])
        per_map[k] = per_map.get(k, 0) + 1
    per = [{"policy_id": k[0], "version": k[1], "acknowledged": n} for k, n in sorted(per_map.items())]
    e = p.add_json_evidence({"generated_at": p.iso(), "client": p.slug, "acknowledgements": acks, "counts": per},
                            name="policy-acknowledgements.json", spec="POL-01.M2",
                            method="policy acknowledgement records from portal", note=f"{len(acks)} acknowledgements")
    p.audit(actor, "policy.ack_evidence", e["id"])
    return e


@router.get("/policies", response_class=HTMLResponse)
def list_policies(request: Request, a: Auth = Depends(require(*STAFF))):
    p = portal_of(request)
    acked = {(r["policy_id"], r["version"]) for r in p.db.q("SELECT policy_id, version FROM policy_acks WHERE user_id=?", (a.uid,))}
    pols = [{**x, "acked": (x["id"], x["version"]) in acked} for x in content.policies(p).values() if x["approved"]]
    return render(request, "policies.html", policies=pols)


@router.get("/policies/{pid}", response_class=HTMLResponse)
def view_policy(pid: str, request: Request, a: Auth = Depends(require(*STAFF))):
    p = portal_of(request)
    pol = content.policies(p).get(pid)
    if not pol or not pol["approved"]:
        raise HTTPException(404, "policy not found")
    acked = p.db.one("SELECT 1 FROM policy_acks WHERE user_id=? AND policy_id=? AND version=?",
                     (a.uid, pid, pol["version"])) is not None
    return render(request, "policy.html", forms=True, pol=pol, acked=acked)


@router.post("/policies/{pid}/ack")
def ack_policy(pid: str, request: Request, form=Depends(post_form), a: Auth = Depends(require(*STAFF))):
    p = portal_of(request)
    pol = content.policies(p).get(pid)
    if not pol or not pol["approved"]:
        raise HTTPException(404, "policy not found")
    if str(form.get("version", "")) != pol["version"]:
        return redirect(request, f"/policies/{pid}", flash="This policy changed; please read the new version.")
    with p.db.tx() as c:
        c.execute("INSERT OR IGNORE INTO policy_acks(user_id, policy_id, version, ts) VALUES (?,?,?,?)",
                  (a.uid, pid, pol["version"], p.iso()))
    p.audit(a.uid, "policy.ack", f"{pid}@{pol['version']}")
    if p.cfg.policy_ack_evidence == "each":
        record_ack_evidence(p, a.uid)
    return redirect(request, "/policies", flash=f"Acknowledged {pol['title']} v{pol['version']}.")


@router.get("/admin/policies", response_class=HTMLResponse)
def admin_policies(request: Request, a: Auth = Depends(require("admin"))):
    p = portal_of(request)
    staff = p.db.one("SELECT COUNT(*) FROM users WHERE role IN ('employee','owner','admin') AND revoked_at IS NULL")[0]
    pols = []
    for x in content.policies(p).values():
        n = p.db.one("SELECT COUNT(*) FROM policy_acks WHERE policy_id=? AND version=?", (x["id"], x["version"]))[0]
        pols.append({**x, "acks": n})
    return render(request, "admin_policies.html", forms=True, policies=pols, staff=staff)


@router.post("/admin/policies/record-acks")
def admin_record_acks(request: Request, form=Depends(post_form), a: Auth = Depends(require("admin"))):
    e = record_ack_evidence(portal_of(request), a.uid)
    return redirect(request, "/admin/policies", flash=f"Acknowledgement evidence {e['id']} recorded for POL-01.M2.")


@router.post("/admin/policies/record-set")
def admin_record_set(request: Request, form=Depends(post_form), a: Auth = Depends(require("admin"))):
    p = portal_of(request)
    items = []
    for x in content.policies(p).values():
        by = x["approved_by"]
        items.append({"id": x["id"], "title": x["title"], "version": x["version"], "owner_role": x["owner_role"],
                      "approved_at": x["approved_at"] or None,
                      "approved_by": p.person_id(by) if "@" in by else (by or None),
                      "approved": x["approved"], "file_sha256": x["sha256"]})
    e = p.add_json_evidence({"generated_at": p.iso(), "client": p.slug, "policies": items},
                            name="policy-set.json", spec="POL-01.M1", method="approved policy set from portal")
    p.audit(a.uid, "policy.set_evidence", e["id"])
    return redirect(request, "/admin/policies", flash=f"Policy set evidence {e['id']} recorded for POL-01.M1.")
