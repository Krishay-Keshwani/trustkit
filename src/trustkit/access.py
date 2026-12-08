"""Per-client limits on what the AI agent may read (program.yaml `agent_access`).

Enforced in code for every agent-facing interface built on trustkit (MCP tools, task briefs) and
stated as hard rules in each kanban task body. The agent's generic file tools are bound by those
rules plus the grc SOUL; see docs/agent-access.md for the honest limits.
"""
from __future__ import annotations

from pathlib import PurePosixPath

from .models import Program

NEVER = ("datasets/_identities.jsonl", "datasets/.salt", "portal/", ".git/")
_STATUS_ONLY = ("status/", "reports/", "policies/", "program.yaml", "engagement.md", "audits/", "kb/answer-bank.json")
_PSEUDONYMISED = _STATUS_ONLY + ("datasets/", "evidence/manifest.jsonl", "risks/", "vendors/", "privacy/",
                                 "incidents/", "campaigns/", "ai-systems/", "assets/", "commitments/", "kb/")
_FULL = _PSEUDONYMISED + ("evidence/",)
ALLOWED = {"status-only": _STATUS_ONLY, "pseudonymised": _PSEUDONYMISED, "full": _FULL}
DESCRIPTION = {
    "status-only": "readiness status, reports, the catalog and policies only; no datasets, no evidence",
    "pseudonymised": "status, policies, registers and email-free datasets (person_id), SQL exception rows "
                     "and evidence metadata; not raw evidence files",
    "full": "everything in the client folder including raw evidence files",
}


def _norm(relpath: str) -> str | None:
    p = PurePosixPath(relpath.replace("\\", "/"))
    if p.is_absolute() or ".." in p.parts:
        return None
    return p.as_posix()


def agent_may_read(program: Program, relpath: str) -> bool:
    """`relpath` is relative to the client folder."""
    p = _norm(relpath)
    if p is None or any(p == n.rstrip("/") or p.startswith(n) for n in NEVER):
        return False
    return any(p == a.rstrip("/") or p.startswith(a) for a in ALLOWED[program.agent_access])


def agent_rules(program: Program) -> str:
    level = program.agent_access
    allowed = ", ".join(ALLOWED[level])
    return (f"DATA ACCESS for this client is '{level}': {DESCRIPTION[level]}. "
            f"You may read only: {allowed}. "
            f"Never read datasets/_identities.jsonl, datasets/.salt or anything outside this client folder"
            + ("; do not open datasets/ or evidence/" if level == "status-only" else "")
            + ("; do not open files under evidence/files/" if level == "pseudonymised" else "")
            + ". Prefer `trust status --json` and `trust` commands over opening files.")
