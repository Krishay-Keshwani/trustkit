"""Read-only view models for the portal UI: a user's open/done tasks and navigation counts.

Nothing here writes: no INSERT/UPDATE/DELETE, no audit entries, no evidence.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import threading
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Literal

from markupsafe import Markup

from trustkit import accessreview as ar
from trustkit.commands.core import TEXT_SUFFIXES
from trustkit.status import compute, zones_of

from . import content
from .core import Portal
from .db import ROLES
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


def entries_for(request) -> list[dict]:
    """The evidence manifest, parsed once per request (shared by status_for and the readiness brief)."""
    entries = getattr(request.state, "_entries", None)
    if entries is None:
        entries = request.state._entries = ctx_for(request).store.entries()
    return entries


def status_for(request) -> dict:
    """trustkit status for the request's portal; computed once per request."""
    st = getattr(request.state, "_status", None)
    if st is None:
        p = portal_of(request)
        c = ctx_for(request)
        st = compute(c.catalog, c.program, entries_for(request), now=p.now())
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
        from .access_review import may_review          # access_review.py imports this module for its page models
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


def _md_literal(text: str) -> str:
    """`text` as markdown that renders as exactly that text: all whitespace is collapsed to single spaces (and the ends
    trimmed, so a name cannot open an indented code block or a second paragraph) and every ASCII punctuation
    character is backslash-escaped, so a client name can open no link, heading, list, emphasis or HTML.
    Known edge: where the template places {{COMPANY}} inside a backtick code span, the backslashes show (code spans
    take their content literally); the shipped templates do not do that."""
    return re.sub(r"([!-/:-@\[-`{-~])", r"\\\1", " ".join(text.split()))


def reading_body(body: str, title: str, company: str) -> Markup:
    """HTML for a policy or course body, ready for the reading column: {{COMPANY}} filled in (as literal text, never
    markdown), a leading heading that repeats the page's title dropped (equal to it, or the start of it in whole words when it has
    at least two words, ignoring case and spacing; '# Policy' under 'Information Security Policy' and '# Access Control'
    under 'Access Controls Policy' stay) and every other <h1>
    demoted to <h2>, so the page keeps its one <h1> however the heading was written (ATX, indented, setext, in a
    quote or a list). Parsed and rendered with the portal's markdown-it setup (web.md_parse / md_render): raw HTML in
    the source stays escaped text."""
    tokens = md_parse(body.replace("{{COMPANY}}", _md_literal(company)))
    if len(tokens) >= 3 and tokens[0].type == "heading_open":
        heading, full = _fold(_plain_text(tokens[1])), _fold(title)
        if heading and (heading == full or (len(heading.split()) >= 2 and full.startswith(heading + " "))):
            tokens = tokens[3:]
    for t in tokens:
        if t.type in ("heading_open", "heading_close") and t.tag == "h1":
            t.tag = "h2"
    return md_render(tokens)


def terms_html(text: str) -> Markup:
    """The confidentiality terms (trustcenter/nda.md) for the request form, where they sit under the page's own
    'Confidentiality terms' heading (<h2>): every heading in the client's text moves two levels down (h1 -> h3, capped
    at h6), so the page keeps one <h1> and its outline. Raw HTML in the source stays escaped text (web.md_parse)."""
    tokens = md_parse(text)
    for t in tokens:
        if t.type in ("heading_open", "heading_close"):
            t.tag = f"h{min(int(t.tag[1]) + 2, 6)}"
    return md_render(tokens)


def trust_headline(client: str, docs: list[dict]) -> str:
    """The trust center's H1, from the published documents only: 'Demo Co shares two security documents, one of them
    on request.' / '... shares one security document.' / '... has not published any security documents yet.'"""
    n, gated = len(docs), sum(1 for d in docs if d["gated"])
    if not n:
        return f"{client} has not published any security documents yet."
    count = _WORDS[n] if n < len(_WORDS) else str(n)
    head = f"{client} shares {count} security document{'' if n == 1 else 's'}"
    if not gated:
        return head + "."
    if gated == n:
        return head + (", available on request." if n == 1 else ", all on request.")
    return head + f", {_WORDS[gated] if gated < len(_WORDS) else gated} of them on request."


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


def _trailing_run(entries: list[dict]) -> list[dict]:
    """The trailing run of non-pass results in `entries` (oldest first): everything after the last pass; empty when
    the last one passed."""
    run: list[dict] = []
    for e in entries:
        if e.get("result") == "pass":
            run = []
        else:
            run.append(e)
    return run


def _failing_since(ctl, ev: _Evidence, st_ctl: dict, ctx) -> str | None:
    """When the control's failing run began (see _failing_runs); None when nothing automated is failing."""
    starts = [run[0]["collected_at"] for run in _failing_runs(ctl, ev, st_ctl, ctx)]
    return min(starts) if starts else None


def _failing_runs(ctl, ev: _Evidence, st_ctl: dict, ctx) -> list[list[dict]]:
    """The failing runs (oldest entry first) among what status.py currently judges as failing for this control: its
    automated specs whose status is fail or error. An SQL check is judged over all its entries; a CLI check per
    zone, and only in the zones that fail now (so a zone outside the program, or one where the check is n/a, never
    counts). Runs are tracked per (check, zone), one check's pass never restarts another's clock. Empty when nothing
    automated is failing. Timestamps are UTC ISO strings written by one code path: they sort as times."""
    runs: list[list[dict]] = []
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
        runs += [run for g in groups if (run := _trailing_run(g))]
    return runs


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


# ------------------------------------------------------------------ admin: readiness brief
_WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
_MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
           "November", "December")
_FRACTIONS = ((22, 28, "a quarter"), (30, 36, "a third"), (63, 70, "two thirds"), (72, 78, "three quarters"))
# requirement statuses, in the order the bar and the legend show them, with the words the legend uses
_REQ_WORDS = {"pass": "passing", "manual": "manual", "no-evidence": "need evidence", "stale": "out of date",
              "error": "could not run", "fail": "failing", "unmapped": "not mapped"}
_BAR_CLASS = {"no-evidence": "need"}
_RESULT_WORDS = {"fail": "Failing", "error": "Check could not run", "pass": "Passing"}
TALLY_MARKS = 100
TREND_DAYS = 30


def _count_word(n: int) -> str:
    return _WORDS[n].capitalize() if 0 <= n < 10 else str(n)


def display_pct(readiness: float, complete: bool | None = None) -> int:
    """Whole-number readiness for display: rounded half up, and 100 only when `complete` (every applicable requirement
    passes: passing == total > 0 - the stored readiness is rounded to one decimal, so 1,999 of 2,000 reads 100.0 there;
    it is shown as 99). Without `complete` (a stored past reading, which has no counts) 100.0 stands for 100."""
    if complete is None:
        complete = readiness >= 100
    return 100 if complete else min(99, int(readiness + 0.5))


