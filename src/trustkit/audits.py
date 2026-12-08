"""Audit engagements and PBC (provided-by-client) request tracking: <client>/audits/<id>.yaml.

Public functions are used by the CLI and by the portal. All take a `Ctx` (see commands/_util.py).
`provide` links *existing* evidence IDs only. Nothing here changes client systems.
"""
from __future__ import annotations

import csv
import io
import re
from datetime import date, datetime, timezone
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .reports import _cell

AuditType = Literal["soc2-type1", "soc2-type2", "iso-stage1", "iso-stage2", "iso-surveillance", "other"]
AuditStatus = Literal["planning", "fieldwork", "reporting", "closed"]
RequestStatus = Literal["open", "provided", "accepted", "rejected"]
ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
DUE_SOON_DAYS = 3


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Request(_Strict):
    id: str
    text: str = Field(min_length=3)
    controls: list[str] = Field(default_factory=list)
    due: date
    status: RequestStatus = "open"
    evidence_ids: list[str] = Field(default_factory=list)
    notes: str = ""
    provided_at: date | None = None          # optional; lets the SLA column say met/late


class Audit(_Strict):
    id: str
    framework: str
    type: AuditType
    period_start: date | None = None
    period_end: date | None = None
    firm: str
    status: AuditStatus = "planning"
    requests: list[Request] = Field(default_factory=list)

    @model_validator(mode="after")
    def _check(self):
        if not ID.match(self.id):
            raise ValueError(f"audit id {self.id!r} must match {ID.pattern}")
        if self.type == "soc2-type2" and not (self.period_start and self.period_end):
            raise ValueError("soc2-type2 audits need period_start and period_end")
        if self.period_start and self.period_end and self.period_end < self.period_start:
            raise ValueError("period_end is before period_start")
        ids = [r.id for r in self.requests]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate request ids")
        return self


# ----------------------------------------------------------------------------- storage
def _path(c, audit_id: str):
    if not ID.match(audit_id):
        raise ValueError(f"audit id {audit_id!r} must match {ID.pattern}")
    return c.dir / "audits" / f"{audit_id}.yaml"


def load_audit(c, audit_id: str) -> Audit:
    f = _path(c, audit_id)
    if not f.exists():
        raise FileNotFoundError(f"no audit {audit_id!r} for {c.slug} ({f})")
    return Audit.model_validate(yaml.safe_load(f.read_text(encoding="utf-8")))


def save_audit(c, audit: Audit) -> None:
    f = _path(c, audit.id)
    f.parent.mkdir(exist_ok=True)
    f.write_text(yaml.safe_dump(audit.model_dump(mode="json"), sort_keys=False, allow_unicode=True),
                 encoding="utf-8", newline="\n")


def list_audits(c) -> list[Audit]:
    d = c.dir / "audits"
    return [Audit.model_validate(yaml.safe_load(f.read_text(encoding="utf-8")))
            for f in sorted(d.glob("*.yaml"))] if d.exists() else []


# ----------------------------------------------------------------------------- operations
def create_audit(c, audit_id: str, framework: str, type: str, firm: str, period_start: date | None = None,
                 period_end: date | None = None, status: str = "planning") -> Audit:
    if framework not in c.program.frameworks:
        raise ValueError(f"{framework} is not in scope for {c.slug}")
    if _path(c, audit_id).exists():
        raise FileExistsError(f"audit {audit_id!r} already exists")
    a = Audit(id=audit_id, framework=framework, type=type, firm=firm, period_start=period_start,
              period_end=period_end, status=status)
    save_audit(c, a)
    return a


def _next_request_id(a: Audit) -> str:
    nums = [int(m.group(1)) for r in a.requests if (m := re.fullmatch(r"PBC-(\d+)", r.id))]
    return f"PBC-{max(nums, default=0) + 1:03d}"


def add_request(c, audit_id: str, text: str, due: date, controls: list[str] | None = None,
                request_id: str | None = None) -> Request:
    a = load_audit(c, audit_id)
    unknown = [x for x in controls or [] if x not in c.catalog.controls]
    if unknown:
        raise ValueError(f"unknown control(s): {', '.join(unknown)}")
    r = Request(id=request_id or _next_request_id(a), text=text, controls=list(controls or []), due=due)
    if any(x.id == r.id for x in a.requests):
        raise FileExistsError(f"request {r.id} already exists in {audit_id}")
    a.requests.append(r)
    save_audit(c, Audit.model_validate(a.model_dump()))
    return r


