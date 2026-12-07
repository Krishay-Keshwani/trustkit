"""Privacy registers: RoPA, DPIA files, DSAR log. Evidence for PRV-90 (RoPA), PRV-91 (DPIA), PRV-92 (DSAR).

Registers hold no requester identity: a DSAR is an id, a type, a jurisdiction and dates. Schemas forbid extra keys.
"""
from __future__ import annotations

import re
from datetime import date as Date
from datetime import datetime, timedelta
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from .client import TEMPLATES
from .policies import _FM, _scalar, set_front_matter
from .regutil import (Strict, add_manual_evidence, add_months, dump_yaml, fmt_errors, load_register, md_table, reject_email_role,
                      today_of, utcnow)

LawfulBasis = Literal["consent", "contract", "legal-obligation", "vital-interests", "public-task", "legitimate-interests",
                      "dpdp-consent", "dpdp-legitimate-use"]
ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,40}$")
HIGH_RISK_HINTS = ("health", "biometric", "genetic", "child", "financial", "payment", "location", "special", "criminal",
                   "religio", "political", "sexual", "ethnic")

# Default response period in days by jurisdiction, and the ceiling an extension may reach.
#  gdpr: one month, extendable by two further months for complex requests (art. 12(3))
#  ccpa: 45 days, extendable once by 45 (Cal. Civ. Code 1798.130)
#  dpdp: grievance redressal period published by the fiduciary, not exceeding 90 days (DPDP Rules 2025, rule 14(3))
DEFAULT_DAYS = {"gdpr": 30, "ccpa": 45, "dpdp": 90}
CEILING_DAYS = {"gdpr": 90, "ccpa": 90, "dpdp": 90}
SOON_DAYS = 7


def privacy_dir(client_dir: Path) -> Path:
    return Path(client_dir) / "privacy"


# ----------------------------------------------------------------------------- RoPA
class Activity(Strict):
    id: str
    activity: str
    purpose: str
    lawful_basis: LawfulBasis
    data_categories: list[str] = Field(min_length=1)
    data_subjects: list[str] = Field(min_length=1)
    recipients: list[str] = Field(default_factory=list)
    transfers: list[str] = Field(default_factory=list)
    retention: str = Field(min_length=1)
    security_measures: list[str] = Field(min_length=1)
    dpia_required: bool = False

    @model_validator(mode="before")
    @classmethod
    def _id(cls, d):
        if isinstance(d, dict) and not d.get("id") and d.get("activity"):
            d = {**d, "id": re.sub(r"[^a-z0-9]+", "-", str(d["activity"]).lower()).strip("-")[:40]}
        return d


class Ropa(Strict):
    reviewed_at: Date | None = None
    activities: list[Activity] = Field(default_factory=list)


def ropa_path(client_dir: Path) -> Path:
    return privacy_dir(client_dir) / "ropa.yaml"


def load_ropa(client_dir: Path) -> Ropa:
    return load_register(ropa_path(client_dir), Ropa, "privacy/ropa.yaml")


def validate_ropa(reg: Ropa, client_dir: Path, today: Date) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    seen: set[str] = set()
    for a in reg.activities:
        if not ID.match(a.id):
            errors.append(f"{a.id}: id must be letters, digits, '-' or '_'")
        if a.id in seen:
            errors.append(f"{a.id}: duplicate id")
        seen.add(a.id)
        hints = [c for c in a.data_categories if any(h in c.lower() for h in HIGH_RISK_HINTS)]
        if hints and not a.dpia_required:
            warnings.append(f"{a.id}: high-risk data category '{hints[0]}' but dpia_required is false; confirm a DPIA is not needed")
        if a.dpia_required:
            d = dpia_status(client_dir, a.id)
            if d != "approved":
                warnings.append(f"{a.id}: DPIA required but {'missing' if d is None else 'not approved'}")
    if reg.activities and (reg.reviewed_at is None or reg.reviewed_at < add_months(today, -12)):
        warnings.append("RoPA reviewed_at is missing or older than 12 months")
    return errors, warnings


def ropa_markdown(program_name: str, reg: Ropa, now: datetime) -> str:
    rows = [[a.id, a.activity, a.purpose, a.lawful_basis, ", ".join(a.data_categories), ", ".join(a.data_subjects),
             ", ".join(a.recipients) or "-", ", ".join(a.transfers) or "-", a.retention, ", ".join(a.security_measures),
             a.dpia_required] for a in reg.activities]
    return "\n".join([
        f"# Record of processing activities: {program_name}", "",
        f"Generated {now:%Y-%m-%d %H:%M} UTC. {len(reg.activities)} activities. Readiness evidence; not an audit opinion.", "",
        md_table(["ID", "Activity", "Purpose", "Lawful basis", "Data categories", "Data subjects", "Recipients", "Transfers",
                  "Retention", "Security measures", "DPIA required"], rows), ""])