def readiness_headline(client: str, fw: str, readiness: float, complete: bool | None = None) -> str:
    """'Demo Co is a third of the way to SOC 2.' Fixed wording by whole-number readiness (22-28 a quarter, 30-36 a
    third, 47-53 halfway, 63-70 two thirds, 72-78 three quarters, otherwise 'N% of the way'); the claim of evidence
    for every requirement is made only when `complete` (passing == total > 0), never from the rounded percentage.
    `complete=None` (no counts known) falls back to readiness >= 100."""
    if complete is None:
        complete = readiness >= 100
    if complete:
        return f"{client} has current, passing evidence for every {fw} requirement."
    n = display_pct(readiness, False)
    if 47 <= n <= 53:
        return f"{client} is halfway to {fw}."
    phrase = next((w for lo, hi, w in _FRACTIONS if lo <= n <= hi), f"{n}%")
    return f"{client} is {phrase} of the way to {fw}."


def failing_sentence(n: int) -> str:
    if n <= 0:
        return "None are failing."
    return f"{_count_word(n)} {'control is' if n == 1 else 'controls are'} failing."


def _utc(value) -> datetime | None:
    try:
        d = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)


def _when(value) -> str:
    """'4 Dec, 08:00' (UTC) from an entry's collected_at; '' when it is not a time."""
    d = _utc(value)
    return f"{d.day} {_MON[d.month - 1]}, {d:%H:%M}" if d else ""


def _trend_window(points: list[dict], fw: str, now: datetime) -> tuple[bool, list[tuple[datetime, float]]]:
    """(any earlier reading at all, the readings of `fw` inside the last 30 days and before `now`, oldest first).
    readiness_trend reads the last 30 commits, however old: the 30-day window is applied here."""
    seen, usable = False, []
    for pt in points:
        at = _utc(pt.get("at"))
        if at is None or at >= now:
            continue
        seen = True
        v = (pt.get("readiness") or {}).get(fw)
        if v is not None and at >= now - timedelta(days=TREND_DAYS):
            usable.append((at, v))
    usable.sort(key=lambda t: t[0])
    return seen, usable


def trend_readings(points: list[dict], fw: str, now: datetime) -> list[dict]:
    """Each reading of `fw` inside the 30-day window, oldest first: {when, iso, pct, label}; the ends are labelled
    'Oldest' and 'Newest' ('Oldest and newest' for a single reading). Stored past readings carry no requirement counts,
    so display_pct cannot tell a rounded-up 100.0 from a complete one: a historic 100.0 displays as 100."""
    out = [{"when": _when(at), "iso": at.isoformat(), "pct": display_pct(v), "label": ""} for at, v in _trend_window(points, fw, now)[1]]
    if out:
        out[0]["label"], out[-1]["label"] = "Oldest", "Newest"
        if len(out) == 1:
            out[0]["label"] = "Oldest and newest"
    return out


def trend_change(points: list[dict], fw: str, readiness: float, now: datetime, complete: bool | None = None) -> str:
    """Change in whole points against the oldest reading of `fw` within the last 30 days (and before `now`):
    'Up 6 points since 14 Nov'. 'No history yet' without any earlier reading, 'No reading in the last 30 days' when
    there is history but none usable. `points` is admin.readiness_trend's output; `complete` as for display_pct."""
    seen, usable = _trend_window(points, fw, now)
    if not seen:
        return "No history yet"
    if not usable:
        return f"No reading in the last {TREND_DAYS} days"
    at, v = usable[0]
    since = date_text(at)
    delta = display_pct(readiness, complete) - display_pct(v)
    if delta == 0:
        return f"No change since {since}"
    return f"{'Up' if delta > 0 else 'Down'} {abs(delta)} point{'' if abs(delta) == 1 else 's'} since {since}"


def _framework_rows(st: dict, ctx, trend: list[dict], now: datetime) -> list[dict]:
    rows = []
    for fw in ctx.program.frameworks:
        f = st["frameworks"].get(fw)
        if f is None:
            continue
        name = ctx.catalog.frameworks[fw].name
        applicable = [r["status"] for r in f["requirements"].values() if r["status"] != "excluded"]
        total = len(applicable)
        counts = [{"token": t, "n": applicable.count(t), "word": w} for t, w in _REQ_WORDS.items() if t in applicable]
        counts += [{"token": t, "n": applicable.count(t), "word": t} for t in sorted(set(applicable) - set(_REQ_WORDS))]
        bar = [{"cls": _BAR_CLASS.get(c["token"], c["token"]), "flex": f"f{min(100, max(1, round(100 * c['n'] / total)))}"}
               for c in counts]
        passing = applicable.count("pass")
        complete = total > 0 and passing == total          # not the rounded readiness: 1,999 of 2,000 rounds to 100.0
        rows.append({"id": fw, "name": name, "scope": f"{total} requirement{'' if total == 1 else 's'}",
                     "pct": f["readiness"], "readiness": display_pct(f["readiness"], complete), "complete": complete,
                     "total": total, "passing": passing, "counts": counts, "bar": bar,
                     "label": f"{name}: " + (", ".join(f"{c['n']} {c['word']}" for c in counts) or "no requirements"),
                     "trend": trend_change(trend, fw, f["readiness"], now, complete),
                     "readings": trend_readings(trend, fw, now)})
    return rows


def _findings(st: dict, ctx, ev: _Evidence) -> list[dict]:
    """Failing (fail or error) controls, the one failing longest first (no date: last, then by id), with the control's
    own title and statement from the catalog, the first and the latest failing evidence entry."""
    out = []
    for cid, sc in st["controls"].items():
        if sc["status"] not in _FAILING:
            continue
        ctl = ctx.catalog.controls[cid]
        runs = _failing_runs(ctl, ev, sc, ctx)
        first = min((r[0] for r in runs), key=lambda e: (e["collected_at"], e["seq"]), default=None)
        latest = max((r[-1] for r in runs), key=lambda e: e["seq"], default=None)
        out.append({"id": cid, "title": ctl.title, "statement": ctl.statement, "owner_role": ctl.owner_role,
                    "status": sc["status"], "first_failed": first["collected_at"] if first else None,
                    "since": date_text(first["collected_at"]) if first else "", "_cite": (latest, first), "notes": []})
    out.sort(key=lambda f: (f["first_failed"] is None, f["first_failed"] or "", f["id"]))
    for i, f in enumerate(out, 1):
        f["no"] = i
    return out


def _what(catalog, e: dict) -> str:
    """What an evidence entry is about, in the catalog's words: the title of its check, or the description of its
    evidence spec; the check or spec id (or the entry id) when the catalog does not know it. The entry's own method and
    note are free text that can hold anything a collector or owner typed, so they are never shown here."""
    check, spec = e.get("check"), e.get("spec")
    if check:
        c = catalog.checks.get(check) or catalog.sqlchecks.get(check)
        if c:
            return c.title
    if spec:
        try:
            return catalog.evidence_spec(str(spec)).description
        except ValueError:
            pass
    return str(check or spec or e["id"])


def _note(n: int, e: dict, catalog) -> dict:
    h = str(e.get("entry_hash") or "")[:8]
    result = str(e.get("result", "pass" if e.get("check") is None else "error"))
    return {"n": n, "when": _when(e["collected_at"]), "what": _what(catalog, e)[:160], "entry_id": e["id"], "hash": h,
            "result": result, "word": _RESULT_WORDS.get(result, result)}


