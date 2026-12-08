"""Vendor register, due flags and the published vendor risk score. Formula: docs/vendor-score.md.

Score 0-100, higher = riskier. Pure function of the register entry and `today`; no LLM, no network.
Seven components, each shown in every output:

  data_sensitivity 0-25   tier 0-15   assurance 0-25   questionnaire 0-5
  ai_usage 0-10           breach_signals 0-10          subservice_cuec 0-10
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date as Date
from datetime import datetime
from pathlib import Path
from typing import Literal

from pydantic import Field

from .regutil import Strict, add_months, dump_yaml, load_register, md_table, today_of

AssuranceType = Literal["SOC2-T1", "SOC2-T2", "ISO27001", "ISO27701", "PCI-AOC", "questionnaire", "pentest"]
WEIGHTS = {"data_sensitivity": 25, "tier": 15, "assurance": 25, "questionnaire": 5, "ai_usage": 10,
           "breach_signals": 10, "subservice_cuec": 10}

# data_types are normalised (lowercase, spaces/underscores -> hyphen) then looked up; first match by highest weight wins.
SENSITIVITY = {
    0: {"none", "public"},
    5: {"telemetry", "metadata", "logs", "analytics", "usage", "marketing"},
    12: {"business", "confidential", "internal", "source-code", "customer-content", "contact"},
    18: {"personal", "pii", "employee", "hr", "customer-data"},
    25: {"special-category", "health", "biometric", "financial", "payment", "card", "credentials", "secrets", "children"},
}
UNRECOGNISED_SENSITIVITY = 12
PERSONAL_DATA_FLOOR = 18
TIER_POINTS = {1: 15, 2: 8, 3: 2}
AI_POINTS = {"none": 0, "uses-ai": 4, "trains-on-customer-data": 10}
SOC_MONTHS, PCI_MONTHS, QUESTIONNAIRE_MONTHS, CERT_MONTHS, BREACH_MONTHS = 12, 12, 12, 36, 24
BANDS = [(25, "Low"), (50, "Medium"), (75, "High"), (101, "Critical")]


class Assurance(Strict):
    type: AssuranceType
    period_end: Date | None = None
    issued: Date | None = None
    file: str | None = None


class BreachSignal(Strict):
    date: Date
    summary: str
    source_url: str


class Vendor(Strict):
    name: str
    service: str
    data_types: list[str] = Field(default_factory=list)
    personal_data: bool
    tier: Literal[1, 2, 3]
    subservice: Literal["carve-out", "inclusive", "none"] = "none"
    assurance: list[Assurance] = Field(default_factory=list)
    cuecs: list[str] = Field(default_factory=list)
    ai_usage: Literal["none", "uses-ai", "trains-on-customer-data"] = "none"
    breach_signals: list[BreachSignal] = Field(default_factory=list)
    next_review: Date
    owner_role: str


class VendorRegister(Strict):
    vendors: list[Vendor] = Field(default_factory=list)


@dataclass(frozen=True)
class Component:
    name: str
    points: int
    max: int
    reason: str


@dataclass(frozen=True)
class Score:
    vendor: str
    total: int
    band: str
    components: tuple[Component, ...]


@dataclass(frozen=True)
class Flag:
    vendor: str
    kind: str
    detail: str


def register_path(client_dir: Path) -> Path:
    return Path(client_dir) / "vendors" / "register.yaml"


def load(client_dir: Path) -> VendorRegister:
    return load_register(register_path(client_dir), VendorRegister, "vendors/register.yaml")


def band(total: int) -> str:
    return next(name for limit, name in BANDS if total < limit)


def _norm(s: str) -> str:
    return s.strip().lower().replace("_", "-").replace(" ", "-")


def _ref(a: Assurance) -> Date | None:
    return a.period_end if a.type.startswith("SOC2") else (a.issued or a.period_end)


def _current(a: Assurance, today: Date) -> bool:
    months = {"SOC2-T1": SOC_MONTHS, "SOC2-T2": SOC_MONTHS, "PCI-AOC": PCI_MONTHS, "ISO27001": CERT_MONTHS,
              "ISO27701": CERT_MONTHS, "questionnaire": QUESTIONNAIRE_MONTHS, "pentest": QUESTIONNAIRE_MONTHS}[a.type]
    ref = _ref(a)
    return ref is not None and ref >= add_months(today, -months)


def _sensitivity(v: Vendor) -> tuple[int, str]:
    pts, why = 0, "no data types"
    for t in v.data_types:
        n = _norm(t)
        p = next((k for k, names in SENSITIVITY.items() if n in names), UNRECOGNISED_SENSITIVITY)
        if p >= pts:
            pts, why = p, f"'{t}'" + ("" if any(n in s for s in SENSITIVITY.values()) else " (unrecognised)")
    if v.personal_data and pts < PERSONAL_DATA_FLOOR:
        pts, why = PERSONAL_DATA_FLOOR, "personal_data is true"
    return pts, why


def score(v: Vendor, today: Date) -> Score:
    comps: list[Component] = []

    def add(name: str, pts: int, reason: str) -> None:
        comps.append(Component(name, pts, WEIGHTS[name], reason))

    pts, why = _sensitivity(v)
    add("data_sensitivity", pts, why)
    add("tier", TIER_POINTS[v.tier], f"tier {v.tier}")

    attest = [a for a in v.assurance if a.type in ("SOC2-T1", "SOC2-T2", "ISO27001", "ISO27701", "PCI-AOC")]
    cur = {a.type for a in attest if _current(a, today)}
    if cur & {"SOC2-T2", "ISO27001", "PCI-AOC"}:
        add("assurance", 0, "current " + "/".join(sorted(cur & {"SOC2-T2", "ISO27001", "PCI-AOC"})))
    elif cur:
        add("assurance", 8, "current " + "/".join(sorted(cur)) + " only")
    elif attest:
        add("assurance", 18, "attestations present but none current")
    else:
        add("assurance", 25, "no SOC 2, ISO or PCI attestation")

    qs = [a for a in v.assurance if a.type in ("questionnaire", "pentest")]
    if any(_current(a, today) for a in qs):
        add("questionnaire", 0, "questionnaire or pentest within 12 months")
    elif qs:
        add("questionnaire", 3, "questionnaire or pentest older than 12 months or undated")
    else:
        add("questionnaire", 5, "no questionnaire or pentest on file")

    add("ai_usage", AI_POINTS[v.ai_usage], v.ai_usage)

    cutoff = add_months(today, -BREACH_MONTHS)
    n = sum(1 for b in v.breach_signals if b.date >= cutoff)
    add("breach_signals", 0 if n == 0 else 5 if n == 1 else 10, f"{n} signal(s) in last {BREACH_MONTHS} months")

    if v.subservice == "carve-out" and not v.cuecs:
        add("subservice_cuec", 10, "carve-out subservice orgs and no CUECs recorded")
    elif v.subservice == "carve-out":
        add("subservice_cuec", 3, "carve-out subservice orgs; CUECs recorded")
    else:
        add("subservice_cuec", 0, f"subservice: {v.subservice}")
    total = sum(c.points for c in comps)
    return Score(v.name, total, band(total), tuple(comps))


def due(vendors: list[Vendor], today: Date) -> list[Flag]:
    flags: list[Flag] = []
    for v in vendors:
        if v.tier == 1 and not v.assurance:
            flags.append(Flag(v.name, "tier-1-no-assurance", "tier 1 vendor with no assurance on file"))
        socs = [a for a in v.assurance if a.type.startswith("SOC2")]
        if socs:
            dated = [a.period_end for a in socs if a.period_end]
            if not dated:
                flags.append(Flag(v.name, "soc-report-stale", "SOC report has no period_end; cannot confirm currency"))
            elif max(dated) < add_months(today, -SOC_MONTHS):
                flags.append(Flag(v.name, "soc-report-stale",
                                  f"latest SOC report period_end {max(dated)} is over 12 months old; request a bridge letter"))
        if v.next_review < today:
            flags.append(Flag(v.name, "next-review-overdue", f"next_review {v.next_review} has passed"))
        if v.subservice == "carve-out" and not v.cuecs:
            flags.append(Flag(v.name, "carve-out-no-cuecs", "carve-out subservice organisations but no CUECs recorded"))
    return flags


def review_markdown(program_name: str, reg: VendorRegister, now: datetime) -> str:
    today = today_of(now)
    scores = [score(v, today) for v in reg.vendors]
    flags = due(reg.vendors, today)
    lines = [f"# Vendor review: {program_name}", "",
             f"Generated {now:%Y-%m-%d %H:%M} UTC. Readiness evidence for vendor risk management; not an audit opinion.",
             "Score method: docs/vendor-score.md (0-100, higher = riskier, deterministic).", "",
             "## Register", "",
             md_table(["Vendor", "Service", "Tier", "Personal data", "Data types", "Subservice", "AI usage", "Assurance",
                       "Next review", "Owner"],
                      [[v.name, v.service, v.tier, v.personal_data, ", ".join(v.data_types), v.subservice, v.ai_usage,
                        ", ".join(a.type for a in v.assurance) or "none", v.next_review, v.owner_role]
                       for v in reg.vendors]), "", "## Risk scores", ""]
    lines += [md_table(["Vendor", "Score", "Band"] + list(WEIGHTS),
                       [[s.vendor, s.total, s.band] + [f"{c.points}/{c.max}" for c in s.components]
                        for s in sorted(scores, key=lambda s: (-s.total, s.vendor))]), ""]
    for s in sorted(scores, key=lambda s: (-s.total, s.vendor)):
        lines.append(f"- {s.vendor}: " + "; ".join(f"{c.name} {c.points}/{c.max} ({c.reason})" for c in s.components))
    lines += ["", "## Due items", ""]
    lines += [f"- {f.vendor}: {f.kind}: {f.detail}" for f in flags] or ["None."]
    return "\n".join(lines) + "\n"


def write_starter(c, now: datetime) -> Path:
    path = register_path(c.dir)
    if path.exists():
        raise FileExistsError(f"{path} already exists")
    example = Vendor(name="Example Cloud Co (replace)", service="Cloud hosting", data_types=["customer-data"],
                     personal_data=True, tier=1, subservice="carve-out",
                     assurance=[Assurance(type="SOC2-T2", period_end=add_months(today_of(now), -3))],
                     cuecs=["Customer enforces MFA on admin accounts"], next_review=add_months(today_of(now), 12),
                     owner_role="Head of Operations")
    path.parent.mkdir(exist_ok=True)
    header = ("# Vendor register. Replace the example. Owners are roles, never emails.\n"
              "# data_types: public, telemetry, business, customer-data, personal, payment, health, credentials ...\n"
              "# assurance.type: SOC2-T1|SOC2-T2|ISO27001|ISO27701|PCI-AOC|questionnaire|pentest\n")
    path.write_text(dump_yaml(VendorRegister(vendors=[example]), header), encoding="utf-8", newline="\n")
    return path