def write_starter_ropa(c, now: datetime) -> Path:
    path = ropa_path(c.dir)
    if path.exists():
        raise FileExistsError(f"{path} already exists")
    example = Activity(
        id="ROPA-01", activity="Customer account administration (example, replace)", purpose="Provide and support the service",
        lawful_basis="contract", data_categories=["name", "business contact details"], data_subjects=["customer users"],
        recipients=["Cloud hosting provider"], transfers=["none"], retention="Contract term plus 12 months",
        security_measures=["encryption at rest and in transit", "role-based access", "MFA"], dpia_required=False)
    path.parent.mkdir(parents=True, exist_ok=True)
    header = ("# Records of processing. lawful_basis: consent|contract|legal-obligation|vital-interests|public-task|\n"
              "# legitimate-interests (GDPR art 6) or dpdp-consent|dpdp-legitimate-use (India DPDP).\n"
              "# Replace the example. No personal data of individuals belongs in this file.\n")
    path.write_text(dump_yaml(Ropa(reviewed_at=today_of(now), activities=[example]), header), encoding="utf-8", newline="\n")
    return path


# ----------------------------------------------------------------------------- DPIA
def dpia_path(client_dir: Path, activity_id: str) -> Path:
    return privacy_dir(client_dir) / "dpia" / f"{activity_id}.md"


def _dpia_meta(path: Path) -> tuple[dict, str]:
    text = Path(path).read_text(encoding="utf-8")
    m = _FM.match(text)
    if not m:
        raise ValueError(f"{Path(path).name}: missing YAML front matter")
    return (yaml.safe_load(m.group(1)) or {}), text


def dpia_status(client_dir: Path, activity_id: str) -> str | None:
    p = dpia_path(client_dir, activity_id)
    if not p.exists():
        return None
    return str(_dpia_meta(p)[0].get("status", "draft"))


def new_dpia(c, activity_id: str) -> Path:
    if not ID.match(activity_id):
        raise ValueError("DPIA id must be letters, digits, '-' or '_'")
    ropa = load_ropa(c.dir) if ropa_path(c.dir).exists() else Ropa()
    act = next((a for a in ropa.activities if a.id == activity_id), None)
    if act is None:
        raise ValueError(f"{activity_id} is not an activity in privacy/ropa.yaml; add it to the RoPA first")
    path = dpia_path(c.dir, activity_id)
    if path.exists():
        raise FileExistsError(f"{path} already exists")
    path.parent.mkdir(parents=True, exist_ok=True)
    text = (TEMPLATES / "privacy" / "dpia.md").read_text(encoding="utf-8")
    for k, v in {"{{ID}}": activity_id, "{{ACTIVITY}}": act.activity.replace('"', "'"), "{{COMPANY}}": c.program.name}.items():
        text = text.replace(k, v)
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def approve_dpia(c, activity_id: str, by: str, now: datetime | None = None) -> dict:
    now = now or utcnow()
    reject_email_role(by, "--by")
    if not by.strip():
        raise ValueError("--by must name the approving role")
    path = dpia_path(c.dir, activity_id)
    if not path.exists():
        raise FileNotFoundError(f"no DPIA for {activity_id}; run 'trust privacy dpia new'")
    meta, text = _dpia_meta(path)
    if "TODO:" in text:
        raise ValueError(f"{path.name} still contains TODO: placeholders; complete the assessment before approval")
    text = set_front_matter(text, {"status": "approved", "approved_at": f"{now:%Y-%m-%d}", "approved_by": _scalar(by.strip())})
    path.write_text(text, encoding="utf-8", newline="")
    return add_manual_evidence(c, text, name=f"dpia-{activity_id}.md", spec="PRV-91.M1", now=now,
                               method=f"DPIA {activity_id} approved by {by.strip()}", note=f"approved_at {now:%Y-%m-%d}")


def dpia_rows(client_dir: Path) -> list[tuple[str, str]]:
    """(activity id, state) for DPIA files and for RoPA activities that require one."""
    rows: dict[str, str] = {}
    d = privacy_dir(client_dir) / "dpia"
    for p in sorted(d.glob("*.md")) if d.exists() else []:
        rows[p.stem] = "approved" if _dpia_meta(p)[0].get("status") == "approved" else "DRAFT"
    if ropa_path(client_dir).exists():
        for a in load_ropa(client_dir).activities:
            if a.dpia_required and a.id not in rows:
                rows[a.id] = "REQUIRED: MISSING"
            elif a.dpia_required:
                rows[a.id] += " (required)"
    return sorted(rows.items())


