"""ISO/IEC 27001:2022 Statement of Applicability (SoA) generator.

One row per Annex A control (the 93 requirement ids starting with ``A.``). Applicability, justification and
implementation status are derived deterministically from the control mappings, ``program.exclusions`` and
``trustkit.status.compute``. This is a readiness document, not an audit opinion.
"""
from __future__ import annotations

import csv
import io
from datetime import datetime, timezone

from .redact import redact
from .reports import _cell
from .status import compute

FRAMEWORK = "iso27001-2022"
SPEC = "GOV-95.M1"
COLUMNS = ["control", "title", "applicable", "justification", "status"]


def annex_a_rows(catalog, program, status: dict) -> list[dict]:
    if FRAMEWORK not in status["frameworks"]:
        raise ValueError(f"{FRAMEWORK} is not in scope for {program.slug}; add it to program.yaml frameworks")
    reasons = {x.control: x.reason for x in program.exclusions}
    rows = []
    for rid, req in status["frameworks"][FRAMEWORK]["requirements"].items():
        if not rid.startswith("A."):
            continue
        mapped = req["controls"]
        active = [c for c in mapped if c not in reasons]
        if not mapped:
            applicable, why = "Y", "Not yet assessed"
        elif not active:
            applicable = "N"
            why = "; ".join(dict.fromkeys(reasons[c] for c in mapped))
        else:
            applicable, why = "Y", "Implemented via " + ", ".join(active)
        rows.append({"control": rid, "title": req["title"], "applicable": applicable,
                     "justification": why, "status": req["status"]})
    return rows


def soa_csv(rows: list[dict]) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=COLUMNS, lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    return buf.getvalue()


def soa_md(program, rows: list[dict], generated_at: str, chain_head: str) -> str:
    applicable = sum(r["applicable"] == "Y" for r in rows)
    out = [f"# Statement of Applicability: ISO/IEC 27001:2022 Annex A ({program.name})", "",
           f"- Generated: {generated_at}",
           f"- Annex A controls: {len(rows)} ({applicable} applicable, {len(rows) - applicable} excluded)",
           f"- Evidence chain head: `{chain_head}`",
           "- Applicability defaults to Y; a control is N only when every control mapped to it is excluded in "
           "program.yaml with a reason. Controls with no mapping are listed as 'Not yet assessed'.",
           "- Implementation status is computed from collected evidence. This is a readiness assessment, "
           "not an audit opinion.", "",
           "| Control | Title | Applicable | Justification | Implementation status |", "|---|---|---|---|---|"]
    for r in rows:
        out.append(f"| {r['control']} | {_cell(r['title'])} | {r['applicable']} | {_cell(r['justification'])} "
                   f"| {r['status']} |")
    return "\n".join(out) + "\n"


def generate_soa(c, now: datetime | None = None) -> dict:
    """Write reports/soa-<ts>.{md,csv} and register both as evidence for GOV-95.M1 (markdown last)."""
    now = now or datetime.now(timezone.utc)
    st = compute(c.catalog, c.program, c.store.entries(), now=now)
    rows = annex_a_rows(c.catalog, c.program, st)
    stamp = f"{now:%Y%m%d-%H%M%S}"
    reports = c.dir / "reports"
    reports.mkdir(exist_ok=True)
    mask = c.program.redact_emails
    csv_text = redact(soa_csv(rows), mask_emails=mask)
    (reports / f"soa-{stamp}.csv").write_text(csv_text, encoding="utf-8", newline="\n")
    md_text = redact(soa_md(c.program, rows, st["generated_at"], c.store.head()), mask_emails=mask)
    (reports / f"soa-{stamp}.md").write_text(md_text, encoding="utf-8", newline="\n")
    meta = {"source": "soa", "spec": SPEC, "method": "trust soa (generated from mappings, exclusions and status)"}
    e_csv = c.store.add_bytes(csv_text.encode("utf-8"), name=f"soa-{stamp}.csv", now=now, meta=dict(meta))
    e_md = c.store.add_bytes(md_text.encode("utf-8"), name=f"soa-{stamp}.md", now=now, meta=dict(meta))
    return {"md": f"reports/soa-{stamp}.md", "csv": f"reports/soa-{stamp}.csv", "rows": rows,
            "evidence": [e_csv["id"], e_md["id"]]}
