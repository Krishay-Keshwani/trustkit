"""Unified Commitments: what each customer contract, DPA, SLA or certification promise requires, mapped to controls.

Register: commitments/register.yaml in the client folder (never shared between clients). The report flags
active commitments whose mapped controls are failing, stale or missing evidence, and the monitor hook names
the commitments put at risk by a control that broke in this run. Counterparties are organisations; owners
are roles. Email addresses are rejected.
"""
from __future__ import annotations

from collections import Counter
from datetime import date, datetime
from pathlib import Path
from typing import Literal

from pydantic import Field

from .regutil import Strict, add_months, dump_yaml, load_register, md_table, today_of
from .status import compute

BAD_STATUSES = {"fail", "error", "stale", "no-evidence"}
GOOD_STATUSES = {"pass", "manual-ok", "not-applicable", "n/a"}


class Commitment(Strict):
    id: str
    counterparty: str                       # organisation, e.g. a customer or regulator
    source: Literal["msa", "dpa", "sla", "order-form", "security-addendum", "rfp", "certification", "regulation", "other"]
    document: str                           # name/version of the agreement; never the file itself
    clause: str | None = None
    summary: str                            # the obligation in one sentence
    controls: list[str] = Field(default_factory=list)
    owner_role: str
    effective_date: date | None = None
    renewal_date: date | None = None
    status: Literal["active", "expired", "draft"] = "active"


class CommitmentRegister(Strict):
    commitments: list[Commitment] = Field(default_factory=list)


def register_path(client_dir: Path) -> Path:
    return Path(client_dir) / "commitments" / "register.yaml"


def load(client_dir: Path) -> CommitmentRegister:
    return load_register(register_path(client_dir), CommitmentRegister, "commitments/register.yaml")


def validate(reg: CommitmentRegister, catalog, today: date) -> tuple[list[str], list[str]]:
    errors, warnings, seen = [], [], Counter(c.id for c in reg.commitments)
    errors += [f"{i}: duplicate id" for i, n in seen.items() if n > 1]
    for c in reg.commitments:
        errors += [f"{c.id}: control {cid} is not in the catalog" for cid in c.controls if cid not in catalog.controls]
        if c.status == "active" and not c.controls:
            warnings.append(f"{c.id}: no controls mapped (nothing shows whether this promise is being kept)")
        if c.status == "active" and c.renewal_date and c.renewal_date < today:
            warnings.append(f"{c.id}: renewal date {c.renewal_date} has passed; renew or mark expired")
    return errors, warnings


def active(reg: CommitmentRegister) -> list[Commitment]:
    return [c for c in reg.commitments if c.status == "active"]


def at_risk(reg: CommitmentRegister, controls_status: dict[str, dict]) -> dict[str, list[tuple[str, str]]]:
    """commitment id -> [(control id, status)] for active commitments with a mapped control in a bad state."""
    out = {}
    for c in active(reg):
        bad = [(cid, controls_status[cid]["status"]) for cid in c.controls
               if cid in controls_status and controls_status[cid]["status"] in BAD_STATUSES]
        if bad:
            out[c.id] = bad
    return out


def by_control(reg: CommitmentRegister, control_id: str) -> list[Commitment]:
    return [c for c in active(reg) if control_id in c.controls]


def newly_broken(reg: CommitmentRegister, old: dict, new: dict) -> list[str]:
    """Monitor lines for commitments whose mapped control went from not-bad to bad in this run."""
    o, n = (old or {}).get("controls") or {}, (new or {}).get("controls") or {}
    if not o:
        return []                                        # first run: no baseline, stay silent
    broke = {cid for cid, s in n.items() if s.get("status") in BAD_STATUSES
             and cid in o and o[cid].get("status") not in BAD_STATUSES}
    lines = []
    for c in active(reg):
        hit = sorted(set(c.controls) & broke)
        if hit:
            lines.append(f"COMMITMENT {c.id} ({c.counterparty}, {c.document}) at risk: "
                         + ", ".join(f"{cid} now {n[cid]['status']}" for cid in hit))
    return lines


def build_report(c, reg: CommitmentRegister, now: datetime) -> tuple[str, int]:
    st = compute(c.catalog, c.program, c.store.entries(), now)
    flags = at_risk(reg, st["controls"])
    acts = active(reg)
    rows = [[x.id, x.counterparty, x.source, x.document + (f" ({x.clause})" if x.clause else ""), x.summary,
             ", ".join(x.controls) or "-", "AT RISK" if x.id in flags else ("on track" if x.controls else "unmapped"),
             x.owner_role, x.renewal_date or "-"] for x in acts]
    L = [f"# Commitments register: {c.program.name}", "",
         f"Generated {now:%Y-%m-%d %H:%M} UTC. Contractual and other external security/privacy commitments mapped "
         "to controls. Readiness evidence for CMP-10; not an audit opinion and not legal advice.", "",
         "## Summary", "",
         f"- Active commitments: {len(acts)} ({len(flags)} at risk, "
         f"{sum(1 for x in acts if not x.controls)} unmapped)",
         f"- Counterparties: {len({x.counterparty for x in acts})}", "",
         "## Active commitments", "",
         md_table(["ID", "Counterparty", "Source", "Document", "Obligation", "Controls", "State", "Owner", "Renewal"], rows)
         if rows else "No active commitments.", "", "## At risk", ""]
    if flags:
        names = {x.id: x for x in acts}
        L += [f"- {cid}: **at risk** ({names[cid].counterparty}): "
              + ", ".join(f"{ctl} is {s}" for ctl, s in bad) for cid, bad in sorted(flags.items())]
    else:
        L.append("No active commitment has a mapped control in fail, error, stale or no-evidence state.")
    untracked = sorted({cid for x in acts for cid in x.controls if cid not in st["controls"]})
    if untracked:
        L += ["", "Mapped controls outside this program's framework scope (status not tracked): " + ", ".join(untracked)]
    return "\n".join(L) + "\n", len(flags)


def write_template(c, now: datetime) -> Path:
    path = register_path(c.dir)
    if path.exists():
        raise FileExistsError(f"{path} already exists")
    path.parent.mkdir(exist_ok=True)
    example = CommitmentRegister(commitments=[Commitment(
        id="COM-001", counterparty="Example Customer Ltd", source="security-addendum",
        document="Example Customer MSA v1, Security Schedule", clause="s4.2",
        summary="Customer data is encrypted at rest and in transit; access is limited to named roles with MFA.",
        controls=[k for k in ("CRY-01", "IAM-01") if k in c.catalog.controls] or sorted(c.catalog.controls)[:1],
        owner_role="CTO", effective_date=today_of(now), renewal_date=add_months(today_of(now), 12), status="draft")])
    header = ("# Commitments register: security/privacy promises from contracts, DPAs, SLAs, RFPs and certifications,\n"
              "# each mapped to the controls that keep it. Counterparties are organisations; owners are roles, never\n"
              "# emails. Set status: active when signed. Then run 'trust commitments validate' and 'report'.\n")
    path.write_text(dump_yaml(example, header), encoding="utf-8", newline="\n")
    return path
