"""Risk register: schema, validation, 5x5 heat maps, treatment-effectiveness flags, starter register."""
from __future__ import annotations

from collections import Counter
from datetime import date, datetime
from pathlib import Path
from typing import Literal

from pydantic import Field

from .regutil import Strict, add_months, dump_yaml, load_register, md_table, today_of
from .status import compute

BAD_STATUSES = {"fail", "error", "stale", "no-evidence"}
Score = Field(ge=1, le=5)


class Risk(Strict):
    id: str
    title: str
    asset: str
    threat: str
    vulnerability: str | None = None
    likelihood: int = Score
    impact: int = Score
    treatment: Literal["mitigate", "accept", "transfer", "avoid"]
    controls: list[str] = Field(default_factory=list)
    residual_likelihood: int = Score
    residual_impact: int = Score
    owner_role: str
    accepted_by: str | None = None
    review_date: date
    status: Literal["open", "closed"] = "open"

    @property
    def inherent(self) -> int:
        return self.likelihood * self.impact

    @property
    def residual(self) -> int:
        return self.residual_likelihood * self.residual_impact


class RiskRegister(Strict):
    risks: list[Risk] = Field(default_factory=list)


def level(score: int) -> str:
    """1-4 Low, 5-9 Medium, 10-15 High, 16-25 Critical."""
    return "Low" if score <= 4 else "Medium" if score <= 9 else "High" if score <= 15 else "Critical"


def register_path(client_dir: Path) -> Path:
    return Path(client_dir) / "risks" / "register.yaml"


def load(client_dir: Path) -> RiskRegister:
    return load_register(register_path(client_dir), RiskRegister, "risks/register.yaml")


def validate(reg: RiskRegister, catalog, today: date) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    seen: set[str] = set()
    for r in reg.risks:
        if r.id in seen:
            errors.append(f"{r.id}: duplicate id")
        seen.add(r.id)
        for cid in r.controls:
            if cid not in catalog.controls:
                errors.append(f"{r.id}: control {cid} is not in the catalog")
        if r.residual_likelihood > r.likelihood or r.residual_impact > r.impact:
            errors.append(f"{r.id}: residual ({r.residual_likelihood}x{r.residual_impact}) exceeds inherent "
                          f"({r.likelihood}x{r.impact})")
        if r.treatment == "accept" and not (r.accepted_by or "").strip():
            errors.append(f"{r.id}: treatment 'accept' requires accepted_by (a role)")
        if r.accepted_by and "@" in r.accepted_by:
            errors.append(f"{r.id}: accepted_by must be a role, not an email address")
        if r.status == "open" and r.review_date < today:
            errors.append(f"{r.id}: review_date {r.review_date} is in the past")
        if r.treatment == "mitigate" and not r.controls:
            warnings.append(f"{r.id}: treatment 'mitigate' but no controls linked")
    return errors, warnings


def ineffective(reg: RiskRegister, controls_status: dict[str, dict]) -> dict[str, list[tuple[str, str]]]:
    """risk id -> [(control id, status)] for open risks whose linked control is fail/error/stale/no-evidence."""
    out: dict[str, list[tuple[str, str]]] = {}
    for r in reg.risks:
        if r.status != "open":
            continue
        bad = [(cid, controls_status[cid]["status"]) for cid in r.controls
               if cid in controls_status and controls_status[cid]["status"] in BAD_STATUSES]
        if bad:
            out[r.id] = bad
    return out


def heatmap(risks: list[Risk], kind: str) -> str:
    cells: dict[tuple[int, int], list[str]] = {}
    for r in risks:
        key = (r.likelihood, r.impact) if kind == "inherent" else (r.residual_likelihood, r.residual_impact)
        cells.setdefault(key, []).append(r.id)
    rows = [[str(lk)] + [", ".join(cells.get((lk, im), [])) or "-" for im in range(1, 6)] for lk in range(5, 0, -1)]
    return md_table(["Likelihood \\ Impact", "1", "2", "3", "4", "5"], rows)


