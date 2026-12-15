"""Policies: employee acknowledgement + admin evidence recording (POL-01.M1 / POL-01.M2)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse

from trustkit.policies import record_acknowledgement_rows

from . import content
from .core import Portal, mask_email
from .views import list_headline, overdue_sentence, policy_page, policy_rows
from .web import Auth, portal_of, post_form, redirect, render, require

router = APIRouter()
STAFF = ("employee", "owner", "admin")


def record_ack_evidence(p: Portal, actor: int | None, only: tuple[str, str] | None = None) -> list[dict]:
    """POL-01.M2 via trustkit.policies.record_acknowledgement_rows: person_id only (HMAC with the client salt), never
    emails. Pushes every portal acknowledgement with its real version and time, including acknowledgements of versions
    that have since been superseded (they were approved when acknowledged). `only` = (policy_id, version)."""
    rows = p.db.q("SELECT u.person_id, a.policy_id, a.version, a.ts FROM policy_acks a JOIN users u ON u.id=a.user_id "
                  "ORDER BY a.ts, a.id")
    groups: dict[str, list[dict]] = {}
    current = content.policies(p)
    for r in rows:
        if r["policy_id"] not in current:
            continue                       # policy removed from the client folder: nothing to attach it to
        if only and only != (r["policy_id"], r["version"]):
            continue
        groups.setdefault(r["policy_id"], []).append(
            {"person_id": r["person_id"], "version": r["version"], "acknowledged_at": r["ts"]})
    out = []
    with p.lock:
        c = p.ctx()
        for pid, acks in sorted(groups.items()):
            out.append(record_acknowledgement_rows(c, pid, acks, now=p.now()))
        if out:
            p.commit("portal: policy acknowledgements")
    for e in out:
        p.audit(actor, "policy.ack_evidence", e["id"])
    return out


@router.get("/policies", response_class=HTMLResponse)
def list_policies(request: Request, a: Auth = Depends(require(*STAFF))):
    rows = policy_rows(request)                                       # read-only display model (views.py)
    done = sum(1 for r in rows if r["acked"])
    overdue = sum(1 for r in rows if r["state"] == "overdue")
    return render(request, "policies.html", policies=rows, open_count=len(rows) - done,
                  headline=list_headline(done, len(rows), "policy", "policies", "acknowledged"),
                  overdue_text=overdue_sentence(overdue))


@router.get("/policies/{pid}", response_class=HTMLResponse)
def view_policy(pid: str, request: Request, a: Auth = Depends(require(*STAFF))):
    p = portal_of(request)
    pol = content.policies(p).get(pid)
    if not pol or not pol["approved"]:
        raise HTTPException(404, "policy not found")
    acked = p.db.one("SELECT 1 FROM policy_acks WHERE user_id=? AND policy_id=? AND version=?",
                     (a.uid, pid, pol["version"])) is not None
    return render(request, "policy.html", forms=True, pol=pol, acked=acked, info=policy_page(request, pol))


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
        record_ack_evidence(p, a.uid, only=(pid, pol["version"]))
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
    es = record_ack_evidence(portal_of(request), a.uid)
    if not es:
        return redirect(request, "/admin/policies", flash="No acknowledgements to record yet.")
    return redirect(request, "/admin/policies",
                    flash=f"Acknowledgement evidence {', '.join(e['id'] for e in es)} recorded for POL-01.M2.")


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