def _cite(findings: list[dict], catalog) -> list[dict]:
    """Number the evidence notes in order of first citation: each finding cites its latest failing entry, then its
    first failing entry when that is a different one. An entry cited twice keeps its number."""
    numbers: dict[str, int] = {}
    notes: list[dict] = []
    for f in findings:
        for e in f.pop("_cite"):
            if e is None:
                continue
            n = numbers.get(e["id"])
            if n is None:
                n = numbers[e["id"]] = len(notes) + 1
                notes.append(_note(n, e, catalog))
            if n not in f["notes"]:
                f["notes"].append(n)
    return notes


_CHAIN_CACHE: dict[str, tuple] = {}         # manifest path -> (fingerprint, problems, verified_at, monotonic time)
_CHAIN_CACHE_MAX = 16
_CHAIN_LOCK = threading.Lock()
CHAIN_CACHE_SECONDS = 900


def _mono() -> float:
    return time.monotonic()


def _mtime(path) -> int | None:
    try:
        return path.stat().st_mtime_ns
    except OSError:
        return None


def _files_digest(files) -> str:
    """One hash over (path, mtime, size) of every file under the evidence files directory, nested directories included
    (one os.scandir pass, no file is opened). A file edited in place moves its own mtime and usually its size, though not
    its directory's. A file that vanishes during the pass is left out (the next pass sees the change); a directory that
    cannot be listed counts as empty."""
    found: list[tuple[str, int, int]] = []
    pending = [str(files)]
    while pending:
        try:
            with os.scandir(pending.pop()) as it:
                for e in it:
                    try:
                        if e.is_dir(follow_symlinks=False):
                            pending.append(e.path)
                        else:
                            s = e.stat(follow_symlinks=False)
                            found.append((e.path, s.st_mtime_ns, s.st_size))
                    except OSError:
                        continue
        except OSError:
            continue
    found.sort()
    return hashlib.sha256(repr(found).encode("utf-8", "surrogatepass")).hexdigest()


def _fingerprint(store) -> tuple | None:
    """A cheap stand-in for 'the evidence store has not changed': the manifest's path, mtime and size, the mtime of the
    evidence files directory (it moves when a file is added or removed) and a hash of every file's name, mtime and size
    (it moves when a file is edited in place). None when the store has no such paths."""
    try:
        m = store.manifest.stat()
        files = store.root / "files"
        return (str(store.manifest), m.st_mtime_ns, m.st_size, _mtime(files), _files_digest(files))
    except (AttributeError, OSError, TypeError):
        return None


def _verified(store, now: datetime) -> tuple[list[str], datetime]:
    """(problems, when they were found) from store.verify(), which reads and hashes every entry and file (1.4 s at 7,000
    entries). The result is kept per store while the fingerprint is unchanged, so most page views skip it; a failed
    check is kept the same way, and any change to the manifest, to the files directory or to any file's mtime or size
    forces a new check (a file edited in place moves its own mtime, not its directory's). As a backstop a result is also
    dropped after CHAIN_CACHE_SECONDS. The time returned is that of the actual verification, never of the page view
    that reused it. Cache access is guarded by _CHAIN_LOCK (the server runs views in a thread pool)."""
    fp = _fingerprint(store)                    # taken before verifying: a change during the check shows up next time
    if fp is not None:
        with _CHAIN_LOCK:                       # threads of the server share the cache: read, evict and insert under it
            hit = _CHAIN_CACHE.get(fp[0])
            if hit and hit[0] == fp and _mono() - hit[3] < CHAIN_CACHE_SECONDS:
                return list(hit[1]), hit[2]
    problems = store.verify()                   # outside the lock: it is the slow part
    if fp is not None:
        with _CHAIN_LOCK:
            _CHAIN_CACHE.pop(fp[0], None)
            for stale in list(_CHAIN_CACHE)[:max(0, len(_CHAIN_CACHE) - _CHAIN_CACHE_MAX + 1)]:     # oldest first
                _CHAIN_CACHE.pop(stale, None)
            _CHAIN_CACHE[fp[0]] = (fp, list(problems), now, _mono())
    return list(problems), now


def _chain(ctx, entries: list[dict], now: datetime) -> dict:
    problems, at = _verified(ctx.store, now)
    n = len(entries)
    noun = "entry" if n == 1 else "entries"
    when = f"{at:%H:%M} UTC" + ("" if at.date() == now.date() else f" on {date_text(at)}")
    head = str(entries[-1].get("entry_hash") or "")[:8] if entries else ""
    if not problems:
        word = "intact"
        sentence = f"The evidence chain is intact: {n} {noun}, each sealed to the one before it, verified at {when}."
    else:
        k = len(problems)
        word = "did not verify"
        sentence = (f"The evidence chain did not verify: {k} problem{'' if k == 1 else 's'} found at {when}. "
                    f"The first is {str(problems[0])[:200]}. Do not rely on this evidence until the cause is found.")
    return {"ok": not problems, "entries": n, "head": head, "problems": len(problems), "word": word,
            "sentence": sentence, "when": when, "unreadable": False}


_ENTRY_TEXT_KEYS = ("id", "path", "sha256", "collected_at")        # indexed directly by EvidenceStore.verify and compute()


def damaged_manifest_line(store) -> int | None:
    """Number (in the file, counting blank lines) of the first manifest line that is not a usable evidence entry: not
    JSON, not an object, or an object without the keys the status and the chain check index directly (id, seq, path,
    sha256, collected_at, of the right type). None when every line is one (or there is no manifest). Read-only;
    trustkit's own parsing is untouched."""
    try:
        text = store.manifest.read_text(encoding="utf-8")
    except (AttributeError, OSError, UnicodeDecodeError):
        return None
    for i, line in enumerate(text.splitlines(), 1):
        if line.strip():
            try:
                e = json.loads(line)
            except ValueError:
                return i
            if not (isinstance(e, dict) and all(isinstance(e.get(k), str) for k in _ENTRY_TEXT_KEYS)
                    and isinstance(e.get("seq"), int) and not isinstance(e.get("seq"), bool)):
                return i
    return None


def _tally(p: Portal) -> tuple[dict | None, str]:
    """Staff (active employee, owner, admin) who acknowledged every current approved policy in its current version.
    (tally, note): no tally, and a short note, when there is nothing to acknowledge or nobody to count."""
    need = {(x["id"], x["version"]) for x in content.policies(p).values() if x["approved"]}
    if not need:
        return None, "No policy has been approved yet, so there is nothing for staff to acknowledge."
    staff = [u for u in p.list_users() if u["role"] in _TASK_ROLES and p.user_active(u)]
    if not staff:
        return None, "No staff have been added yet."
    acked: dict[int, set] = {}
    for r in p.db.q("SELECT user_id, policy_id, version FROM policy_acks"):
        acked.setdefault(r["user_id"], set()).add((r["policy_id"], r["version"]))
    n = len(staff)
    done = sum(1 for u in staff if need <= acked.get(u["id"], set()))
    if n <= TALLY_MARKS:
        marks = [True] * done + [False] * (n - done)
    else:                                       # one mark per person up to 100, then each mark stands for several
        k = round(TALLY_MARKS * done / n)
        k = max(1, k) if done else k
        k = min(TALLY_MARKS - 1, k) if done < n else TALLY_MARKS
        marks = [True] * k + [False] * (TALLY_MARKS - k)
    pending = n - done
    label = f"{done} of {n} staff have acknowledged every current policy"
    note = ("Everyone on staff has acknowledged every current policy." if not pending else
            f"{label}. {_count_word(pending)} still {'has' if pending == 1 else 'have'} at least one to read.")
    return {"staff": n, "acknowledged": done, "pending": pending, "marks": marks, "label": label, "note": note}, ""


