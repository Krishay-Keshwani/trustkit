"""Typed schemas for catalog files and client program files."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

Frequency = Literal["continuous", "daily", "weekly", "monthly", "quarterly", "annual", "event"]
Connector = Literal["aws", "gcp", "github", "azure"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Framework(_Strict):
    id: str
    name: str
    version: str
    source_url: str
    license_note: str = ""
    requirements: dict[str, str]          # requirement id -> short title


class Mapping(_Strict):
    framework: str
    map: dict[str, list[str]]             # control id -> requirement ids


class EvidenceSpec(_Strict):
    id: str                               # "<CONTROL>.<A|M><n>", e.g. IAM-01.A1
    description: str
    kind: Literal["automated", "manual"]
    check: str | None = None              # required when kind == automated
    freshness_days: int = Field(default=90, ge=1)


class Control(_Strict):
    id: str
    domain: str
    title: str
    statement: str
    frequency: Frequency
    owner_role: str
    evidence: list[EvidenceSpec]


class Assertion(_Strict):
    select: str                           # JMESPath over the command's JSON output
    op: Literal["eq", "ne", "gte", "lte", "empty", "not_empty", "all_true"]
    value: Any = None


class Check(_Strict):
    id: str
    connector: Connector
    title: str
    command: list[str]                    # argv; placeholders like {aws.region}, {item.name}
    foreach: str | None = None            # JMESPath into program.systems, e.g. github.repos
    expect: Assertion
    error_means_fail: bool = False        # non-zero exit = "fail" (e.g. 404 = not protected)


class AWSSystem(_Strict):
    profile: str
    account_id: str
    region: str = "us-east-1"


class Repo(_Strict):
    name: str
    branch: str = "main"


class GitHubSystem(_Strict):
    org: str
    token_env: str                        # NAME of the env var, never the token
    repos: list[Repo] = Field(default_factory=list)


class GCPSystem(_Strict):
    project: str
    configuration: str


class Systems(_Strict):
    aws: AWSSystem | None = None
    github: GitHubSystem | None = None
    gcp: GCPSystem | None = None


class Exclusion(_Strict):
    control: str
    reason: str = Field(min_length=10)    # forces a real justification (ISO SoA needs it)


class Program(_Strict):
    slug: str
    name: str
    frameworks: list[str] = Field(min_length=1)
    systems: Systems = Field(default_factory=Systems)
    exclusions: list[Exclusion] = Field(default_factory=list)
    redact_emails: bool = False