def build_report(c, reg: RiskRegister, now: datetime) -> str:
    today = today_of(now)
    st = compute(c.catalog, c.program, c.store.entries(), now)
    flags = ineffective(reg, st["controls"])
    open_risks = [r for r in reg.risks if r.status == "open"]
    lines = [f"# Risk register: {c.program.name}", "",
             f"Generated {now:%Y-%m-%d %H:%M} UTC. Readiness evidence for risk management; not an audit opinion.", "",
             f"Open risks: {len(open_risks)}; closed: {len(reg.risks) - len(open_risks)}.", "",
             "Scoring: likelihood x impact (1-5 each). 1-4 Low, 5-9 Medium, 10-15 High, 16-25 Critical.", "",
             "## Inherent risk heat map (open risks)", "", heatmap(open_risks, "inherent"), "",
             "## Residual risk heat map (open risks)", "", heatmap(open_risks, "residual"), ""]
    lv = Counter(level(r.residual) for r in open_risks)
    lines += ["Residual level counts: " + ", ".join(f"{k} {lv.get(k, 0)}" for k in ("Critical", "High", "Medium", "Low")), "",
              "## Risks", ""]
    rows = []
    for r in reg.risks:
        rows.append([r.id, r.title, r.asset, f"{r.inherent} {level(r.inherent)}", r.treatment,
                     ", ".join(r.controls) or "-", f"{r.residual} {level(r.residual)}", r.owner_role,
                     r.accepted_by or "-", r.review_date, r.status])
    lines += [md_table(["ID", "Title", "Asset", "Inherent", "Treatment", "Controls", "Residual", "Owner",
                        "Accepted by", "Review", "Status"], rows), "", "## Treatment effectiveness", ""]
    if flags:
        for rid, bad in flags.items():
            lines.append(f"- {rid}: **treatment ineffective** (linked control status): "
                         + ", ".join(f"{cid} {s}" for cid, s in bad))
    else:
        lines.append("No open risk has a linked control in fail, error, stale or no-evidence state.")
    untracked = sorted({cid for r in open_risks for cid in r.controls if cid not in st["controls"]})
    if untracked:
        lines += ["", "Linked controls outside this program's framework scope (status not tracked): " + ", ".join(untracked)]
    return "\n".join(lines) + "\n"


# ----------------------------------------------------------------------------- starter register
_STARTER = [
    ("Account takeover through weak authentication", "Workforce identities and cloud consoles", "Phishing or credential stuffing",
     "Single-factor access to production or source control", 4, 5, ["IAM-01"], 2, 4, "Head of Engineering"),
    ("Excessive or stale access", "Production systems and customer data", "Insider misuse or leaver retains access",
     "Access not reviewed or revoked on time", 3, 4, ["IAM-02", "IAM-03"], 2, 3, "Head of Engineering"),
    ("Unreviewed change reaches production", "Application code and infrastructure", "Defective or malicious change",
     "Missing peer review or branch protection", 3, 4, ["CHG-01"], 2, 3, "Head of Engineering"),
    ("Unpatched vulnerability exploited", "Internet-facing services", "Opportunistic exploitation of known CVEs",
     "Patch and vulnerability management lag", 4, 4, ["VUL-01"], 2, 3, "Head of Engineering"),
    ("Customer data exposed by misconfiguration", "Cloud storage and databases", "Accidental public exposure",
     "Unencrypted or openly reachable data stores", 3, 5, ["CRY-01", "NET-01"], 2, 4, "Head of Engineering"),
    ("Data loss without a recoverable backup", "Production databases", "Deletion, corruption or provider outage",
     "Backups not configured or restore untested", 2, 5, ["BCK-01"], 1, 4, "Head of Engineering"),
    ("Third-party service breach", "Vendor-hosted customer data", "Supplier compromise",
     "Vendors not tiered or reviewed", 3, 4, ["VEN-01"], 2, 3, "Head of Operations"),
    ("Phishing or social engineering of staff", "Workforce", "Targeted phishing and pretexting",
     "Staff not trained to recognise attacks", 4, 3, ["HR-01"], 3, 2, "People Lead"),
    ("Malware or ransomware on endpoints", "Laptops and workstations", "Commodity malware or ransomware",
     "Unmanaged or unprotected devices", 3, 4, ["END-01"], 2, 3, "Head of Engineering"),
    ("Incident not detected or handled in time", "Security monitoring and response", "Any attack going unnoticed",
     "No triage owner or tested response plan", 3, 4, ["MON-01", "INC-01"], 2, 3, "Head of Engineering"),
]


def starter(now: datetime) -> RiskRegister:
    review = add_months(today_of(now), 12)
    return RiskRegister(risks=[
        Risk(id=f"R-{i:02d}", title=t, asset=a, threat=th, vulnerability=v, likelihood=l, impact=im,
             treatment="mitigate", controls=cs, residual_likelihood=rl, residual_impact=ri,
             owner_role=o, review_date=review, status="open")
        for i, (t, a, th, v, l, im, cs, rl, ri, o) in enumerate(_STARTER, start=1)])


def write_starter(c, now: datetime) -> Path:
    path = register_path(c.dir)
    if path.exists():
        raise FileExistsError(f"{path} already exists")
    path.parent.mkdir(exist_ok=True)
    header = ("# Risk register. Likelihood and impact are 1-5. Edit to fit this business; then run\n"
              "# 'trust risk validate' and 'trust risk report'. Owners are roles, never emails.\n")
    path.write_text(dump_yaml(starter(now), header), encoding="utf-8", newline="\n")
    return path