def unreadable_brief(p: Portal, ctx, line: int | None) -> dict:
    """The brief when the evidence manifest cannot be parsed (`line`: the first damaged line, when known): nothing can be
    computed from it, so there is a headline and the failing chain status, no figures. Read-only."""
    now = p.now()
    where = f": line {line} is damaged" if line else ""
    sentence = f"The evidence store could not be read{where}."
    return {"client": ctx.program.name, "dateline": f"Readiness brief, {_WEEKDAYS[now.weekday()]} {now.day} {_MONTHS[now.month - 1]} "
                                                      f"{now.year}, checked at {now:%H:%M} UTC",
            "generated": f"{now:%H:%M} UTC on {date_text(now, True)}",
            "headline": f"The evidence store for {ctx.program.name} could not be read.", "stand": [], "failing": 0,
            "empty": False, "steps": [], "sections": ["summary", "evidence"], "frameworks": [], "findings": [], "notes": [],
            "chain": {"ok": False, "entries": 0, "head": "", "problems": 1, "word": "could not be read", "sentence": sentence,
                      "when": f"{now:%H:%M} UTC", "unreadable": True},
            "entries": 0, "people": None, "people_note": ""}


def readiness_brief(p: Portal, st: dict, ctx, trend: list[dict], entries: list[dict] | None = None) -> dict:
    """Everything the admin readiness brief shows, built from trustkit's compute() output `st`, the evidence chain
    and the portal database. Read-only. Wording is fixed by rules and every number is counted from the data: the
    headline names the programme's first framework, the stand counts its requirements (readiness is the share of
    applicable requirements with passing evidence) and the failing controls, findings are the failing controls with
    the evidence entries they cite, the chain line comes from the evidence store's own verification (kept per store
    while the store is unchanged). `entries`: the manifest as already parsed for `st` (read again when omitted)."""
    client = ctx.program.name
    entries = ctx.store.entries() if entries is None else entries
    now = _utc(st["generated_at"]) or p.now()
    fws = _framework_rows(st, ctx, trend, now)
    ev = _Evidence(entries)
    findings = _findings(st, ctx, ev)
    notes = _cite(findings, ctx.catalog)
    chain = _chain(ctx, entries, now)
    people, people_note = _tally(p)
    empty = not entries

    stand: list[str] = []
    steps: list[dict] = []
    if not fws:
        headline = f"No framework is in scope for {client}."
    elif empty:
        headline = f"No evidence has been collected for {client} yet."
        steps = [{"href": "/owner", "label": "Open My controls",
                  "text": "Owners add evidence for manual controls here; each file becomes a numbered entry in the evidence record."},
                 {"href": "/admin/users", "label": "Add people",
                  "text": "Give each control owner a sign-in and the owner roles they look after."}]
    else:
        first = fws[0]
        headline = readiness_headline(client, first["name"], first["pct"], first["complete"])
        stand = [f"{first['passing']} of {first['total']} {first['name']} "
                 f"requirement{' has' if first['total'] == 1 else 's have'} current, passing evidence.",
                 failing_sentence(len(findings))]
        others = [f"{f['name']} is at {f['readiness']}%" for f in fws[1:]]
        if others:
            stand.append((", ".join(others[:-1]) + " and " + others[-1] if len(others) > 1 else others[0]) + ".")

    sections = ["summary", "fw"] + ([] if empty else ["findings", "evidence"]) + (["people"] if people else [])
    return {"client": client, "dateline": f"Readiness brief, {_WEEKDAYS[now.weekday()]} {now.day} {_MONTHS[now.month - 1]} "
                                          f"{now.year}, computed at {now:%H:%M} UTC",
            "generated": f"{now:%H:%M} UTC on {date_text(now, True)}", "headline": headline, "stand": stand,
            "failing": len(findings), "empty": empty, "steps": steps, "sections": sections, "frameworks": fws,
            "findings": findings, "notes": notes, "chain": chain, "entries": len(entries), "people": people,
            "people_note": people_note}


AUDIT_ROWS_SHOWN = 300


def audit_view(p: Portal) -> dict:
    """The audit log page: the portal log's own hash-chain check first, then the newest entries (newest first).
    Actors stay what they are today (a user id, or 'system'); never an email address. Read-only."""
    all_rows = p.audit_rows()
    problems = p.audit_verify()
    now = p.now()
    n = len(all_rows)
    when = f"{now:%H:%M} UTC"
    if problems:
        k = len(problems)
        sentence = (f"The audit log did not verify: {k} problem{'' if k == 1 else 's'} found at {when}. "
                    f"The first is {str(problems[0])[:200]}.")
    elif n == 0:
        sentence = "The audit log is empty, so there is nothing to verify yet."
    else:
        sentence = (f"The audit log is intact: {n} {'entry' if n == 1 else 'entries'}, each sealed to the one before it, "
                    f"verified at {when}.")
    rows = [{"iso": r["ts"], "when": (f"{_utc(r['ts']):%d %b %Y, %H:%M:%S}".lstrip("0") if _utc(r["ts"]) else str(r["ts"])),
             "actor": r["actor_user_id"] if r["actor_user_id"] is not None else "system",
             "action": r["action"], "object": r["object_id"]} for r in all_rows[-AUDIT_ROWS_SHOWN:][::-1]]
    return {"ok": not problems, "problems": len(problems), "entries": n, "sentence": sentence, "rows": rows,
            "shown": len(rows), "limit": AUDIT_ROWS_SHOWN, "generated": _generated(now)}


# ------------------------------------------------------------------ admin: people, approvals, reviews, vendors, requests
# Read-only page models. The headline of each page is a fixed-wording sentence built from the counts below; nothing is
# estimated or invented, and no address is added to a page that does not show one today.
def _dt(value, year: bool = False) -> str:
    """date_text with non-breaking spaces, so a date never wraps in the middle inside a narrow table cell."""
    return date_text(value, year).replace(" ", "\u00a0")


def _plural(n: int, one: str, many: str) -> str:
    return one if n == 1 else many


def people_headline(active: int, pending: int) -> str:
    """'Four people have access. Two invitations are pending.' (spelled to nine, digits after)."""
    first = "You are the only person with access." if active <= 1 else f"{_count_word(active)} people have access."
    if pending <= 0:
        return first
    return f"{first} {_count_word(pending)} {_plural(pending, 'invitation is', 'invitations are')} pending."