# ----------------------------------------------------------------------------- DSAR
class DsarRequest(Strict):
    id: str
    received_at: Date
    type: Literal["access", "correction", "erasure", "portability", "grievance", "nomination"]
    jurisdiction: Literal["gdpr", "dpdp", "ccpa"]
    due_days: int | None = Field(default=None, ge=1)
    closed_at: Date | None = None


class DsarRegister(Strict):
    requests: list[DsarRequest] = Field(default_factory=list)


def dsar_path(client_dir: Path) -> Path:
    return privacy_dir(client_dir) / "dsar.yaml"


def load_dsar(client_dir: Path) -> DsarRegister:
    p = dsar_path(client_dir)
    return load_register(p, DsarRegister, "privacy/dsar.yaml") if p.exists() else DsarRegister()


def save_dsar(client_dir: Path, reg: DsarRegister) -> Path:
    p = dsar_path(client_dir)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(dump_yaml(reg, "# Data subject request log. No requester names or contact details here.\n"),
                 encoding="utf-8", newline="\n")
    return p


def due_date(r: DsarRequest) -> Date:
    return r.received_at + timedelta(days=r.due_days or DEFAULT_DAYS[r.jurisdiction])


def state(r: DsarRequest, today: Date) -> str:
    """OPEN, DUE-SOON, OVERDUE, CLOSED, LATE (closed after the deadline)."""
    due = due_date(r)
    if r.closed_at:
        return "LATE" if r.closed_at > due else "CLOSED"
    return "OVERDUE" if today > due else "DUE-SOON" if (due - today).days <= SOON_DAYS else "OPEN"


def validate_dsar(reg: DsarRegister, today: Date) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    seen: set[str] = set()
    for r in reg.requests:
        if not ID.match(r.id):
            errors.append(f"{r.id}: id must be letters, digits, '-' or '_'")
        if r.id in seen:
            errors.append(f"{r.id}: duplicate id")
        seen.add(r.id)
        if r.received_at > today:
            errors.append(f"{r.id}: received_at {r.received_at} is in the future")
        if r.closed_at and r.closed_at < r.received_at:
            errors.append(f"{r.id}: closed_at is before received_at")
        if r.closed_at and r.closed_at > today:
            errors.append(f"{r.id}: closed_at {r.closed_at} is in the future")
        if r.due_days and r.due_days > CEILING_DAYS[r.jurisdiction]:
            errors.append(f"{r.id}: due_days {r.due_days} exceeds the {r.jurisdiction} ceiling of {CEILING_DAYS[r.jurisdiction]}")
        if r.type == "nomination" and r.jurisdiction != "dpdp":
            errors.append(f"{r.id}: nomination is a DPDP right; jurisdiction is {r.jurisdiction}")
        if r.type == "portability" and r.jurisdiction == "dpdp":
            warnings.append(f"{r.id}: DPDP has no portability right; log under another type if it is a different request")
        if r.type == "grievance" and r.jurisdiction == "ccpa":
            warnings.append(f"{r.id}: CCPA has no grievance process; confirm the type")
    return errors, warnings


def dsar_stats(reg: DsarRegister, today: Date) -> dict[str, int]:
    states = [state(r, today) for r in reg.requests]
    return {"total": len(states), "closed_on_time": states.count("CLOSED"), "closed_late": states.count("LATE"),
            "open": sum(s in ("OPEN", "DUE-SOON") for s in states), "overdue": states.count("OVERDUE")}


def dsar_markdown(program_name: str, reg: DsarRegister, now: datetime) -> str:
    today = today_of(now)
    s = dsar_stats(reg, today)
    rows = [[r.id, r.type, r.jurisdiction, r.received_at, due_date(r), r.closed_at or "-", state(r, today)]
            for r in sorted(reg.requests, key=lambda r: (r.received_at, r.id))]
    return "\n".join([
        f"# Data subject request log: {program_name}", "",
        f"Generated {now:%Y-%m-%d %H:%M} UTC. Readiness evidence; not an audit opinion.", "",
        f"Total {s['total']}; closed on time {s['closed_on_time']}; closed late {s['closed_late']}; "
        f"open {s['open']}; overdue {s['overdue']}.", "",
        "Default periods: GDPR 30 days, CCPA 45 days, DPDP 90 days (ceiling for grievance redressal). "
        "Extensions are recorded with due_days up to the ceiling.", "",
        md_table(["ID", "Type", "Jurisdiction", "Received", "Due", "Closed", "State"], rows), ""])