def _find(a: Audit, request_id: str) -> Request:
    for r in a.requests:
        if r.id == request_id:
            return r
    raise ValueError(f"no request {request_id!r} in audit {a.id}")


def provide(c, audit_id: str, request_id: str, evidence_ids: list[str], notes: str = "",
            today: date | None = None) -> Request:
    """Link existing evidence to a request and mark it provided. Unknown evidence IDs are rejected."""
    if not evidence_ids:
        raise ValueError("provide at least one evidence id")
    known = {e["id"] for e in c.store.entries()}
    missing = [x for x in evidence_ids if x not in known]
    if missing:
        raise ValueError(f"unknown evidence id(s): {', '.join(missing)}")
    a = load_audit(c, audit_id)
    r = _find(a, request_id)
    r.evidence_ids = list(dict.fromkeys(r.evidence_ids + evidence_ids))
    r.status = "provided"
    r.provided_at = today or datetime.now(timezone.utc).date()
    if notes:
        r.notes = notes
    save_audit(c, a)
    return r


def close_request(c, audit_id: str, request_id: str, accepted: bool = True, notes: str = "") -> Request:
    a = load_audit(c, audit_id)
    r = _find(a, request_id)
    if accepted and not r.evidence_ids:
        raise ValueError(f"{request_id} has no evidence linked; provide evidence before accepting it")
    r.status = "accepted" if accepted else "rejected"
    if notes:
        r.notes = notes
    save_audit(c, a)
    return r


# ----------------------------------------------------------------------------- PBC export
def sla_status(r: Request, today: date) -> str:
    late = (today - r.due).days
    if r.status == "open":
        if late > 0:
            return f"overdue by {late}d"
        return "due soon" if -late <= DUE_SOON_DAYS else "on track"
    if r.status == "rejected":
        return f"rework needed (overdue by {late}d)" if late > 0 else "rework needed"
    if r.provided_at is not None:
        return "met" if r.provided_at <= r.due else f"late by {(r.provided_at - r.due).days}d"
    return "responded"


def pbc_rows(a: Audit, today: date) -> list[dict]:
    return [{"id": r.id, "request": r.text, "controls": ", ".join(r.controls), "due": r.due.isoformat(),
             "status": r.status, "sla": sla_status(r, today), "evidence_ids": ", ".join(r.evidence_ids),
             "notes": r.notes} for r in sorted(a.requests, key=lambda x: (x.due, x.id))]


PBC_COLUMNS = ["id", "request", "controls", "due", "status", "sla", "evidence_ids", "notes"]


def pbc_csv(a: Audit, today: date) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=PBC_COLUMNS, lineterminator="\n")
    w.writeheader()
    w.writerows(pbc_rows(a, today))
    return buf.getvalue()


def pbc_md(c, a: Audit, today: date) -> str:
    rows = pbc_rows(a, today)
    done = sum(r["status"] in ("provided", "accepted") for r in rows)
    out = [f"# PBC list: {a.id} ({c.program.name})", "",
           f"- Framework: {a.framework}; type: {a.type}; firm: {a.firm}; status: {a.status}",
           f"- Period: {a.period_start or '-'} to {a.period_end or '-'}",
           f"- As of: {today.isoformat()}; requests: {len(rows)} ({done} provided or accepted)",
           "- Readiness tracking only; not an audit opinion.", "",
           "| ID | Request | Controls | Due | Status | SLA | Evidence | Notes |", "|---|---|---|---|---|---|---|---|"]
    for r in rows:
        out.append(f"| {r['id']} | {_cell(r['request'])} | {r['controls'] or '-'} | {r['due']} | {r['status']} "
                   f"| {r['sla']} | {r['evidence_ids'] or '-'} | {_cell(r['notes'])} |")
    return "\n".join(out) + "\n"


def export_pbc(c, audit_id: str, today: date | None = None) -> dict:
    """Write pbc/<audit>-pbc-<date>.{md,csv}. Returns relative paths."""
    today = today or datetime.now(timezone.utc).date()
    a = load_audit(c, audit_id)
    d = c.dir / "pbc"
    d.mkdir(exist_ok=True)
    stem = f"{a.id}-pbc-{today:%Y%m%d}"
    (d / f"{stem}.md").write_text(pbc_md(c, a, today), encoding="utf-8", newline="\n")
    (d / f"{stem}.csv").write_text(pbc_csv(a, today), encoding="utf-8", newline="\n")
    return {"md": f"pbc/{stem}.md", "csv": f"pbc/{stem}.csv"}