def people_page(p: Portal, viewer_id: int) -> dict:
    """Everyone the portal knows, in the order the page shows them: people with access first (you among them), then
    people whose access ended. 'Invited' = has access but has never signed in."""
    rows = []
    for u in p.list_users():
        if u["revoked_at"]:
            state = "revoked"
        elif not p.user_active(u):
            state = "expired"
        elif not u["last_login_at"]:
            state = "invited"
        else:
            state = "active"
        until = _dt(u["expires_at"], True)
        note = {"expired": f"Ended {until}" if until else "", "revoked": f"Revoked {_dt(u['revoked_at'], True)}".strip()}.get(
            state, f"Until {until}" if until else "")
        rows.append({"id": u["id"], "name": u["name"], "email": u["email"], "label": u["name"] or u["email"],
                     "role": u["role"], "owner_roles": json.loads(u["owner_roles"] or "[]"), "state": state, "note": note,
                     "seen": (f"Last signed in {_dt(u['last_login_at'], True)}" if u["last_login_at"]
                              else "Has not signed in yet"),
                     "you": u["id"] == viewer_id, "can_revoke": state != "revoked" and u["id"] != viewer_id})
    order = {"active": 0, "invited": 0, "expired": 1, "revoked": 2}
    rows.sort(key=lambda r: (order[r["state"]], r["id"]))
    live = [r for r in rows if r["state"] in ("active", "invited")]
    pending = sum(1 for r in live if r["state"] == "invited")
    by_role = [{"role": role, "n": sum(1 for r in live if r["role"] == role)} for role in ROLES]
    return {"rows": rows, "active": len(live), "pending": pending, "ended": len(rows) - len(live),
            "others": sum(1 for r in live if not r["you"]), "others_ever": any(not r["you"] for r in rows), "by_role": [x for x in by_role if x["n"]],
            "headline": people_headline(len(live), pending)}


def approvals_headline(total: int, waiting: int) -> str:
    if total <= 0:
        return "No policies have been added yet."
    if waiting > 0:
        return f"{_count_word(waiting)} {_plural(waiting, 'policy is', 'policies are')} waiting for approval."
    return "The policy is approved." if total == 1 else f"All {total} policies are approved."


def approvals_page(p: Portal) -> dict:
    """Each policy's approval state and how many current staff have acknowledged its current version. Approval itself
    happens in the client repository (`trust policy approve`), not in the portal. Read-only."""
    staff = {u["id"] for u in p.list_users() if u["role"] in _TASK_ROLES and p.user_active(u)}
    acked: dict[tuple[str, str], set[int]] = {}
    for r in p.db.q("SELECT user_id, policy_id, version FROM policy_acks"):
        acked.setdefault((r["policy_id"], r["version"]), set()).add(r["user_id"])
    rows = []
    for x in sorted(content.policies(p).values(), key=lambda x: (str(x["title"]).casefold(), x["id"])):
        n = len(acked.get((x["id"], x["version"]), set()) & staff)
        rows.append({"id": x["id"], "title": x["title"], "version": x["version"], "owner_role": x["owner_role"],
                     "approved": bool(x["approved"]), "approved_on": _dt(x["approved_at"], True),
                     "review_due": _dt(x["review_due"], True), "evidence_for": list(x["evidence_for"]),
                     "acks": n, "staff": len(staff), "cls": meter_width(n, len(staff))})
    waiting = [r for r in rows if not r["approved"]]
    tally, note = _tally(p)
    return {"waiting": waiting, "approved": [r for r in rows if r["approved"]], "total": len(rows), "staff": len(staff),
            "headline": approvals_headline(len(rows), len(waiting)), "stand": tally["note"] if tally else note}


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "system"


def campaign_rows(camps: list, viewer: str | None = None) -> list[dict]:
    """One row per access review campaign, newest first (the order the old page used). `viewer` is the person_id of the
    reviewer looking at the list: `yours` counts only the undecided accounts they may decide (never their own),
    `elsewhere` the undecided accounts of their own that someone else has to decide."""
    out = []
    for camp in reversed(camps):
        total, decided = len(camp.items), sum(1 for i in camp.items if i.decision)
        undecided = [i for i in camp.items if not i.decision]
        elsewhere = sum(1 for i in undecided if viewer and i.person_id == viewer)
        out.append({"id": camp.id, "system": camp.system, "status": camp.status, "reviewer_role": camp.reviewer_role,
                    "total": total, "decided": decided, "left": total - decided, "yours": len(undecided) - elsewhere,
                    "elsewhere": elsewhere, "evidence_id": camp.evidence_id or "",
                    "created_on": _dt(camp.created_at, True), "cls": meter_width(decided, total)})
    return out


def _decisions(n: int) -> str:
    return f"{n} {_plural(n, 'decision', 'decisions')}"


def campaigns_headline(rows: list[dict]) -> str:
    """The admin's view of every campaign."""
    if not rows:
        return "No access reviews have been started."
    live = [r for r in rows if r["status"] == "open"]
    if not live:
        return "The access review is complete." if len(rows) == 1 else f"All {len(rows)} access reviews are complete."
    d, t = sum(r["decided"] for r in live), sum(r["total"] for r in live)
    if len(live) == 1:
        return f"Access review of {live[0]['system']}: {d} of {t} {_plural(t, 'decision', 'decisions')} made."
    return f"{_count_word(len(live))} access reviews are open: {d} of {t} decisions made."


def reviews_headline(rows: list[dict]) -> str:
    """The reviewer's view: what is waiting for their decision. Only accounts they may decide are counted, never their
    own (rows come from campaign_rows with the viewer's person_id)."""
    if not rows:
        return "No access reviews are assigned to you."
    live = [r for r in rows if r["status"] == "open"]
    if not live:
        return "All your access reviews are complete."
    yours, elsewhere = sum(r["yours"] for r in live), sum(r["elsewhere"] for r in live)
    if yours:
        return f"{_count_word(yours)} {_plural(yours, 'account is', 'accounts are')} waiting for your decision."
    if elsewhere:
        return (f"Nothing is waiting for you. {_count_word(elsewhere)} {_plural(elsewhere, 'account is', 'accounts are')} "
                "decided by someone else.")
    return f"{_count_word(len(live))} {_plural(len(live), 'access review is', 'access reviews are')} ready to complete."


def by_system(rows: list[dict]) -> list[dict]:
    """Campaign rows grouped by system, each group with its own 'N of M decided'. The count covers the open reviews only:
    a completed review is history, and adding it would make a system with one open review look half done."""
    groups: dict[str, list[dict]] = {}
    for r in rows:
        groups.setdefault(r["system"], []).append(r)
    out = []
    for system in sorted(groups, key=str.casefold):
        rs = groups[system]
        live = [r for r in rs if r["status"] == "open"]
        d, t = sum(r["decided"] for r in live), sum(r["total"] for r in live)
        out.append({"system": system, "id": f"sys-{_slug(system)}", "rows": rs, "decided": d, "total": t, "open": bool(live),
                    "closed": len(rs) - len(live), "cls": meter_width(d, t)})
    return out


def review_page(camp, person_id: str) -> dict:
    """One campaign for its reviewer: every account (the reviewer's own is marked, never decidable), the progress, the
    revoke list once completed, and the headline. Read-only."""
    items = []
    for i in camp.items:
        own = bool(i.person_id) and i.person_id == person_id
        items.append({"n": i.n, "account": i.username or i.person_id or "Unnamed account", "is_admin": i.is_admin,
                      "last_login": _dt(i.last_login, True) or (i.last_login or ""), "decision": i.decision,
                      "state": i.decision or ("elsewhere" if own else "undecided"), "note": i.note, "own": own})
    total, decided = len(items), sum(1 for i in items if i["decision"])
    revoke = [i for i in items if i["decision"] == "revoke"] if camp.status == "completed" else []
    if camp.status == "completed":
        headline = (f"Access review of {camp.system} is complete: {_decisions(total)}, "
                    f"{sum(1 for i in items if i['decision'] == 'revoke')} to revoke.")
    else:
        headline = f"Access review of {camp.system}: {decided} of {total} {_plural(total, 'decision', 'decisions')} made."
    own_left = sum(1 for i in items if i["own"] and not i["decision"])
    return {"items": items, "total": total, "decided": decided, "left": total - decided, "own_left": own_left, "revoke": revoke,
            "cls": meter_width(decided, total), "headline": headline, "group_id": f"sys-{_slug(camp.system)}",
            "created_on": _dt(camp.created_at, True), "completed_on": _dt(camp.completed_at, True)}


