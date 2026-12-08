"""Policy pack: templates -> client policies/ -> approval -> evidence; acknowledgements; review dates.

A policy is a markdown file with YAML front matter:
  id, title, version, owner_role, review_cycle_months, evidence_for: [spec ids], approved_at, approved_by
Front matter is edited line by line so the document body and any extra keys stay byte-identical.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from .client import TEMPLATES
from .regutil import add_manual_evidence, add_months, fmt_errors, reject_email_role, today_of, utcnow

_FM = re.compile(r"\A---\r?\n(.*?)\r?\n---\r?\n?(.*)\Z", re.S)
PERSON = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
ACK_LOG = "policies/acknowledgements.jsonl"


class PolicyMeta(BaseModel):
    # extra keys are allowed: templates from other streams may carry more front matter than we know.
    model_config = ConfigDict(extra="allow")
    id: str
    title: str
    version: str = "0.1"
    owner_role: str
    review_cycle_months: int = Field(default=12, ge=1, le=60)
    evidence_for: list[str] = Field(default_factory=list)
    approved_at: date | None = None
    approved_by: str | None = None

    @field_validator("version", mode="before")
    @classmethod
    def _v(cls, v):
        return str(v)


@dataclass
class Policy:
    path: Path
    meta: PolicyMeta
    text: str

    @property
    def approved(self) -> bool:
        return self.meta.approved_at is not None

    @property
    def review_due(self) -> date | None:
        return add_months(self.meta.approved_at, self.meta.review_cycle_months) if self.meta.approved_at else None


def parse_policy(path: Path) -> Policy:
    text = Path(path).read_text(encoding="utf-8")
    m = _FM.match(text)
    if not m:
        raise ValueError(f"{Path(path).name}: missing YAML front matter")
    try:
        meta = PolicyMeta.model_validate(yaml.safe_load(m.group(1)) or {})
    except (ValidationError, yaml.YAMLError) as exc:
        detail = fmt_errors(exc) if isinstance(exc, ValidationError) else "invalid YAML"
        raise ValueError(f"{Path(path).name}: {detail}") from None
    return Policy(Path(path), meta, text)


def load_policies(client_dir: Path) -> list[Policy]:
    d = Path(client_dir) / "policies"
    return [parse_policy(p) for p in sorted(d.glob("*.md"))] if d.exists() else []


def find_policy(client_dir: Path, policy_id: str) -> Policy:
    for p in load_policies(client_dir):
        if p.meta.id == policy_id:
            return p
    raise ValueError(f"unknown policy {policy_id!r}")


def init_policies(c) -> tuple[list[str], list[str]]:
    """Copy templates into <client>/policies/. Existing files are never touched. -> (created, skipped)"""
    src = TEMPLATES / "policies"
    if not src.is_dir():
        raise FileNotFoundError(f"no policy templates in {src}")
    dest = c.dir / "policies"
    dest.mkdir(exist_ok=True)
    created, skipped = [], []
    for t in sorted(src.glob("*.md")):
        target = dest / t.name
        if target.exists():
            skipped.append(t.name)
            continue
        target.write_text(t.read_text(encoding="utf-8").replace("{{COMPANY}}", c.program.name),
                          encoding="utf-8", newline="\n")
        created.append(t.name)
    return created, skipped


def _scalar(v: str) -> str:
    return json.dumps(v)          # a JSON string is a valid YAML scalar


def set_front_matter(text: str, updates: dict[str, str]) -> str:
    """Replace `key: ...` lines inside the front matter (append if absent). Values are pre-rendered."""
    m = _FM.match(text)
    if not m:
        raise ValueError("missing YAML front matter")
    head = m.group(1)
    for key, rendered in updates.items():
        pat = re.compile(rf"^{re.escape(key)}:.*$", re.M)
        head = pat.sub(lambda _m: f"{key}: {rendered}", head, count=1) if pat.search(head) else head + f"\n{key}: {rendered}"
    nl = "\r\n" if "\r\n" in text[:10] else "\n"
    return f"---{nl}{head}{nl}---{nl}{m.group(2)}"


def approve_policy(c, policy_id: str, by: str, now: datetime | None = None) -> tuple[Policy, list[dict], list[str]]:
    """Approve, bump 0.x -> 1.0, and register the policy file as manual evidence per evidence_for spec."""
    now = now or utcnow()
    reject_email_role(by, "--by")
    if not by.strip():
        raise ValueError("--by must name the approving role")
    pol = find_policy(c.dir, policy_id)
    version = pol.meta.version
    if re.match(r"^0\.", version):
        version = "1.0"
    updates = {"approved_at": f"{now:%Y-%m-%d}", "approved_by": _scalar(by.strip()), "version": _scalar(version)}
    pol.path.write_text(set_front_matter(pol.text, updates), encoding="utf-8", newline="")
    pol = parse_policy(pol.path)
    entries, warnings = [], []
    for spec in pol.meta.evidence_for:
        try:
            entries.append(add_manual_evidence(
                c, pol.text, name=f"policy-{pol.meta.id}-v{pol.meta.version}.md", spec=spec, now=now,
                method=f"policy {pol.meta.id} v{pol.meta.version} approved by {pol.meta.approved_by}",
                note=f"approved_at {pol.meta.approved_at}"))
        except ValueError as exc:
            warnings.append(f"no evidence for {spec}: {exc}")
    if not pol.meta.evidence_for:
        warnings.append(f"{pol.meta.id} has no evidence_for specs; no evidence written")
    return pol, entries, warnings


def due_policies(policies: list[Policy], today: date) -> list[tuple[str, Policy, date | None]]:
    out = []
    for p in policies:
        if not p.approved:
            out.append(("UNAPPROVED", p, None))
        elif p.review_due < today:     # type: ignore[operator]
            out.append(("OVERDUE", p, p.review_due))
    return out


def record_acknowledgements(c, policy_id: str, person_ids: list[str], now: datetime | None = None) -> dict:
    """Append acknowledgements (person_id only) and register the cumulative log as POL-01.M2 evidence."""
    now = now or utcnow()
    ids = [p.strip() for p in person_ids if p and p.strip()]
    if not ids:
        raise ValueError("no person_ids given")
    bad = [p for p in ids if not PERSON.match(p)]
    if bad:
        raise ValueError(f"{len(bad)} person_id(s) invalid; use the pseudonymous person_id, never an email")
    pol = find_policy(c.dir, policy_id)
    if not pol.approved:
        raise ValueError(f"{policy_id} is not approved; approve it before recording acknowledgements")
    log = c.dir / ACK_LOG
    rows = [json.loads(l) for l in log.read_text(encoding="utf-8").splitlines() if l.strip()] if log.exists() else []
    seen = {(r["policy_id"], r["version"], r["person_id"]) for r in rows}
    for pid in ids:
        key = (pol.meta.id, pol.meta.version, pid)
        if key not in seen:
            seen.add(key)
            rows.append({"policy_id": pol.meta.id, "version": pol.meta.version, "person_id": pid,
                         "acknowledged_at": now.isoformat(timespec="seconds")})
    log.parent.mkdir(exist_ok=True)
    log.write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in rows), encoding="utf-8", newline="\n")
    body = "policy_id,version,person_id,acknowledged_at\n" + "".join(
        f"{r['policy_id']},{r['version']},{r['person_id']},{r['acknowledged_at']}\n" for r in rows)
    return add_manual_evidence(c, body, name="policy-acknowledgements.csv", spec="POL-01.M2", now=now,
                               method="policy acknowledgement log (person_id only)",
                               note=f"{len(rows)} acknowledgements; latest for {pol.meta.id} v{pol.meta.version}")
