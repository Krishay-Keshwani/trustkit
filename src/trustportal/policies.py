"""Policies: employee acknowledgement + admin evidence recording (POL-01.M1 / POL-01.M2)."""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse

from trustkit.policies import record_acknowledgement_rows

from . import content
from .core import Portal, mask_email
from .views import approvals_page, list_headline, overdue_sentence, policy_page, policy_rows
from .web import Auth, portal_of, post_form, redirect, render, require

router = APIRouter()
log = logging.getLogger("trustportal.policies")
STAFF = ("employee", "owner", "admin")


def record_ack_evidence(p: Portal, actor: int | None, only: tuple[str, str] | None = None) -> list[dict]:
    """POL-01.M2 via trustkit.policies.record_acknowledgement_rows: person_id only (HMAC with the client salt), never
    emails. Pushes every portal acknowledgement with its real version and time, including acknowledgements of versions
    that have since been superseded (they were approved when acknowledged). `only` = (policy_id, version)."""
    return record_ack_evidence_report(p, actor, only)[0]


def record_ack_evidence_report(p: Portal, actor: int | None,
                               only: tuple[str, str] | None = None) -> tuple[list[dict], list[str]]:
    """As record_ack_evidence, plus the policy ids skipped because trustkit refused their rows (e.g. a policy rolled
    back below an acknowledged version, or no longer approved). One such policy must not block every other policy's
    evidence, nor turn the button into a permanent 500; it is logged (policy id and trustkit's reason, which names
    versions only, never people) and reported to the admin."""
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
    out, skipped = [], []
    with p.lock:
        c = p.ctx()
        for pid, acks in sorted(groups.items()):
            try:
                out.append(record_acknowledgement_rows(c, pid, acks, now=p.now()))
            except ValueError as e:
                log.warning("policy acknowledgements: skipped %s: %s", pid, e)
                skipped.append(pid)
        if out:
            p.commit("portal: policy acknowledgements")
    for e in out:
        p.audit(actor, "policy.ack_evidence", e["id"])
    return out, skipped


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
    return render(request, "admin_policies.html", forms=True, page=approvals_page(portal_of(request)))


@router.post("/admin/policies/record-acks")
def admin_record_acks(request: Request, form=Depends(post_form), a: Auth = Depends(require("admin"))):
    es, skipped = record_ack_evidence_report(portal_of(request), a.uid)
    note = (f" Skipped {', '.join(skipped)}: an acknowledged version is newer than the policy's current version, or "
            "the current version is not approved." if skipped else "")
    if not es:
        return redirect(request, "/admin/policies", flash=note.strip() or "No acknowledgements to record yet.")
    return redirect(request, "/admin/policies",
                    flash=f"Acknowledgement evidence {', '.join(e['id'] for e in es)} recorded for POL-01.M2.{note}")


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