def vendors_headline(total: int, waiting: int) -> str:
    if total <= 0:
        return "No vendor questionnaires have been sent."
    if waiting > 0:
        return (f"{_count_word(waiting)} {_plural(waiting, 'questionnaire is', 'questionnaires are')} "
                "waiting for a vendor to submit.")
    return "The questionnaire has been submitted." if total == 1 else f"All {total} questionnaires are submitted."


def vendors_page(p: Portal) -> dict:
    """Vendor invitations, newest first, with the questionnaire's title. The contact's address is not shown."""
    qs = content.questionnaires(p)
    rows = []
    for r in p.db.q("SELECT * FROM vendor_invites ORDER BY id DESC"):
        q = qs.get(r["questionnaire_id"])
        rows.append({"id": r["id"], "vendor": r["vendor_name"], "questionnaire": q.title if q else r["questionnaire_id"],
                     "status": "submitted" if r["status"] == "submitted" else "draft",
                     "sent_on": _dt(r["created_at"], True), "submitted_on": _dt(r["submitted_at"], True),
                     "evidence_id": r["evidence_id"] or ""})
    waiting = sum(1 for r in rows if r["status"] != "submitted")
    sent = len(rows) - waiting
    stand = ("Each vendor signs in with a one-time code sent to its contact, answers the questionnaire and submits it. "
             "A submission is kept as evidence for VEN-01.M1."
             + (f" {sent} of {len(rows)} {_plural(len(rows), 'has', 'have')} been submitted." if rows else ""))
    return {"rows": rows, "headline": vendors_headline(len(rows), waiting), "stand": stand,
            "questionnaires": [(q.id, q.title) for q in qs.values()]}


def vendor_detail(inv: dict, q, ans: dict) -> dict:
    """A vendor's answers, section by section. `q` is None when the questionnaire file is no longer in the content."""
    vendor = inv["vendor_name"]
    if q is None:
        return {"missing": True, "sections": [], "answered": len(ans), "total": 0,
                "headline": f"{vendor}: the questionnaire is no longer available."}
    sections, total, answered = [], 0, 0
    for k, s in enumerate(q.sections, start=1):
        qs = [{"id": x.id, "text": x.text, "answer": ans.get(x.id), "maps_to": list(x.maps_to)} for x in s.questions]
        got = sum(1 for x in qs if x["answer"] is not None)
        sections.append({"id": f"s{k}", "title": s.title, "questions": qs, "answered": got})
        total, answered = total + len(qs), answered + got
    submitted = inv["status"] == "submitted"
    on = _dt(inv["submitted_at"], True)
    headline = (f"{vendor} submitted all {total} answers{' on ' + on if on else ''}." if submitted
                else f"{vendor}: {answered} of {total} {_plural(total, 'question', 'questions')} answered.")
    return {"missing": False, "sections": sections, "answered": answered, "total": total, "headline": headline,
            "submitted": submitted, "submitted_on": on, "sent_on": _dt(inv["created_at"], True)}


def requests_headline(total: int, pending: int) -> str:
    if total <= 0:
        return "No one has asked for documents yet."
    if pending <= 0:
        return "No requests are waiting for a decision."
    return f"{_count_word(pending)} {_plural(pending, 'request is', 'requests are')} waiting for a decision."


def requests_page(p: Portal) -> dict:
    """Document access requests: the ones waiting for a decision (oldest first, as a queue) and the decided ones
    (newest first). Addresses are shown here as they are today. Read-only."""
    docs = {d["id"]: d["title"] for d in content.trust_docs(p)}
    now = p.iso()
    pending, decided = [], []
    for r in p.db.q("SELECT * FROM access_requests ORDER BY id DESC"):
        state = r["status"]
        if state == "approved" and r["expires_at"] and r["expires_at"] <= now:
            state = "expired"
        row = {"id": r["id"], "name": r["name"], "company": r["company"], "email": r["email"],
               "doc": docs.get(r["doc_id"], r["doc_id"]), "requested_on": _dt(r["requested_at"], True),
               "status": r["status"], "state": state, "until": _dt(r["expires_at"], True),
               "decided_on": _dt(r["decided_at"], True)}
        (pending if r["status"] == "pending" else decided).append(row)
    pending.reverse()
    return {"pending": pending, "decided": decided, "headline": requests_headline(len(pending) + len(decided), len(pending))}


# ------------------------------------------------------------------ auditor: overview, framework matrix, evidence, requests
# Read-only page models for the auditor workspace. Evidence is described in the catalog's words only: an entry's own
# method, note and file name are free text that a collector or an owner typed, so they never reach these pages.
THREAD_SHOWN = 3
_ENTRY_WORDS = {"pass": "Passing", "fail": "Failing", "error": "Check could not run", "uploaded": "Uploaded",
                "snapshot": "Snapshot"}
_AUDIT_TYPES = {"soc2-type1": "SOC 2 type 1", "soc2-type2": "SOC 2 type 2", "iso-stage1": "ISO stage 1",
                "iso-stage2": "ISO stage 2", "iso-surveillance": "ISO surveillance", "other": "Other"}


def requirement_group(rid: str) -> str:
    """The clause or section a requirement belongs to, for the matrix index: with a parenthesised tail, the id before it
    (164.308(a)(1)(i) -> 164.308); otherwise the id up to its last '-' (AC-2 -> AC, GV.OC-01 -> GV.OC), else up to its
    last '.' (CC6.1 -> CC6, A.5.1 -> A.5, Art.5 -> Art). An id with none of these is its own group."""
    base = rid.split("(", 1)[0]
    if base and base != rid:
        return base
    for sep in ("-", "."):
        head = rid.rpartition(sep)[0]
        if head:
            return head
    return rid


def _entry_result(e: dict) -> str:
    """'pass' / 'fail' / 'error' for a check's entry (no result recorded counts as 'error', as on the brief),
    'uploaded' for a manual upload, 'snapshot' for a dataset snapshot."""
    if e.get("check"):
        return str(e.get("result") or "error")
    return "uploaded" if e.get("spec") else "snapshot"


def _thread_entry(e: dict, catalog, basis: set[str]) -> dict:
    result = _entry_result(e)
    return {"id": e["id"], "iso": str(e["collected_at"]), "date": date_text(e["collected_at"], True),
            "what": _what(catalog, e)[:160], "result": result, "word": _ENTRY_WORDS.get(result, result),
            "rests": e["id"] in basis}


def _control_thread(ctl, ev: _Evidence) -> list[dict]:
    """Every entry for the control's checks and manual specs, newest in the evidence chain first (by seq: a spec's
    status rests on its entry with the highest seq, trustkit.status._latest_status, whatever its collected date)."""
    found: dict[str, dict] = {}
    for s in ctl.evidence:
        lst = ev.by_spec.get(s.id, []) if s.kind == "manual" else ev.by_check.get(s.check, []) if s.check else []
        for e in lst:
            found[e["id"]] = e
    return sorted(found.values(), key=lambda e: e["seq"], reverse=True)


