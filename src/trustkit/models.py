"""Typed schemas for catalog files and client program files."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

Frequency = Literal["continuous", "daily", "weekly", "monthly", "quarterly", "annual", "event"]
Connector = Literal["aws", "gcp", "github", "azure"]
DatasetName = Literal["people", "accounts", "devices", "repos", "changes", "findings",
                      "incidents", "apps", "training", "bgv", "vendors_discovered"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ----------------------------------------------------------------------------- catalog
class Framework(_Strict):
    id: str
    name: str
    version: str
    source_url: str
    license_note: str = ""
    category: str = "security"            # security | privacy | ai | financial | sector | contract | quality
    jurisdiction: str = "global"          # global | IN | EU | US | UK | AU | ...
    verified: bool = False                # True once requirement list checked against the official text
    requirements: dict[str, str]          # requirement id -> short title (paraphrased for licensed standards)


class Mapping(_Strict):
    framework: str
    map: dict[str, list[str]]             # control id -> requirement ids


class EvidenceSpec(_Strict):
    id: str                               # "<CONTROL>.<A|M><n>", e.g. IAM-01.A1
    description: str
    kind: Literal["automated", "manual"]
    check: str | None = None              # required when kind == automated (CLI check or SQL check id)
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


class SqlCheck(_Strict):
    id: str                               # sql.<area>.<name>
    title: str
    requires: list[DatasetName]
    query: str                            # SELECT returning exception rows
    expect: Literal["no_rows", "some_rows"] = "no_rows"


class HttpAuth(_Strict):
    type: Literal["bearer", "header", "basic"]
    header: str = "Authorization"
    prefix: str = "Bearer "


class HttpRequest(_Strict):
    method: Literal["GET", "POST"] = "GET"
    path: str                             # may use {settings.x}
    params: dict[str, str] = Field(default_factory=dict)
    graphql: str | None = None            # POST allowed only for a GraphQL *query*


class Paginate(_Strict):
    type: Literal["none", "link_header", "cursor", "page", "next_url"] = "none"
    cursor_path: str | None = None        # JMESPath to the next cursor (cursor) or next URL (next_url)
    cursor_param: str | None = None
    page_param: str | None = None
    max_pages: int = Field(default=50, ge=1, le=1000)


class DatasetSpec(_Strict):
    name: DatasetName
    request: HttpRequest
    paginate: Paginate = Field(default_factory=Paginate)
    records: str                          # JMESPath to the list of records in one page
    fields: dict[str, str]                # normalized field -> JMESPath within a record
    constants: dict[str, Any] = Field(default_factory=dict)


class ConnectorSpec(_Strict):
    id: str
    title: str
    category: Literal["identity", "hris", "mdm", "code", "ticketing", "cloud", "security",
                      "communication", "bgv", "lms", "finance", "other"]
    base_url: str                         # https://{settings.domain}
    allowed_host_suffix: str              # requests to any other host are refused
    auth: HttpAuth
    settings_required: list[str] = Field(default_factory=list)
    datasets: list[DatasetSpec]
    docs_url: str = ""


# ----------------------------------------------------------------------------- client program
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


class Integration(_Strict):
    secret_env: str                       # NAME of the env var holding the API token
    settings: dict[str, str] = Field(default_factory=dict)


class Zone(_Strict):
    id: str                               # lowercase id, e.g. "eu-entity"
    name: str
    systems: Systems = Field(default_factory=Systems)


class Exclusion(_Strict):
    control: str
    reason: str = Field(min_length=10)    # forces a real justification (ISO SoA needs it)


class Program(_Strict):
    slug: str
    name: str
    frameworks: list[str] = Field(min_length=1)
    systems: Systems = Field(default_factory=Systems)        # the default ("main") zone
    zones: list[Zone] = Field(default_factory=list)          # additional entities / environments
    integrations: dict[str, Integration] = Field(default_factory=dict)
    exclusions: list[Exclusion] = Field(default_factory=list)
    redact_emails: bool = False
    pseudonymize: bool = True             # datasets store person_id = HMAC(salt, email), not emails
    regulators: list[str] = Field(default_factory=list)      # e.g. ["cert-in"] enables regulator clocks
    # What the AI agent may read for this client (decided per client):
    #   status-only   - status/reports/catalog/approved policies only
    #   pseudonymised - + email-free datasets, SQL exception rows, evidence metadata (default)
    #   full          - + raw evidence files. Identity map and salt are never readable at any level.
    agent_access: Literal["status-only", "pseudonymised", "full"] = "pseudonymised"
    sla: dict[str, int] = Field(default_factory=lambda: {"critical": 15, "high": 30, "medium": 90, "low": 180})


# Normalised dataset contract: column -> DuckDB type. SQL checks always see every column
# (missing ones are added as typed NULLs); CSV imports coerce values to these types.
V, B, I = "VARCHAR", "BOOLEAN", "BIGINT"
DATASET_SCHEMA: dict[str, dict[str, str]] = {
    "people": {"person_id": V, "status": V, "start_date": V, "end_date": V, "department": V, "manager_id": V,
               "employment_type": V, "location": V, "source": V},
    "accounts": {"system": V, "person_id": V, "username": V, "status": V, "is_admin": B, "mfa": B,
                 "last_login": V, "source": V},
    "devices": {"device_id": V, "person_id": V, "os": V, "os_version": V, "encrypted": B, "screen_lock": B,
                "antimalware": B, "firewall": B, "auto_update": B, "last_seen": V, "source": V},
    "repos": {"system": V, "repo": V, "default_branch": V, "protected": B, "required_reviews": I,
              "visibility": V, "source": V},
    "changes": {"system": V, "repo": V, "change_id": V, "author": V, "approvers": "VARCHAR[]", "approvals": I,
                "merged_at": V, "ticket_ref": V, "source": V},
    "findings": {"finding_id": V, "source": V, "severity": V, "title": V, "asset": V, "status": V,
                 "opened_at": V, "closed_at": V},
    "incidents": {"incident_id": V, "severity": V, "title": V, "status": V, "detected_at": V, "resolved_at": V,
                  "reported_to_regulator_at": V, "source": V},
    "apps": {"app": V, "vendor": V, "users": I, "category": V, "is_ai": B, "first_seen": V, "source": V},
    "training": {"person_id": V, "module": V, "completed_at": V, "score": I, "source": V},
    "bgv": {"person_id": V, "provider": V, "completed_at": V, "result": V, "source": V},
    "vendors_discovered": {"vendor": V, "app": V, "evidence": V, "users": I, "first_seen": V, "source": V},
}
