"""Incident register with regulator notification clocks: <client>/incidents/register.yaml.

Clocks (measured from ``detected_at``; times are UTC):

* cert-in      report within 6 hours of detection (CERT-In Directions of 28 Apr 2022).
* dpdp-board   (DPDP Rules 2025) intimation "without delay" (no fixed hour count, so it is flagged ``asap`` until
               ``reported_at`` is set) plus a detailed report within 72 hours (``detailed_report_at``).
* gdpr-sa      personal data breach: notify the supervisory authority within 72 hours of becoming aware.
* sec          Form 8-K Item 1.05 is due 4 *business* days after a materiality determination. APPROXIMATED here as
               4 calendar days from detection, which can only be stricter than the rule; adjust ``reported_at``
               tracking manually where the materiality date matters.
* other        no clock; listed as ``no-clock``.

Only regulators with ``required: true`` produce obligations. This module records and evaluates; it never
contacts a regulator. It is readiness tooling, not legal advice.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .redact import redact

Severity = Literal["sev1", "sev2", "sev3", "sev4"]
RegulatorName = Literal["cert-in", "dpdp-board", "gdpr-sa", "sec", "other"]
CLOCK_HOURS: dict[str, int | None] = {"cert-in": 6, "dpdp-board": 72, "gdpr-sa": 72, "sec": 4 * 24, "other": None}
CLOCK_RULES = {
    "cert-in": "report within 6 hours of detection",
    "dpdp-board": "intimation without delay (no fixed deadline, flagged asap) plus detailed report within 72 hours",
    "gdpr-sa": "notify supervisory authority within 72 hours of detection (personal data breach)",
    "sec": "4 business days after materiality determination; approximated as 4 calendar days from detection",
    "other": "no deadline tracked",
}
SPEC = "INC-96.M1"
ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


def _utc(v):
    if isinstance(v, datetime) and v.tzinfo is None:
        return v.replace(tzinfo=timezone.utc)
    return v.astimezone(timezone.utc) if isinstance(v, datetime) else v


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RegulatorReport(_Strict):
    name: RegulatorName
    required: bool = True
    reported_at: datetime | None = None
    detailed_report_at: datetime | None = None      # dpdp-board only: the 72h detailed report

    @field_validator("reported_at", "detailed_report_at")
    @classmethod
    def _tz(cls, v):
        return _utc(v)

    @model_validator(mode="after")
    def _detailed_only_dpdp(self):
        if self.detailed_report_at and self.name != "dpdp-board":
            raise ValueError("detailed_report_at applies to dpdp-board only")
        return self


class Incident(_Strict):
    id: str
    title: str = Field(min_length=3)
    severity: Severity
    detected_at: datetime
    contained_at: datetime | None = None
    resolved_at: datetime | None = None
    personal_data_breach: bool = False
    regulators: list[RegulatorReport] = Field(default_factory=list)
    customers_notified_at: datetime | None = None
    root_cause: str | None = None
    lessons: str | None = None

    @field_validator("detected_at", "contained_at", "resolved_at", "customers_notified_at")
    @classmethod
    def _tz(cls, v):
        return _utc(v)

    @model_validator(mode="after")
    def _check(self):
        if not ID.match(self.id):
            raise ValueError(f"incident id {self.id!r} must match {ID.pattern}")
        names = [r.name for r in self.regulators]
        if len(names) != len(set(names)):
            raise ValueError("a regulator may be listed once per incident")
        for label, t in (("contained_at", self.contained_at), ("resolved_at", self.resolved_at)):
            if t and t < self.detected_at:
                raise ValueError(f"{label} is before detected_at")
        return self


class Register(_Strict):
    incidents: list[Incident] = Field(default_factory=list)

    @model_validator(mode="after")
    def _unique(self):
        ids = [i.id for i in self.incidents]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate incident ids")
        return self


# ----------------------------------------------------------------------------- storage
def _path(c):
    return c.dir / "incidents" / "register.yaml"


def load_register(c) -> Register:
    f = _path(c)
    if not f.exists():
        return Register()
    return Register.model_validate(yaml.safe_load(f.read_text(encoding="utf-8")) or {})


def save_register(c, reg: Register) -> None:
    f = _path(c)
    f.parent.mkdir(exist_ok=True)
    f.write_text(yaml.safe_dump(Register.model_validate(reg.model_dump()).model_dump(mode="json"), sort_keys=False,
                                allow_unicode=True), encoding="utf-8", newline="\n")


def _get(reg: Register, incident_id: str) -> Incident:
    for i in reg.incidents:
        if i.id == incident_id:
            return i
    raise ValueError(f"no incident {incident_id!r}")


def _next_id(reg: Register, detected_at: datetime) -> str:
    prefix = f"IR-{detected_at.year}-"
    nums = [int(i.id[len(prefix):]) for i in reg.incidents if i.id.startswith(prefix) and i.id[len(prefix):].isdigit()]
    return f"{prefix}{max(nums, default=0) + 1:03d}"


def default_regulators(program_regulators: list[str], personal_data_breach: bool) -> list[RegulatorReport]:
    """program.regulators enables clocks: cert-in always; dpdp-board and gdpr-sa only for personal data breaches.
    sec and other are never added automatically (materiality is a human decision)."""
    out = []
    for name in program_regulators:
        if name == "cert-in" or (name in ("dpdp-board", "gdpr-sa") and personal_data_breach):
            out.append(RegulatorReport(name=name, required=True))
    return out


# ----------------------------------------------------------------------------- operations
def add_incident(c, title: str, severity: str, detected_at: datetime, *, incident_id: str | None = None,
                 contained_at=None, resolved_at=None, personal_data_breach: bool = False,
                 regulators: list[RegulatorReport] | None = None, auto_regulators: bool = True,
                 customers_notified_at=None, root_cause=None, lessons=None) -> Incident:
    reg = load_register(c)
    regs = list(regulators or [])
    if auto_regulators:
        have = {r.name for r in regs}
        regs += [r for r in default_regulators(c.program.regulators, personal_data_breach) if r.name not in have]
    inc = Incident(id=incident_id or _next_id(reg, detected_at), title=title, severity=severity,
                   detected_at=detected_at, contained_at=contained_at, resolved_at=resolved_at,
                   personal_data_breach=personal_data_breach, regulators=regs,
                   customers_notified_at=customers_notified_at, root_cause=root_cause, lessons=lessons)
    reg.incidents.append(inc)
    save_register(c, Register.model_validate(reg.model_dump()))
    return inc


def record_report(c, incident_id: str, regulator: str, at: datetime, detailed: bool = False) -> Incident:
    reg = load_register(c)
    inc = _get(reg, incident_id)
    entry = next((r for r in inc.regulators if r.name == regulator), None)
    if entry is None:
        entry = RegulatorReport(name=regulator, required=True)
        inc.regulators.append(entry)
    if detailed:
        if regulator != "dpdp-board":
            raise ValueError("--detailed applies to dpdp-board only")
        entry.detailed_report_at = _utc(at)
    else:
        entry.reported_at = _utc(at)
    save_register(c, reg)
    return inc


def update_incident(c, incident_id: str, **fields) -> Incident:
    allowed = {"contained_at", "resolved_at", "customers_notified_at", "root_cause", "lessons"}
    bad = set(fields) - allowed
    if bad:
        raise ValueError(f"cannot update {', '.join(sorted(bad))}")
    reg = load_register(c)
    inc = _get(reg, incident_id)
    for k, v in fields.items():
        if v is not None:
            setattr(inc, k, v)
    save_register(c, reg)        # re-validates
    return inc


# ----------------------------------------------------------------------------- clocks
def _item(inc: Incident, name: str, obligation: str, due: datetime | None, done: datetime | None,
          now: datetime) -> dict:
    if due is None:                       # "without delay" or no clock
        state = "on-time" if done else ("asap" if name == "dpdp-board" else "no-clock")
        delta = None
    elif done:
        state = "on-time" if done <= due else "late"
        delta = (done - due).total_seconds() / 3600
    else:
        state = "overdue" if now > due else "pending"
        delta = (now - due).total_seconds() / 3600       # positive when overdue
    return {"incident": inc.id, "title": inc.title, "regulator": name, "obligation": obligation,
            "due_at": due.isoformat(timespec="seconds") if due else None,
            "done_at": done.isoformat(timespec="seconds") if done else None, "state": state,
            "hours_over": round(delta, 1) if delta is not None else None}


def clocks(inc: Incident, now: datetime) -> list[dict]:
    out = []
    for r in inc.regulators:
        if not r.required:
            continue
        hours = CLOCK_HOURS[r.name]
        if r.name == "dpdp-board":
            out.append(_item(inc, r.name, "intimation (without delay)", None, r.reported_at, now))
            out.append(_item(inc, r.name, "detailed report (72h)", inc.detected_at + timedelta(hours=hours),
                             r.detailed_report_at, now))
        elif hours is None:
            out.append(_item(inc, r.name, "report", None, r.reported_at, now))
        else:
            out.append(_item(inc, r.name, f"report ({hours}h)", inc.detected_at + timedelta(hours=hours),
                             r.reported_at, now))
    return out


def all_clocks(reg: Register, now: datetime) -> list[dict]:
    return [x for i in reg.incidents for x in clocks(i, now)]


def due_items(reg: Register, now: datetime, include_done: bool = False) -> list[dict]:
    """Open obligations (overdue first, then by deadline). `include_done` adds on-time/late history."""
    open_states = {"overdue", "pending", "asap"}
    items = [x for x in all_clocks(reg, now) if include_done or x["state"] in open_states]
    order = {"overdue": 0, "asap": 1, "pending": 2, "late": 3, "on-time": 4, "no-clock": 5}
    return sorted(items, key=lambda x: (order[x["state"]], x["due_at"] or "", x["incident"]))


def describe(x: dict) -> str:
    s = f"{x['incident']} {x['regulator']} {x['obligation']}: {x['state']}"
    if x["due_at"]:
        s += f", due {x['due_at']}"
    if x["state"] == "overdue":
        s += f" (overdue by {x['hours_over']}h)"
    elif x["state"] == "pending":
        s += f" ({-x['hours_over']}h left)"
    elif x["state"] == "late":
        s += f" (reported {x['hours_over']}h late)"
    return s


# ----------------------------------------------------------------------------- export
def _status(i: Incident) -> str:
    return "resolved" if i.resolved_at else "contained" if i.contained_at else "open"


def dataset_rows(reg: Register) -> list[dict]:
    """Rows for the 'incidents' dataset. reported_to_regulator_at is the CERT-In report time (see CONTRACTS)."""
    def iso(t):
        return t.isoformat(timespec="seconds") if t else None

    rows = []
    for i in sorted(reg.incidents, key=lambda x: (x.detected_at, x.id)):
        by = {r.name: r for r in i.regulators}
        cert = by.get("cert-in")
        rows.append({
            "incident_id": i.id, "severity": i.severity, "title": i.title, "status": _status(i),
            "detected_at": iso(i.detected_at), "resolved_at": iso(i.resolved_at),
            "reported_to_regulator_at": iso(cert.reported_at) if cert else None,
            "contained_at": iso(i.contained_at), "personal_data_breach": i.personal_data_breach,
            "customers_notified_at": iso(i.customers_notified_at),
            "cert_in_required": bool(cert and cert.required),
            "cert_in_due_at": iso(i.detected_at + timedelta(hours=6)) if cert and cert.required else None,
            "dpdp_board_reported_at": iso(by["dpdp-board"].reported_at) if "dpdp-board" in by else None,
            "gdpr_sa_reported_at": iso(by["gdpr-sa"].reported_at) if "gdpr-sa" in by else None,
            "sec_reported_at": iso(by["sec"].reported_at) if "sec" in by else None})
    return rows


def export_register(c, now: datetime | None = None) -> dict:
    """Write the register as dataset 'incidents' (when it has incidents) and as INC-96.M1 evidence."""
    import json

    from .datasets import write_snapshot

    now = now or datetime.now(timezone.utc)
    reg = load_register(c)
    snap = None
    if reg.incidents:                 # an empty JSONL file would break SQL checks, so no snapshot for 0 incidents
        snap = write_snapshot(c.dir, c.store, c.program, "incidents", "register", dataset_rows(reg), now=now,
                              method=f"incident register export ({len(reg.incidents)} incidents)")
    cl = all_clocks(reg, now)
    body = {"generated_at": now.isoformat(timespec="seconds"), "client": c.slug,
            "incident_count": len(reg.incidents), "clock_rules": CLOCK_RULES,
            "overdue": [x for x in cl if x["state"] == "overdue"],
            "late": [x for x in cl if x["state"] == "late"],
            "regulator_clocks": cl,
            "incidents": reg.model_dump(mode="json")["incidents"],
            "note": "Readiness record of regulator notification timing; not legal advice or an audit opinion."}
    text = redact(json.dumps(body, indent=2, sort_keys=True), mask_emails=c.program.redact_emails)
    ev = c.store.add_bytes(text.encode("utf-8"), name="incident-register.json", now=now, meta={
        "source": "incident-register", "spec": SPEC, "records": len(reg.incidents),
        "method": "trust incident export (register + regulator clock evaluation)"})
    return {"evidence": ev, "snapshot": snap, "overdue": len(body["overdue"]), "late": len(body["late"])}