def matrix_rows(p: Portal, fw: str, st: dict, ctx=None, entries: list[dict] | None = None) -> list[dict]:
    """The framework matrix, one dict per requirement in the catalog's order (the order and statuses of the evidence
    pack's matrix): id, title, status, group (see requirement_group) and the mapped controls, each with its catalog
    title, status, the client's reason when it is excluded (program.yaml text, None otherwise), its specs as the old
    Markdown matrix listed them (id, the catalog's description, status, the entry the status rests on - None when there
    is none or the viewer may not see it, which `hidden` then says) and its evidence thread (the newest THREAD_SHOWN
    entries in chain order - `newest` says how many - then any older entry a spec's status rests on, marked `older`,
    so the dagger always has its entry: id, date, the catalog's words for what it is, result, and `rests` when a spec's
    status rests on it; `entries` is how many there are in all; `none_open` when a status rests on entries but none is
    open to the viewer). `entries`: the evidence the viewer may see (auditor.visible_entries); the manifest when omitted.
    A control mapped to several requirements is one shared dict. Read-only."""
    c = ctx if ctx is not None else p.ctx()
    seen = c.store.entries() if entries is None else entries
    ev = _Evidence(seen)
    open_ids = {e["id"] for e in seen}
    controls: dict[str, dict] = {}

    def spec(cid: str, s) -> dict:
        got = st["controls"][cid]["specs"].get(s.id) or {}
        eid = got.get("evidence")
        return {"id": s.id, "description": s.description, "status": str(got.get("status") or "n/a"),
                "evidence": eid if eid in open_ids else None, "hidden": bool(eid) and eid not in open_ids}

    def control(cid: str) -> dict:
        if cid not in controls:
            ctl = c.catalog.controls[cid]
            cst = st["controls"][cid]
            specs = [spec(cid, s) for s in ctl.evidence] if cst.get("specs") else []
            basis = {s["evidence"] for s in specs if s["evidence"]}
            thread = _control_thread(ctl, ev)
            # the newest entries, then any older entry a spec's status rests on (so every dagger has its entry)
            shown = [dict(_thread_entry(e, c.catalog, basis), older=False) for e in thread[:THREAD_SHOWN]]
            shown += [dict(_thread_entry(e, c.catalog, basis), older=True) for e in thread[THREAD_SHOWN:] if e["id"] in basis]
            controls[cid] = {"id": cid, "title": ctl.title, "status": cst["status"], "reason": cst.get("reason"),
                             "specs": specs, "thread": shown, "newest": min(len(thread), THREAD_SHOWN),
                             "entries": len(thread), "none_open": not thread and any(s["hidden"] for s in specs)}
        return controls[cid]

    return [{"id": rid, "title": r["title"], "status": r["status"], "group": requirement_group(rid),
             "controls": [control(cid) for cid in r["controls"]]}
            for rid, r in st["frameworks"][fw]["requirements"].items()]


def framework_sentence(name: str, passing: int, total: int) -> str:
    """'SOC 2: 41 of 61 requirements have current, passing evidence.' (`total`: the applicable requirements)."""
    if total <= 0:
        return f"{name}: no requirements apply."
    if passing >= total:
        return (f"{name}: the one requirement has current, passing evidence." if total == 1
                else f"{name}: all {total} requirements have current, passing evidence.")
    return f"{name}: {passing} of {total} requirement{' has' if total == 1 else 's have'} current, passing evidence."


def _generated(now: datetime) -> str:
    return f"{now:%H:%M} UTC on {date_text(now, True)}"


def _slug_id(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "-", text).strip("-") or "x"


def matrix_page(p: Portal, fw: str, st: dict, ctx=None, entries: list[dict] | None = None) -> dict:
    """Everything the auditor's framework matrix shows: the rows grouped for the index (groups in order of first
    appearance), the headline, the status counts of the applicable requirements and the colophon's facts. Read-only."""
    c = ctx if ctx is not None else p.ctx()
    rows = matrix_rows(p, fw, st, c, entries)
    groups: dict[str, dict] = {}
    for r in rows:
        g = groups.setdefault(r["group"], {"label": r["group"], "rows": []})
        g["rows"].append(r)
    used: set[str] = set()
    for g in groups.values():
        gid = base = "g-" + _slug_id(g["label"])
        k = 2
        while gid in used:                              # 'A.5' and 'A-5' would share a slug
            gid, k = f"{base}-{k}", k + 1
        used.add(gid)
        g["id"] = gid
        g["passing"] = sum(1 for r in g["rows"] if r["status"] == "pass")
        g["scope"] = (f"{len(g['rows'])} requirement{'' if len(g['rows']) == 1 else 's'}, {g['passing']} passing")
    applicable = [r["status"] for r in rows if r["status"] != "excluded"]
    counts = [{"token": t, "n": applicable.count(t), "word": w} for t, w in _REQ_WORDS.items() if t in applicable]
    counts += [{"token": t, "n": applicable.count(t), "word": t} for t in sorted(set(applicable) - set(_REQ_WORDS))]
    name = c.catalog.frameworks[fw].name
    now = _utc(st["generated_at"]) or p.now()
    excluded = len(rows) - len(applicable)
    return {"fw": fw, "name": name, "rows": rows, "groups": list(groups.values()), "counts": counts,
            "total": len(applicable), "passing": applicable.count("pass"), "excluded": excluded,
            "readiness": st["frameworks"][fw]["readiness"],          # as the evidence pack's matrix states it
            "headline": framework_sentence(name, applicable.count("pass"), len(applicable)),
            "dateline": f"Framework matrix, computed at {now:%H:%M} UTC on {date_text(now, True)}",
            "generated": _generated(now), "head": str(c.store.head() or "")}


def access_sentence(expires_at, now: datetime) -> str:
    """'Your access ends on 31 Jan.' (the year only when it is not this one; the time when it is not the end of a day,
    which is what a date-only expiry means). 'Your access has no end date.' without one."""
    at = _utc(expires_at) if expires_at else None
    if at is None:
        return "Your access has no end date."
    day = date_text(at, at.year != now.year)
    if (at.hour, at.minute) == (23, 59):
        return f"Your access ends on {day}."
    return f"Your access ends on {day} at {at:%H:%M} UTC."


def _period(a) -> str:
    if a.period_start and a.period_end:
        return f"{date_text(a.period_start, True)} to {date_text(a.period_end, True)}"
    if a.period_start:
        return f"From {date_text(a.period_start, True)}"
    return ""


def _engagement(a, catalog) -> dict:
    fwname = catalog.frameworks[a.framework].name if a.framework in catalog.frameworks else a.framework
    return {"id": a.id, "framework": fwname, "type": _AUDIT_TYPES.get(a.type, a.type), "firm": a.firm,
            "status": a.status.capitalize(), "period": _period(a)}


