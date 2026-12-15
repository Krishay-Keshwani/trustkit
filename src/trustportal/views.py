"""Read-only view models for the portal UI: a user's open/done tasks and navigation counts.

Nothing here writes: no INSERT/UPDATE/DELETE, no audit entries, no evidence.
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from datetime import date, datetime
from typing import Literal

from markupsafe import Markup

from trustkit import accessreview as ar
from trustkit.commands.core import TEXT_SUFFIXES
from trustkit.status import compute, zones_of

from . import content
from .access_review import may_review
from .core import Portal
from .deadlines import Due, due_label, policy_due, training_due
from .web import Auth, md_parse, md_render, portal_of

log = logging.getLogger("trustportal.views")

NOT_OK = ("fail", "error", "stale", "no-evidence")
_STATE_ORDER = {"overdue": 0, "soon": 1, "later": 2}
_WORDS = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine")
_PURPOSE_HEAD = re.compile(r"#{1,6}\s*(?:\d+\.?\s*)?purpose\b", re.I)
_TASK_ROLES = ("employee", "owner", "admin")
_STAFF_ROLES = ("owner", "admin")
UPLOAD_SUFFIXES = TEXT_SUFFIXES | {".pdf", ".png", ".jpg", ".jpeg", ".docx", ".xlsx", ".pptx"}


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

    # Done-list timestamps are UTC ISO strings written via p.iso(), so the year-prefix filter and the
    # string sort below are valid. Items for removed/unapproved policies or removed modules are
    # intentionally not listed (we only iterate what currently exists).
    for pol in content.policies(p).values():
        if not pol["approved"]:
            continue
        key = (pol["id"], pol["version"])
        if key in acked:
            at = str(acked[key])
            if at.startswith(year):
                done.append({"title": pol["title"], "detail": f"version {pol['version']} acknowledged", "at": at})
            continue
        try:
            due = policy_due(pol["approved_at"], user["created_at"], pdays, today)
        except (ValueError, TypeError):
            log.warning("skipping policy task with malformed date: policy=%s", pol["id"])
            continue
        items.append(TaskItem("policy", pol["id"], pol["title"], f"Policy, version {pol['version']}",
                              max(2, round(len(pol["body"].split()) / 200)), due, due_label(due),
                              f"/policies/{pol['id']}", "Read and acknowledge"))

    for mod in content.training_modules(p).values():
        row = completed.get(mod.id)
        if row is not None:
            at = str(row["completed_at"])
            if at.startswith(year):
                done.append({"title": mod.title, "detail": f"passed with {row['score']}%", "at": at})
            continue
        try:
            due = training_due(user["created_at"], tdays, today)
        except (ValueError, TypeError):
            log.warning("skipping training task with malformed date: module=%s", mod.id)
            continue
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
        total = 5 * ((total + 2) // 5)  # round to nearest 5: 12 -> 10, 13 -> 15
    total = max(total, 1)
    unit = "minute" if total == 1 else "minutes"
    if len(items) == 1:
        return f"One thing to do, about {total} {unit}."
    n = len(items)
    word = _WORDS[n].capitalize() if n < 10 else str(n)
    return f"{word} things to do, about {total} {unit} in all."


def overdue_sentence(n: int) -> str:
    """'One is overdue.' / 'Two are overdue.' (spelled to nine, digits after); empty when nothing is overdue."""
    if n <= 0:
        return ""
    word = _WORDS[n].capitalize() if n < 10 else str(n)
    return f"{word} {'is' if n == 1 else 'are'} overdue."


def my_record(p: Portal, user: dict) -> dict[str, int]:
    """How much of what exists the person has done: approved current policies acknowledged in their current
    version, and training modules completed. Read-only."""
    uid = user["id"]
    acked = {(r["policy_id"], r["version"]) for r in p.db.q("SELECT policy_id, version FROM policy_acks WHERE user_id=?", (uid,))}
    completed = {r["module_id"] for r in p.db.q("SELECT module_id FROM training_completions WHERE user_id=?", (uid,))}
    pols = [x for x in content.policies(p).values() if x["approved"]]
    mods = content.training_modules(p)
    return {"policies_done": sum(1 for x in pols if (x["id"], x["version"]) in acked), "policies_total": len(pols),
            "training_done": sum(1 for m in mods if m in completed), "training_total": len(mods)}


def meter_width(done: int, total: int) -> str:
    """CSS class for a meter fill ('w65'): the share rounded to the nearest 5%, at least w5 once anything is done.
    CSP forbids a style attribute."""
    if total <= 0:
        return "w0"
    done = max(0, min(done, total))
    width = int(100 * done / total / 5 + 0.5) * 5
    return f"w{max(width, 5) if done else width}"           # some progress never shows as an empty bar


def policy_purpose(body: str, company: str) -> str:
    """First paragraph under the policy's 'Purpose' heading, as plain text; '' when there is none or it still
    holds an unfilled {{PLACEHOLDER}} (never show template text as if it were the client's own)."""
    lines = body.replace("\r\n", "\n").split("\n")
    for i, ln in enumerate(lines):
        if _PURPOSE_HEAD.match(ln):
            para: list[str] = []
            for nxt in lines[i + 1:]:
                if not nxt.strip():
                    if para:
                        break
                    continue
                if nxt.startswith("#"):
                    break
                para.append(nxt.strip())
            text = " ".join(para).replace("{{COMPANY}}", company)
            plain = len(text) <= 220 and not any(m in text for m in ("{{", "[", "`", "*", "<"))
            return text if plain else ""
    return ""


def ctx_for(request):
    """p.ctx() for the request's portal; built once per request."""
    c = getattr(request.state, "_ctx", None)
    if c is None:
        c = portal_of(request).ctx()
        request.state._ctx = c
    return c


def tasks_for(request, today: date | None = None) -> tuple[list[TaskItem], list[dict]]:
    """my_tasks for the authenticated user; computed once per request (shared by nav and /tasks). `today` lets a
    caller that also shows the date use the same day; the first computation in a request wins (one day per request)."""
    cached = getattr(request.state, "_tasks", None)
    if cached is None:
        p = portal_of(request)
        cached = my_tasks(p, request.state.auth.user, today or p.now().date())
        request.state._tasks = cached
    return cached


def status_for(request) -> dict:
    """trustkit status for the request's portal; computed once per request."""
    st = getattr(request.state, "_status", None)
    if st is None:
        p = portal_of(request)
        c = ctx_for(request)
        st = compute(c.catalog, c.program, c.store.entries(), now=p.now())
        request.state._status = st
    return st


def my_controls(p, a: Auth, ctx=None) -> list:
    """The catalog controls the person owns (every control for an admin). `ctx` saves a second p.ctx() per request."""
    c = ctx if ctx is not None else p.ctx()
    ctls = c.catalog.controls_for(c.program.frameworks)
    if a.role == "admin":
        return ctls
    mine = {r.lower() for r in json.loads(a.user["owner_roles"])}
    return [x for x in ctls if x.owner_role.lower() in mine]


def nav_counts(request) -> dict[str, int]:
    cached = getattr(request.state, "_nav", None)
    if cached is not None:
        return cached
    a = getattr(request.state, "auth", None)
    if a is None:
        return {}
    p = portal_of(request)
    out: dict[str, int] = {}
    if a.role in _TASK_ROLES:
        out["tasks"] = len(tasks_for(request)[0])
    if a.role in _STAFF_ROLES:
        st = status_for(request)["controls"]
        out["controls"] = sum(1 for x in my_controls(p, a, ctx_for(request)) if st[x.id]["status"] in NOT_OK)
        out["reviews"] = sum(len(ar.undecided(camp)) for camp in ar.list_campaigns(ctx_for(request))
                             if camp.status == "open" and may_review(a, camp))
    request.state._nav = out
    return out


# ------------------------------------------------------------------ policies, training: list and reader models
_MON = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_VERB_BASE = {"acknowledged": "acknowledge", "completed": "complete"}


def date_text(value, year: bool = False) -> str:
    """'15 Dec' / '15 Dec 2026' from an ISO date or datetime string (UTC, as the portal writes them); '' when empty
    or not a date."""
    if value is None or value == "":
        return ""
    try:
        d = value if isinstance(value, date) else datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
    except ValueError:
        return ""
    if isinstance(d, datetime):
        d = d.date()
    return f"{d.day} {_MON[d.month - 1]}" + (f" {d.year}" if year else "")


def list_headline(done: int, total: int, one: str, many: str, verb: str) -> str:
    """'You have acknowledged 4 of 6 policies.' / 'All 6 policies acknowledged.' / 'No policies to acknowledge yet.'"""
    if total <= 0:
        return f"No {many} to {_VERB_BASE.get(verb, verb)} yet."
    if done >= total:
        return f"The {one} is {verb}." if total == 1 else f"All {total} {many} {verb}."
    return f"You have {verb} {done} of {total} {one if total == 1 else many}."


def _plain_text(inline) -> str:
    return "".join(t.content for t in (inline.children or []) if t.type in ("text", "code_inline"))


def _fold(text: str) -> str:
    return " ".join(text.split()).casefold()


def reading_body(body: str, title: str, company: str) -> Markup:
    """HTML for a policy or course body, ready for the reading column: {{COMPANY}} filled in, a leading heading that
    repeats the page's title dropped (equal to it or contained in it, ignoring case and spacing) and every other <h1>
    demoted to <h2>, so the page keeps its one <h1> however the heading was written (ATX, indented, setext, in a
    quote or a list). Parsed and rendered with the portal's markdown-it setup (web.md_parse / md_render): raw HTML in
    the source stays escaped text."""
    tokens = md_parse(body.replace("{{COMPANY}}", company))
    if len(tokens) >= 3 and tokens[0].type == "heading_open":
        heading = _fold(_plain_text(tokens[1]))
        if heading and heading in _fold(title):
            tokens = tokens[3:]
    for t in tokens:
        if t.type in ("heading_open", "heading_close") and t.tag == "h1":
            t.tag = "h2"
    return md_render(tokens)


def _due_fields(task: TaskItem | None) -> dict:
    return {"label": task.label if task else "", "state": task.due.state if task else ""}


def policy_rows(request) -> list[dict]:
    """The signed-in person's approved policies for /policies: still-open ones first (overdue, then by due date), then
    the acknowledged ones. Read-only."""
    p = portal_of(request)
    uid = request.state.auth.user["id"]
    acked = {(r["policy_id"], r["version"]): r["ts"] for r in
             p.db.q("SELECT policy_id, version, ts FROM policy_acks WHERE user_id=?", (uid,))}
    open_ = {t.id: t for t in tasks_for(request)[0] if t.kind == "policy"}
    rows = []
    for pol in content.policies(p).values():
        if not pol["approved"]:
            continue
        ts = acked.get((pol["id"], pol["version"]))
        t = open_.get(pol["id"])
        rows.append({"id": pol["id"], "title": pol["title"], "version": pol["version"],
                     "approved_on": date_text(pol["approved_at"], True), "acked": ts is not None,
                     "acked_on": date_text(ts, True) if ts else "", **_due_fields(t)})
    order = {t.id: i for i, t in enumerate(tasks_for(request)[0])}
    rows.sort(key=lambda r: (r["acked"], order.get(r["id"], 10**6), str(r["title"]).casefold()))
    return rows


def policy_page(request, pol: dict) -> dict:
    """What the reader's margin shows about one policy and the person's own state. Read-only."""
    p = portal_of(request)
    uid = request.state.auth.user["id"]
    row = p.db.one("SELECT ts FROM policy_acks WHERE user_id=? AND policy_id=? AND version=?",
                   (uid, pol["id"], pol["version"]))
    t = next((x for x in tasks_for(request)[0] if x.kind == "policy" and x.id == pol["id"]), None)
    by = pol["approved_by"]
    return {"approved_on": date_text(pol["approved_at"], True),
            "approved_by": "" if "@" in by else by,                 # a role (CEO), never a person's email address
            "review_due": date_text(pol["review_due"], True),
            "acked_on": date_text(row["ts"], True) if row else "", **_due_fields(t),
            "body": reading_body(pol["body"], pol["title"], ctx_for(request).program.name)}


def module_rows(request) -> list[dict]:
    """The signed-in person's training modules for /training (open first, as for policies). Read-only."""
    p = portal_of(request)
    uid = request.state.auth.user["id"]
    done = {r["module_id"]: r for r in p.db.q(
        "SELECT module_id, score, completed_at FROM training_completions WHERE user_id=?", (uid,))}
    items = tasks_for(request)[0]
    open_ = {t.id: t for t in items if t.kind == "training"}
    order = {t.id: i for i, t in enumerate(items)}
    rows = []
    for m in content.training_modules(p).values():
        d = done.get(m.id)
        rows.append({"id": m.id, "title": m.title, "minutes": m.minutes, "pass_score": m.pass_score,
                     "questions": len(m.questions), "completed": d is not None,
                     "done_on": date_text(d["completed_at"], True) if d else "", "score": d["score"] if d else None,
                     **_due_fields(open_.get(m.id))})
    rows.sort(key=lambda r: (r["completed"], order.get(r["id"], 10**6), str(r["title"]).casefold()))
    return rows


def module_page(request, m) -> dict:
    p = portal_of(request)
    uid = request.state.auth.user["id"]
    d = p.db.one("SELECT score, completed_at FROM training_completions WHERE user_id=? AND module_id=?", (uid, m.id))
    t = next((x for x in tasks_for(request)[0] if x.kind == "training" and x.id == m.id), None)
    return {"done_on": date_text(d["completed_at"], True) if d else "", "score": d["score"] if d else None,
            **_due_fields(t), "body": reading_body(m.body_md, m.title, ctx_for(request).program.name)}


# ------------------------------------------------------------------ My controls
OWNER_RANK = {"fail": 0, "error": 1, "stale": 2, "no-evidence": 3, "manual": 4, "pass": 5}      # anything else: 6
_FAILING = ("fail", "error")


class _Evidence:
    """The evidence chain indexed once: entries (oldest first) by check id and, for manual uploads, by spec id."""

    def __init__(self, entries: list[dict]):
        self.by_check: dict[str, list[dict]] = {}
        self.by_spec: dict[str, list[dict]] = {}
        for e in entries:
            if e.get("check") is not None:
                self.by_check.setdefault(e["check"], []).append(e)
            elif e.get("spec") is not None:
                self.by_spec.setdefault(e["spec"], []).append(e)

    def last(self, ctl) -> dict | None:
        """{id, collected_at} of the newest entry for any of the control's checks or manual specs, or None."""
        found = [lst[-1] for c in {s.check for s in ctl.evidence if s.kind != "manual" and s.check}
                 if (lst := self.by_check.get(c))]
        found += [lst[-1] for s in ctl.evidence if s.kind == "manual" and (lst := self.by_spec.get(s.id))]
        last = max(found, key=lambda e: e["seq"], default=None)
        return {"id": last["id"], "collected_at": last["collected_at"]} if last else None


def _run_start(entries: list[dict]) -> str | None:
    """When the trailing run of non-pass results in `entries` (oldest first) began; None if the last one passed."""
    start = None
    for e in entries:
        if e.get("result") == "pass":
            start = None
        elif start is None:
            start = e["collected_at"]
    return start


def _failing_since(ctl, ev: _Evidence, st_ctl: dict, ctx) -> str | None:
    """Earliest start of the failing run, among what status.py currently judges as failing for this control: its
    automated specs whose status is fail or error. An SQL check is judged over all its entries; a CLI check per
    zone, and only in the zones that fail now (so a zone outside the program, or one where the check is n/a, never
    counts). Runs are tracked per (check, zone), one check's pass never restarts another's clock. None when nothing
    automated is failing. Timestamps are UTC ISO strings written by one code path: they sort as times."""
    starts: list[str] = []
    for spec in ctl.evidence:
        if spec.kind == "manual" or not spec.check:
            continue
        judged = st_ctl["specs"].get(spec.id, {})
        if judged.get("status") not in _FAILING:
            continue
        entries = ev.by_check.get(spec.check, [])
        if spec.check in ctx.catalog.sqlchecks:                      # zone-agnostic, like status.py
            groups = [entries]
        else:
            zones = judged.get("zones")
            if zones is None:                                        # one applicable zone: status.py leaves the map out
                zones = {z: judged["status"] for z, systems in zones_of(ctx.program)
                         if ctx.catalog.check_applicable(spec.check, {k for k, v in systems.model_dump().items() if v})}
            failing = {z for z, v in zones.items() if v in _FAILING}
            groups = [[e for e in entries if e.get("zone", "main") == z] for z in failing]
        starts += [t for g in groups if (t := _run_start(g))]
    return min(starts) if starts else None


def sort_owner_rows(rows: list[dict]) -> list[dict]:
    """Failing first, longest-failing at the top, then by status: fail, error, stale, no-evidence, manual, pass, and
    anything else (excluded, n/a) last. Among failing and erroring controls the oldest `first_failed` leads and one
    with no date comes last; ties go by id. Sorts in place and returns the list."""
    def key(r):
        rank = OWNER_RANK.get(r["status"], 6)
        ff = r.get("first_failed") if rank <= 1 else None
        return (rank, ff is None, ff or "", r["id"])
    rows.sort(key=key)
    return rows


def owner_rows(p: Portal, a, st: dict, ctx) -> list[dict]:
    """My controls: one dict per control the person owns (all of them for an admin), failing first, the control that
    has been failing longest at the top, then by status and id (see sort_owner_rows).
    On top of status and per-spec status it carries `first_failed` (when the trailing run of failing automated
    results began, or None) and `last_evidence` ({id, collected_at} of the newest entry for any of the control's specs
    or checks, or None). Read-only: `st` is trustkit's compute() output, `ctx.store.entries()` the evidence chain,
    which is indexed once for all controls."""
    ev = _Evidence(ctx.store.entries())
    rows = []
    for ctl in my_controls(p, a, ctx):
        s = st["controls"][ctl.id]
        rows.append({"id": ctl.id, "title": ctl.title, "statement": ctl.statement, "status": s["status"],
                     "frequency": ctl.frequency, "owner_role": ctl.owner_role,
                     "specs": [{"id": e.id, "description": e.description, "kind": e.kind,
                                "status": s["specs"].get(e.id, {}).get("status", s.get("status")),
                                "evidence": s["specs"].get(e.id, {}).get("evidence")} for e in ctl.evidence],
                     "first_failed": _failing_since(ctl, ev, s, ctx), "last_evidence": ev.last(ctl)})
    return sort_owner_rows(rows)


def owner_page(p: Portal, a, st: dict, ctx) -> dict:
    """Everything /owner shows, built from the rows: the rows with their display dates, the ledger counts for the
    margin (one entry per status present, so they add up to the number of rows), headline, the owner roles, the
    upload size and the accepted file types. Read-only."""
    rows = owner_rows(p, a, st, ctx)
    for r in rows:
        ff, le = r["first_failed"], r["last_evidence"]
        r["failing_since"] = date_text(ff) if ff and r["status"] in _FAILING else ""
        r["last_text"] = date_text(le["collected_at"]) if le else ""
    seen = {r["status"] for r in rows}
    order = [t for t in ("fail", "error", "stale", "no-evidence", "pass", "excluded") if t in seen]
    order += sorted(seen - set(order))                                  # never drop a status the ledger does not know
    counts = [{"token": t, "n": sum(1 for r in rows if r["status"] == t)} for t in order]
    mb = p.cfg.upload_max_bytes
    suffixes = sorted(UPLOAD_SUFFIXES)
    return {"rows": rows, "status_counts": counts, "headline": owner_headline(rows, a.role),
            "roles": sorted({r["owner_role"] for r in rows}), "accept": ",".join(suffixes),
            "accepted": ", ".join(suffixes),
            "max_size": f"{mb // 1048576} MB" if mb >= 1048576 and mb % 1048576 == 0 else f"{max(1, mb // 1024)} KB",
            "as_of": date_text(p.now(), True)}


def owner_headline(rows: list[dict], role: str) -> str:
    """'Two of your 5 controls need attention.' Built from the counts only. Admins see every control, so 'the'."""
    n = len(rows)
    mine = "your" if role != "admin" else "the"
    if n == 0:
        return "No controls are assigned to you." if role != "admin" else "No controls are in scope."
    bad = sum(1 for r in rows if r["status"] in NOT_OK)
    if bad == 0:
        if all(r["status"] == "pass" for r in rows):
            if n == 1:
                return f"{'Your' if mine == 'your' else 'The'} one control is passing."
            return f"All {n} of your controls are passing." if mine == "your" else f"All {n} controls are passing."
        return f"None of {mine} {n} controls needs attention."
    if n == 1:
        return f"{'Your' if mine == 'your' else 'The'} one control needs attention."
    if bad == n:
        return f"All {n} of your controls need attention." if mine == "your" else f"All {n} controls need attention."
    word = _WORDS[bad].capitalize() if bad < 10 else str(bad)
    return f"{word} of {mine} {n} controls {'needs' if bad == 1 else 'need'} attention."


# ------------------------------------------------------------------ navigation (masthead and menu)
NavLink = tuple[str, str, str | None]          # (href, label, key into nav_counts or None)

_TASKS = ("/tasks", "Your tasks", "tasks")
_POLICIES = ("/policies", "Policies", None)
_TRAINING = ("/training", "Training", None)
_CONTROLS = ("/owner", "My controls", "controls")
_REVIEWS = ("/reviews", "Access reviews", "reviews")


def nav_links(role: str | None) -> tuple[list[NavLink], list[NavLink]]:
    """(masthead links, the person's own staff links for the name menu) for a role; None = signed out.

    Mirrors the `require()` rules of each route: a link is shown only if the role may already open the page.
    """
    if role is None:
        return [("/", "Trust center", None), ("/login", "Sign in", None)], []
    if role == "employee":
        return [_TASKS, _POLICIES, _TRAINING], []
    if role == "owner":
        return [_TASKS, _POLICIES, _TRAINING, _CONTROLS, _REVIEWS], []
    if role == "admin":
        return ([("/admin", "Readiness", None), ("/admin/users", "People", None),
                 ("/admin/policies", "Policy approvals", None), ("/admin/campaigns", "Reviews", None),
                 ("/admin/vendors", "Vendors", None), ("/admin/requests", "Requests", None),
                 ("/admin/audit", "Audit log", None)],
                [_TASKS, _POLICIES, _TRAINING, _CONTROLS, _REVIEWS])
    if role == "auditor":
        return [("/auditor", "Overview", None), ("/auditor/evidence", "Evidence", None),
                ("/auditor/audits", "Requests", None)], []
    if role == "vendor":
        return [("/vendor", "Questionnaires", None)], []
    if role == "guest":
        return [("/trust/downloads", "My downloads", None)], []
    return [("/", "Trust center", None)], []
