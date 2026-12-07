"""Human/auditor-readable reports. Wording is 'readiness', never 'compliant'."""
from __future__ import annotations

from collections import Counter

from .catalog import Catalog
from .models import Program


def _cell(s: str) -> str:
    return s.replace("|", "\\|").replace("\n", " ")


def framework_matrix_md(catalog: Catalog, program: Program, status: dict, fw: str, chain_head: str) -> str:
    f = status["frameworks"][fw]
    counts = Counter(r["status"] for r in f["requirements"].values())
    out = [f"# {catalog.frameworks[fw].name}: readiness for {program.name}", "",
           f"- Generated: {status['generated_at']}",
           f"- Readiness: **{f['readiness']}%** of applicable requirements (unmapped requirements count as not ready)",
           "- Requirement statuses: " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())),
           f"- Evidence chain head: `{chain_head}`",
           "- This is a readiness assessment, not an audit opinion.", "",
           "## Requirements", "", "| Requirement | Title | Controls | Status |", "|---|---|---|---|"]
    for rid, r in f["requirements"].items():
        out.append(f"| {rid} | {_cell(r['title'])} | {', '.join(r['controls']) or '-'} | {r['status']} |")
    out += ["", "## Controls", "", "| Control | Title | Status | Evidence |", "|---|---|---|---|"]
    for cid in sorted({c for r in f["requirements"].values() for c in r["controls"]}):
        c = status["controls"][cid]
        ev = c.get("reason") or "; ".join(f"{sid}: {s['status']} ({s['evidence'] or 'none'})"
                                          for sid, s in c["specs"].items())
        out.append(f"| {cid} | {_cell(catalog.controls[cid].title)} | {c['status']} | {_cell(ev)} |")
    return "\n".join(out) + "\n"
