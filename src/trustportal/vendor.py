"""Vendor questionnaires: admin invites a vendor contact; answers are saved; submit -> VEN-01.M1 evidence."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse

from trustkit.redact import redact

from . import content
from .core import Portal
from .web import Auth, portal_of, post_form, redirect, render, require

router = APIRouter()
MAX_TEXT = 4000


def _invite(p: Portal, iid: int, a: Auth):
    inv = p.db.one("SELECT * FROM vendor_invites WHERE id=? AND user_id=?", (iid, a.uid))   # a vendor sees only their own
    if not inv:
        raise HTTPException(404, "not found")
    q = content.questionnaires(p).get(inv["questionnaire_id"])
    if not q:
        raise HTTPException(404, "questionnaire unavailable")
    return inv, q


def _clean(q, raw: str) -> str | None:
    raw = (raw or "").strip()
    if not raw:
        return None
    if q.type == "yesno":
        return raw if raw in ("yes", "no") else None
    if q.type == "choice":
        return raw if raw in q.options else None
    return raw[:MAX_TEXT]


@router.get("/admin/vendors", response_class=HTMLResponse)
def admin_vendors(request: Request, a: Auth = Depends(require("admin"))):
    p = portal_of(request)
    rows = p.db.q("SELECT * FROM vendor_invites ORDER BY id DESC")
    return render(request, "admin_vendors.html", forms=True, invites=[dict(r) for r in rows],
                  questionnaires=[(q.id, q.title) for q in content.questionnaires(p).values()])


@router.post("/admin/vendors")
def invite(request: Request, form=Depends(post_form), a: Auth = Depends(require("admin"))):
    p = portal_of(request)
    qid, vendor = str(form.get("questionnaire", "")), str(form.get("vendor", "")).strip()[:120]
    if qid not in content.questionnaires(p) or not vendor:
        return redirect(request, "/admin/vendors", flash="Choose a questionnaire and enter a vendor name.")
    existing = p.user_by_email(str(form.get("email", "")))
    if existing and existing["role"] != "vendor":
        return redirect(request, "/admin/vendors", flash="That email already belongs to a non-vendor account.")
    try:
        u = p.add_user(str(form.get("email", "")), "vendor", vendor_name=vendor, actor=a.uid,
                       expires_at=str(form.get("expires", "")) or None)
    except ValueError as exc:
        return redirect(request, "/admin/vendors", flash=f"Could not invite: {exc}")
    iid = p.db.run("INSERT INTO vendor_invites(user_id, vendor_name, questionnaire_id, created_by, created_at) VALUES (?,?,?,?,?)",
                   (u["id"], vendor, qid, a.uid, p.iso()))
    p.audit(a.uid, "vendor.invite", str(iid))
    p.mailer.send(u["email"], "Security questionnaire request",
                  f"{p.ctx().program.name} asks {vendor} to complete a security questionnaire. Sign in with this email "
                  f"address at {p.cfg.base_url or ''}/login to receive a one-time code.")
    return redirect(request, "/admin/vendors", flash=f"Invitation {iid} sent.")


@router.get("/admin/vendors/{iid}", response_class=HTMLResponse)
def admin_view(iid: int, request: Request, a: Auth = Depends(require("admin"))):
    p = portal_of(request)
    inv = p.db.one("SELECT * FROM vendor_invites WHERE id=?", (iid,))
    if not inv:
        raise HTTPException(404, "not found")
    q = content.questionnaires(p).get(inv["questionnaire_id"])
    ans = {r["question_id"]: r["answer"] for r in p.db.q("SELECT * FROM vendor_answers WHERE invite_id=?", (iid,))}
    p.audit(a.uid, "vendor.view", str(iid))
    return render(request, "admin_vendor.html", inv=dict(inv), q=q, ans=ans)


@router.get("/vendor", response_class=HTMLResponse)
def my_invites(request: Request, a: Auth = Depends(require("vendor"))):
    p = portal_of(request)
    qs = content.questionnaires(p)
    rows = [{**dict(r), "title": qs[r["questionnaire_id"]].title if r["questionnaire_id"] in qs else r["questionnaire_id"]}
            for r in p.db.q("SELECT * FROM vendor_invites WHERE user_id=? ORDER BY id DESC", (a.uid,))]
    return render(request, "vendor_list.html", invites=rows)


@router.get("/vendor/{iid}", response_class=HTMLResponse)
def fill(iid: int, request: Request, a: Auth = Depends(require("vendor"))):
    p = portal_of(request)
    inv, q = _invite(p, iid, a)
    ans = {r["question_id"]: r["answer"] for r in p.db.q("SELECT * FROM vendor_answers WHERE invite_id=?", (iid,))}
    return render(request, "vendor_form.html", forms=True, inv=dict(inv), q=q, ans=ans, locked=inv["status"] == "submitted")


@router.post("/vendor/{iid}")
def save(iid: int, request: Request, form=Depends(post_form), a: Auth = Depends(require("vendor"))):
    p = portal_of(request)
    inv, q = _invite(p, iid, a)
    if inv["status"] == "submitted":
        raise HTTPException(409, "already submitted")
    answers: dict[str, str] = {}
    with p.db.tx() as c:
        for item in q.all_questions():
            v = _clean(item, str(form.get(f"a_{item.id}", "")))
            if v is None:
                c.execute("DELETE FROM vendor_answers WHERE invite_id=? AND question_id=?", (iid, item.id))
            else:
                c.execute("INSERT INTO vendor_answers(invite_id, question_id, answer) VALUES (?,?,?) "
                          "ON CONFLICT(invite_id, question_id) DO UPDATE SET answer=excluded.answer", (iid, item.id, v))
        for r in c.execute("SELECT question_id, answer FROM vendor_answers WHERE invite_id=?", (iid,)).fetchall():
            answers[r[0]] = r[1]
    if form.get("action") != "submit":
        p.audit(a.uid, "vendor.save", str(iid))
        return redirect(request, f"/vendor/{iid}", flash="Draft saved.")
    missing = [i.id for i in q.all_questions() if i.id not in answers]
    if missing:
        return redirect(request, f"/vendor/{iid}", flash=f"{len(missing)} questions still need an answer.")
    return _submit(p, request, inv, q, answers, a)


def _submit(p: Portal, request: Request, inv, q, answers: dict[str, str], a: Auth):
    now = p.iso()
    doc = {"vendor": inv["vendor_name"], "questionnaire": {"id": q.id, "title": q.title}, "invite_id": inv["id"],
           "submitted_at": now, "submitted_by": a.user["person_id"],
           "answers": [{"id": i.id, "question": i.text, "type": i.type, "answer": redact(answers[i.id], mask_emails=True),
                        "maps_to": i.maps_to} for i in q.all_questions()],
           "controls": sorted({c for i in q.all_questions() for c in i.maps_to})}
    e = p.add_json_evidence(doc, name=f"vendor-questionnaire-{inv['id']}.json", spec="VEN-01.M1",
                            method=f"vendor questionnaire {q.id} submitted via portal", note=f"vendor {inv['vendor_name']}")
    p.db.run("UPDATE vendor_invites SET status='submitted', submitted_at=?, evidence_id=? WHERE id=?", (now, e["id"], inv["id"]))
    p.audit(a.uid, "vendor.submit", f"{inv['id']}:{e['id']}")
    return redirect(request, "/vendor", flash="Submitted. Thank you.")
