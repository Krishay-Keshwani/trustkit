"""Training modules + quizzes. Completions feed the training dataset and HR-01.M1 evidence."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse

from . import content
from .core import Portal
from .views import list_headline, module_page, module_rows, overdue_sentence
from .web import Auth, portal_of, post_form, redirect, render, require

router = APIRouter()
STAFF = ("employee", "owner", "admin")


def record_training(p: Portal) -> list[dict]:
    """Snapshot ALL completions to date (each snapshot is complete) + HR-01.M1 summary. Emails only enter write_snapshot,
    which pseudonymises them; evidence JSON carries counts only."""
    rows = p.db.q("SELECT u.email, c.module_id, c.completed_at, c.score FROM training_completions c "
                  "JOIN users u ON u.id=c.user_id ORDER BY c.completed_at, c.id")
    data = [{"email": r["email"], "module": r["module_id"], "completed_at": r["completed_at"], "score": r["score"]} for r in rows]
    e1 = p.write_dataset("training", "portal", data, method=f"training completions from portal ({len(data)} records)")
    mods = content.training_modules(p)
    eligible = p.db.one("SELECT COUNT(*) FROM users WHERE role IN ('employee','owner','admin') AND revoked_at IS NULL")[0]
    per = []
    for mid, m in sorted(mods.items()):
        done = p.db.one("SELECT COUNT(*) FROM training_completions WHERE module_id=?", (mid,))[0]
        att = p.db.one("SELECT COUNT(*) FROM training_attempts WHERE module_id=?", (mid,))[0]
        per.append({"module": mid, "title": m.title, "pass_score": m.pass_score, "completed": done, "attempts": att})
    everyone = 0
    if mods:
        everyone = p.db.one("SELECT COUNT(*) FROM (SELECT user_id FROM training_completions WHERE module_id IN (%s) "
                            "GROUP BY user_id HAVING COUNT(DISTINCT module_id)=?)" % ",".join("?" * len(mods)),
                            (*mods.keys(), len(mods)))[0]
    e2 = p.add_json_evidence({"generated_at": p.iso(), "client": p.slug, "eligible_people": eligible,
                              "people_with_all_modules_completed": everyone, "modules": per,
                              "dataset_snapshot": e1["id"]},
                             name="training-completion-report.json", spec="HR-01.M1",
                             method="training completion summary from portal", note=f"{len(data)} completions")
    return [e1, e2]


@router.get("/training", response_class=HTMLResponse)
def list_modules(request: Request, a: Auth = Depends(require(*STAFF))):
    rows = module_rows(request)                                       # read-only display model (views.py)
    done = sum(1 for r in rows if r["completed"])
    overdue = sum(1 for r in rows if r["state"] == "overdue")
    minutes = sum(r["minutes"] for r in rows if not r["completed"])
    return render(request, "training.html", modules=rows, minutes_left=minutes,
                  headline=list_headline(done, len(rows), "course", "courses", "completed"),
                  overdue_text=overdue_sentence(overdue))


@router.get("/training/{mid}", response_class=HTMLResponse)
def view_module(mid: str, request: Request, a: Auth = Depends(require(*STAFF))):
    p = portal_of(request)
    m = content.training_modules(p).get(mid)
    if not m:
        raise HTTPException(404, "module not found")
    done = p.db.one("SELECT * FROM training_completions WHERE user_id=? AND module_id=?", (a.uid, mid))
    return render(request, "training_module.html", forms=True, m=m, done=done, info=module_page(request, m))


@router.post("/training/{mid}")
def submit_module(mid: str, request: Request, form=Depends(post_form), a: Auth = Depends(require(*STAFF))):
    p = portal_of(request)
    m = content.training_modules(p).get(mid)
    if not m:
        raise HTTPException(404, "module not found")
    answers = []
    for i in range(len(m.questions)):
        v = str(form.get(f"q{i}", ""))
        answers.append(int(v) if v.isdigit() else -1)
    score = m.score(answers)
    passed = score >= m.pass_score
    with p.db.tx() as c:
        c.execute("INSERT INTO training_attempts(user_id, module_id, score, passed, ts) VALUES (?,?,?,?,?)",
                  (a.uid, mid, score, int(passed), p.iso()))
        if passed:
            c.execute("INSERT INTO training_completions(user_id, module_id, score, completed_at) VALUES (?,?,?,?) "
                      "ON CONFLICT(user_id, module_id) DO UPDATE SET score=MAX(score, excluded.score)",
                      (a.uid, mid, score, p.iso()))
    p.audit(a.uid, "training.pass" if passed else "training.fail", mid)
    if passed:
        record_training(p)
        return redirect(request, "/training", flash=f"Passed {m.title} with {score}%.")
    return redirect(request, f"/training/{mid}", flash=f"Score {score}%; {m.pass_score}% is needed to pass. Try again.")
