"""Read-only view models for the portal UI: a user's open/done tasks and navigation counts.

Nothing here writes: no INSERT/UPDATE/DELETE, no audit entries, no evidence.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Literal

from trustkit import accessreview as ar
from trustkit.status import compute

from . import content
from .access_review import _may_review
from .core import Portal
from .deadlines import Due, due_label, policy_due, training_due
from .owner import my_controls
from .web import portal_of

NOT_OK = ("fail", "error", "stale", "no-evidence")
_STATE_ORDER = {"overdue": 0, "soon": 1, "later": 2}
_WORDS = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine")
_TASK_ROLES = ("employee", "owner", "admin")
_STAFF_ROLES = ("owner", "admin")


@dataclass
class TaskItem:
    kind: Literal["policy", "training"]
    id: str
    title: str
    detail: str
    minutes: int
    due: Due
    label: str
    href: str
    action: str


def my_tasks(p: Portal, user: dict, today: date) -> tuple[list[TaskItem], list[dict]]:
    uid = user["id"]
    acked = {(r["policy_id"], r["version"]): r["ts"]
             for r in p.db.q("SELECT policy_id, version, ts FROM policy_acks WHERE user_id=?", (uid,))}
    completed = {r["module_id"]: r for r in p.db.q(
        "SELECT module_id, score, completed_at FROM training_completions WHERE user_id=?", (uid,))}
    pdays, tdays = p.cfg.deadlines.policy_days, p.cfg.deadlines.training_days
    items: list[TaskItem] = []
    done: list[dict] = []
    year = str(today.year)

    for pol in content.policies(p).values():
        if not pol["approved"]:
            continue
        key = (pol["id"], pol["version"])
        if key in acked:
            if acked[key].startswith(year):
                done.append({"title": pol["title"], "detail": f"version {pol['version']} acknowledged", "at": acked[key]})
            continue
        due = policy_due(pol["approved_at"], user["created_at"], pdays, today)
        items.append(TaskItem("policy", pol["id"], pol["title"], f"Policy, version {pol['version']}",
                              max(2, round(len(pol["body"].split()) / 200)), due, due_label(due),
                              f"/policies/{pol['id']}", "Read and acknowledge"))

    for mod in content.training_modules(p).values():
        row = completed.get(mod.id)
        if row is not None:
            if str(row["completed_at"]).startswith(year):
                done.append({"title": mod.title, "detail": f"passed with {row['score']}%", "at": row["completed_at"]})
            continue
        due = training_due(user["created_at"], tdays, today)
        items.append(TaskItem("training", mod.id, mod.title, f"Training, {len(mod.questions)} questions",
                              mod.minutes, due, due_label(due), f"/training/{mod.id}", "Start the course"))

    items.sort(key=lambda t: (_STATE_ORDER[t.due.state], t.due.date, t.title))
    done.sort(key=lambda d: d["at"], reverse=True)
    return items, done


def tasks_headline(items: list[TaskItem]) -> str:
    if not items:
        return "Nothing to do. You're up to date."
    total = sum(t.minutes for t in items)
    if total > 10:
        total = int(total / 5 + 0.5) * 5
    total = max(total, 1)
    if len(items) == 1:
        return f"One thing to do, about {total} minutes."
    n = len(items)
    word = _WORDS[n].capitalize() if n < 10 else str(n)
    return f"{word} things to do, about {total} minutes in all."


def status_for(request) -> dict:
    """trustkit status for the request's portal; computed once per request."""
    st = getattr(request.state, "_status", None)
    if st is None:
        p = portal_of(request)
        c = p.ctx()
        st = compute(c.catalog, c.program, c.store.entries(), now=p.now())
        request.state._status = st
    return st


def nav_counts(request) -> dict[str, int]:
    cached = getattr(request.state, "_nav", None)
    if cached is not None:
        return cached
    a = request.state.auth
    p = portal_of(request)
    out: dict[str, int] = {}
    if a.role in _TASK_ROLES:
        out["tasks"] = len(my_tasks(p, a.user, p.now().date())[0])
    if a.role in _STAFF_ROLES:
        st = status_for(request)["controls"]
        out["controls"] = sum(1 for x in my_controls(p, a) if st[x.id]["status"] in NOT_OK)
        out["reviews"] = sum(len(ar.undecided(camp)) for camp in ar.list_campaigns(p.ctx())
                             if camp.status == "open" and _may_review(a, camp))
    request.state._nav = out
    return out