def auditor_overview(p: Portal, st: dict, ctx, user, audits: list | None = None) -> dict:
    """The auditor's overview: one sentence per framework in scope (with the readiness bar and counts of the brief),
    the audit engagements on record and the person's access window. `audits`: trustkit.audits.list_audits(ctx).
    Read-only."""
    now = p.now()
    fws = _framework_rows(st, ctx, [], now)
    for f in fws:
        f["sentence"] = framework_sentence(f["name"], f["passing"], f["total"])
    client = ctx.program.name
    if len(fws) == 1:
        headline = fws[0]["sentence"]
    elif fws:
        headline = f"{_count_word(len(fws))} frameworks are in scope for {client}."
    else:
        headline = f"No framework is in scope for {client}."
    return {"headline": headline, "frameworks": fws, "audits": [_engagement(a, ctx.catalog) for a in audits or []],
            "access": access_sentence(user["expires_at"], now), "generated": _generated(now)}


def evidence_page(p: Portal, entries: list[dict], ctx) -> dict:
    """The auditor's evidence list: the entries they may see (auditor.visible_entries), newest first, each with its
    date, the spec/check/dataset it belongs to, the catalog's words for it, its source, result and short hash."""
    rows = []
    for e in reversed(entries):
        result = _entry_result(e)
        rows.append({"id": e["id"], "iso": str(e["collected_at"]), "date": _dt(e["collected_at"], True),
                     "ref": str(e.get("spec") or e.get("check") or e.get("dataset") or ""),
                     "what": "Dataset snapshot" if result == "snapshot" else _what(ctx.catalog, e)[:160],
                     "source": str(e.get("source") or ""), "hash": str(e.get("sha256") or "")[:12],
                     "result": result, "word": _ENTRY_WORDS.get(result, result)})
    n = len(rows)
    headline = ("No evidence has been collected yet." if n == 0 else "One evidence entry is open to you." if n == 1
                else f"{_count_word(n)} evidence entries are open to you.")
    return {"rows": rows, "headline": headline, "generated": _generated(p.now())}


def _sla_words(sla: str) -> str:
    text = re.sub(r"\b(\d+)d\b", lambda m: f"{m[1]} day{'' if m[1] == '1' else 's'}", sla)
    return text[:1].upper() + text[1:]


def audits_page(p: Portal, items: list[dict], ctx) -> dict:
    """Audit engagements and their PBC (provided-by-client) requests. `items`: [{audit, rows: trustkit.audits.pbc_rows}]
    as the route builds them. A request counts as provided once it is provided or accepted (as in the PBC export)."""
    out, done, total = [], 0, 0
    for it in items:
        rows = [{**r, "due_text": _dt(r["due"], True), "sla_text": _sla_words(r["sla"]),
                 "evidence": [x for x in r["evidence_ids"].split(", ") if x]} for r in it["rows"]]
        provided = sum(1 for r in rows if r["status"] in ("provided", "accepted"))
        out.append({**_engagement(it["audit"], ctx.catalog), "rows": rows, "provided": provided})
        done, total = done + provided, total + len(rows)
    if not out:
        headline = "No audit engagements are recorded."
    elif len(out) == 1:
        headline = f"{out[0]['id']}: {done} of {total} {_plural(total, 'request', 'requests')} provided."
    else:
        headline = (f"{_count_word(len(out))} audit engagements: {done} of {total} "
                    f"{_plural(total, 'request', 'requests')} provided.")
    return {"engagements": out, "headline": headline, "generated": _generated(p.now())}


# ------------------------------------------------------------------ vendor: own questionnaires
def vendor_list_page(p: Portal, uid: int) -> dict:
    """The signed-in vendor's own invitations (the same filter as today: user_id = the signed-in person), newest first,
    with how many of the questionnaire's questions each has answered. One query: the answered question ids come with
    each invitation (an answer to a question the questionnaire no longer has does not count)."""
    qs = content.questionnaires(p)
    rows = []
    for r in p.db.q("SELECT i.*, json_group_array(a.question_id) AS answered_ids FROM vendor_invites i "
                    "LEFT JOIN vendor_answers a ON a.invite_id = i.id WHERE i.user_id=? GROUP BY i.id ORDER BY i.id DESC",
                    (uid,)):
        q = qs.get(r["questionnaire_id"])
        total = len(q.all_questions()) if q else 0
        ids = {x.id for x in q.all_questions()} if q else set()
        answered = sum(1 for a in set(json.loads(r["answered_ids"] or "[]")) if a in ids)
        rows.append({"id": r["id"], "title": q.title if q else r["questionnaire_id"], "vendor": r["vendor_name"],
                     "status": "submitted" if r["status"] == "submitted" else "draft", "answered": answered,
                     "total": total, "cls": meter_width(answered, total), "sent_on": _dt(r["created_at"], True),
                     "submitted_on": _dt(r["submitted_at"], True)})
    waiting = sum(1 for r in rows if r["status"] != "submitted")
    if not rows:
        headline = "No questionnaires have been sent to you."
    elif waiting:
        headline = (f"{_count_word(waiting)} {_plural(waiting, 'questionnaire is', 'questionnaires are')} "
                    "waiting for your answers.")
    else:
        headline = "Your questionnaire is submitted." if len(rows) == 1 else f"All {len(rows)} of your questionnaires are submitted."
    return {"rows": rows, "headline": headline}


def vendor_form_page(inv: dict, q, ans: dict, max_text: int) -> dict:
    """The vendor's questionnaire: sections with their questions (type, options, saved answer, hint), progress and the
    headline. Locked (read-only) once submitted, as the route decides today."""
    sections, total, answered = [], 0, 0
    for k, s in enumerate(q.sections, start=1):
        items = [{"id": x.id, "text": x.text, "type": x.type, "options": list(x.options or []), "answer": ans.get(x.id),
                  "hint": f"Up to {max_text:,} characters." if x.type == "text" else ""} for x in s.questions]
        got = sum(1 for x in items if x["answer"] is not None)
        sections.append({"id": f"s{k}", "title": s.title, "questions": items, "answered": got, "total": len(items)})
        total, answered = total + len(items), answered + got
    locked = inv["status"] == "submitted"
    on = _dt(inv["submitted_at"], True)
    if locked:
        day = date_text(inv["submitted_at"], True)
        headline = f"You submitted this questionnaire on {day}." if day else "You submitted this questionnaire."
    elif total and answered >= total:
        headline = f"All {total} questions are answered."
    else:
        headline = f"You have answered {answered} of {total} {_plural(total, 'question', 'questions')}."
    return {"sections": sections, "answered": answered, "total": total, "cls": meter_width(answered, total),
            "headline": headline, "locked": locked, "submitted_on": on, "sent_on": _dt(inv["created_at"], True),
            "max_text": max_text}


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


def nav_current(role: str | None, path: str) -> tuple[str, bool]:
    """(href of the nav link to mark, True when the page is exactly that link's page). A sub-page keeps its section marked
    (aria-current="true"; the exact page gets "page"), by the longest matching link address. An admin's review page
    belongs to the masthead's Reviews. The sign-in steps mark nothing: the step indicator on those pages says where you are.
    """
    if role is None and path.startswith("/login/"):
        return "", False
    if role == "admin" and path.startswith("/reviews/"):
        return "/admin/campaigns", False
    links, own = nav_links(role)
    best = ""
    for href, _label, _key in links + own:
        if (path == href or (href != "/" and path.startswith(href + "/"))) and len(href) > len(best):
            best = href
    return best, best == path
