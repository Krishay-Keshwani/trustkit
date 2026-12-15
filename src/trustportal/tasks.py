"""Your tasks: the employee home. Read-only (no writes, no audit entries): open and finished acknowledgements and
training with their deadlines, plus the person's own record."""
from __future__ import annotations

from datetime import date, datetime

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse

from . import content
from .views import meter_width, my_record, overdue_sentence, policy_purpose, tasks_for, tasks_headline
from .web import Auth, portal_of, render, require

router = APIRouter()
_DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
_LONG_MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September",
                "October", "November", "December")


def _long_date(d: date) -> str:
    return f"{_DAYS[d.weekday()]} {d.day} {_LONG_MONTHS[d.month - 1]} {d.year}"


def _short_date(iso: str) -> str:
    try:
        d = datetime.fromisoformat(iso.replace("Z", "+00:00")).date()
    except ValueError:
        return ""
    return f"{d.day} {_LONG_MONTHS[d.month - 1][:3]}"


@router.get("/tasks", response_class=HTMLResponse)
def your_tasks(request: Request, a: Auth = Depends(require("employee", "owner", "admin"))):
    p = portal_of(request)
    today = p.now().date()
    items, done = tasks_for(request, today)                      # also what the masthead count uses: computed once
    company = p.ctx().program.name
    pols = content.policies(p)
    why = {t.id: policy_purpose(pols[t.id]["body"], company) for t in items if t.kind == "policy" and t.id in pols}
    counts = my_record(p, a.user)
    record = {**counts, "policies_w": meter_width(counts["policies_done"], counts["policies_total"]),
              "training_w": meter_width(counts["training_done"], counts["training_total"])}
    overdue = sum(1 for t in items if t.due.state == "overdue")
    return render(request, "tasks.html", items=items, done=[{**d, "on": _short_date(d["at"])} for d in done],
                  headline=tasks_headline(items), record=record, overdue=overdue, overdue_text=overdue_sentence(overdue),
                  why=why, today=_long_date(today))
