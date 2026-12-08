"""AI systems register: <client>/ai-systems/register.yaml (strict schema) and validation rules.

Risk tiers follow the EU AI Act vocabulary (minimal / limited / high / prohibited). The tier
describes a *use case*, not a tool; the register records the decision a human made.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

RiskTier = Literal["minimal", "limited", "high", "prohibited"]
Role = Literal["provider", "deployer"]
_ID = re.compile(r"^[a-z0-9][a-z0-9-]{1,63}$")
REGISTER_REL = Path("ai-systems") / "register.yaml"
PROPOSED_REL = Path("ai-systems") / "proposed.yaml"
EVIDENCE_SPEC = "AIG-100.M1"


class AISystem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str = Field(min_length=1)
    vendor: str = Field(min_length=1)
    model: str | None = None
    purpose: str = Field(min_length=3)
    data_shared: list[str] = Field(default_factory=list)
    personal_data: bool
    risk_tier: RiskTier
    role: Role
    approved_by: str | None = None
    approved_at: date | None = None
    review_due: date | None = None
    human_oversight: str | None = None

    @field_validator("id")
    @classmethod
    def _id(cls, v: str) -> str:
        if not _ID.match(v):
            raise ValueError("id must be lowercase kebab-case (2-64 chars)")
        return v


class AIRegister(BaseModel):
    model_config = ConfigDict(extra="forbid")

    systems: list[AISystem] = Field(default_factory=list)

    @model_validator(mode="after")
    def _unique(self) -> "AIRegister":
        seen: set[str] = set()
        for s in self.systems:
            if s.id in seen:
                raise ValueError(f"duplicate system id {s.id!r}")
            seen.add(s.id)
        return self


@dataclass(frozen=True)
class Finding:
    level: Literal["ERROR", "WARN"]
    system: str
    message: str

    def __str__(self) -> str:
        return f"{self.level} ai:{self.system}: {self.message}"


def load_register(client_dir: Path) -> AIRegister:
    f = Path(client_dir) / REGISTER_REL
    if not f.exists():
        raise FileNotFoundError(f"{f} missing (create it with 'systems: []' or see docs/endpoint-and-discovery.md)")
    data = yaml.safe_load(f.read_text(encoding="utf-8")) or {"systems": []}
    return AIRegister.model_validate(data)


def validate_register(reg: AIRegister, today: date | None = None) -> list[Finding]:
    today = today or date.today()
    out: list[Finding] = []
    for s in reg.systems:
        if s.risk_tier == "prohibited":
            out.append(Finding("ERROR", s.id, "risk tier is 'prohibited': the system must not be in use; remove or re-assess"))
        if s.risk_tier == "high" and not (s.human_oversight or "").strip():
            out.append(Finding("ERROR", s.id, "high-risk system has no human_oversight measure recorded"))
        if s.review_due is None:
            out.append(Finding("WARN", s.id, "no review_due date"))
        elif s.review_due < today:
            out.append(Finding("ERROR", s.id, f"review overdue since {s.review_due.isoformat()}"))
        if not s.approved_by or s.approved_at is None:
            out.append(Finding("WARN", s.id, "not approved (approved_by and approved_at are both required)"))
        if s.personal_data and not s.data_shared:
            out.append(Finding("WARN", s.id, "personal_data is true but data_shared is empty"))
    return out


def dump_register(reg: AIRegister) -> str:
    return yaml.safe_dump(reg.model_dump(mode="json"), sort_keys=False, allow_unicode=True)
