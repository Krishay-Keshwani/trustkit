"""Read-only `trust` MCP server for one client (stdio, local only).

Tools return statuses, IDs, counts and cited text. They never return e-mail addresses, identities, or
evidence file contents, dataset rows, or the pseudonymisation salt, at any access level. The only tool that can
cause an action is `request_task`, which refuses unless the operator sets TRUST_MCP_ALLOW_TASKS=1.

Data-access level is per client (`agent_access` in program.yaml: status-only | pseudonymised | full; default
pseudonymised; an unknown value is treated as status-only):
  status-only    get_status, list_gaps, get_control (no evidence IDs), search_policies, answer_question (no evidence IDs)
  pseudonymised  all of the above plus list_evidence (metadata only), list_commitments, and evidence IDs in
                 get_control / answer_question
  full           same tools as pseudonymised (no tool ever returns file bytes, identities or the salt)
request_task is only offered from pseudonymised upwards, and still needs TRUST_MCP_ALLOW_TASKS=1.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from collections import Counter
from typing import Any, Callable

from .access import agent_may_read
from .answerbank import Bank, approved_policies, build_bank, citation_text
from .commands._util import Ctx, ctx
from .retrieval import Index
from .status import compute

EVIDENCE_FIELDS = ("id", "collected_at", "sha256", "spec", "check", "result", "source", "zone", "dataset", "records", "kb")
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
MAX_TITLE, MAX_BODY = 200, 4000
LEVELS = ("status-only", "pseudonymised", "full")
DEFAULT_LEVEL = "pseudonymised"
STATUS_ONLY_TOOLS = ("get_status", "list_gaps", "get_control", "search_policies", "answer_question")
EVIDENCE_META = "evidence/manifest.jsonl"       # evidence metadata: pseudonymised and full (never evidence/files/)


def access_level(program) -> str:  # noqa: D401
    """The client's agent_access level; anything unrecognised fails closed to status-only."""
    level = getattr(program, "agent_access", DEFAULT_LEVEL)
    return level if level in LEVELS else "status-only"


def may_read(program, relpath: str) -> bool:
    """The single access rule (trustkit.access.agent_may_read); an unrecognised level reads nothing."""
    return getattr(program, "agent_access", None) in LEVELS and agent_may_read(program, relpath)


def tools_for_level(level: str) -> tuple[str, ...]:
    """Tool names offered at an access level (request_task is added by build_server from pseudonymised upwards)."""
    return STATUS_ONLY_TOOLS if level == "status-only" else tuple(n for n in READ_ONLY_TOOLS)


def _denied(tool: str, level: str) -> dict:
    return {"error": f"{tool} is not available: this client's data-access level is {level!r} (needs pseudonymised or full)"}


def scrub(value: Any) -> Any:
    """Mask anything that looks like an e-mail address in every string of a JSON-like value."""
    if isinstance(value, str):
        return _EMAIL.sub("[email removed]", value)
    if isinstance(value, list):
        return [scrub(v) for v in value]
    if isinstance(value, dict):
        return {k: scrub(v) for k, v in value.items()}
    return value


class TrustTools:
    """Plain functions (also callable directly in tests); `build_server` wraps them for MCP."""

    def __init__(self, slug: str, run: Callable = subprocess.run, environ: dict | None = None):
        self.slug = slug
        self._run = run
        self._env = os.environ if environ is None else environ
        ctx(slug)                                   # fail fast on an unknown client

    def _ctx(self) -> Ctx:
        return ctx(self.slug)

    def _status(self, c: Ctx) -> dict:
        return compute(c.catalog, c.program, c.store.entries())

    def get_status(self, framework: str | None = None) -> dict:
        c = self._ctx()
        if framework and framework not in c.program.frameworks:
            return {"error": f"{framework!r} is not in scope; in scope: {', '.join(c.program.frameworks)}"}
        st = self._status(c)
        fws = [framework] if framework else list(c.program.frameworks)
        return scrub({
            "client": c.slug, "generated_at": st["generated_at"], "note": "readiness, not an audit opinion",
            "frameworks": {fw: {"readiness_pct": st["frameworks"][fw]["readiness"],
                                "requirements": dict(Counter(r["status"] for r in st["frameworks"][fw]["requirements"].values()))}
                           for fw in fws},
            "controls": dict(Counter(x["status"] for x in st["controls"].values())),
            "evidence_chain_entries": len(c.store.entries())})

    def list_gaps(self, framework: str | None = None) -> dict:
        c = self._ctx()
        if framework and framework not in c.program.frameworks:
            return {"error": f"{framework!r} is not in scope; in scope: {', '.join(c.program.frameworks)}"}
        st = self._status(c)
        fws = [framework] if framework else list(c.program.frameworks)
        ctl_ids = {cid for fw in fws for r in st["frameworks"][fw]["requirements"].values() for cid in r["controls"]}
        controls = [{"id": cid, "title": c.catalog.controls[cid].title, "status": x["status"], "owner_role": c.catalog.controls[cid].owner_role,
                     "specs": {sid: s["status"] for sid, s in x["specs"].items() if s["status"] != "pass"}}
                    for cid, x in sorted(st["controls"].items()) if cid in ctl_ids and x["status"] not in ("pass", "excluded")]
        reqs = [{"framework": fw, "requirement": rid, "title": r["title"], "status": r["status"], "controls": r["controls"]}
                for fw in fws for rid, r in st["frameworks"][fw]["requirements"].items() if r["status"] not in ("pass", "excluded")]
        return scrub({"controls": controls, "requirements": reqs, "unmapped_requirements": sum(r["status"] == "unmapped" for r in reqs)})

    def get_control(self, id: str) -> dict:
        c = self._ctx()
        ctl = c.catalog.controls.get(id)
        if ctl is None:
            return {"error": f"unknown control {id!r}"}
        st = self._status(c)
        x = st["controls"].get(id, {"status": "not in scope", "specs": {}})
        level = access_level(c.program)
        show_ev = may_read(c.program, EVIDENCE_META)
        evid = sorted({s["evidence"] for s in x["specs"].values() if s["evidence"]}) if show_ev else []
        out = scrub({"id": ctl.id, "domain": ctl.domain, "title": ctl.title, "statement": ctl.statement, "frequency": ctl.frequency,
                      "owner_role": ctl.owner_role, "status": x["status"], "evidence_ids": evid,
                      "specs": [{"id": s.id, "description": s.description, "kind": s.kind, "check": s.check,
                                 "freshness_days": s.freshness_days, "status": x["specs"].get(s.id, {}).get("status"),
                                 **({"evidence_id": x["specs"].get(s.id, {}).get("evidence")} if show_ev else {})} for s in ctl.evidence],
                      "mapped_requirements": {fw: sorted(rid for rid, r in sd["requirements"].items() if id in r["controls"])
                                              for fw, sd in st["frameworks"].items()}})
        if not show_ev:
            out.pop("evidence_ids")
        out["data_access"] = level
        return out

    def list_evidence(self, spec_or_control: str, limit: int = 20) -> dict:
        c = self._ctx()
        if not may_read(c.program, EVIDENCE_META):
            return _denied("list_evidence", access_level(c.program))
        key = spec_or_control.strip()
        ctl = c.catalog.controls.get(key.split(".")[0])
        if ctl is None:
            return {"error": f"unknown control or evidence spec {key!r}"}
        if "." in key:
            try:
                c.catalog.evidence_spec(key)
            except ValueError:
                return {"error": f"unknown evidence spec {key!r}"}
            wanted_specs, wanted_checks = {key}, {s.check for s in ctl.evidence if s.id == key and s.check}
        else:
            wanted_specs, wanted_checks = {s.id for s in ctl.evidence}, {s.check for s in ctl.evidence if s.check}
        rows = [e for e in c.store.entries() if e.get("spec") in wanted_specs or (e.get("check") in wanted_checks and e.get("check"))]
        if not may_read(c.program, "datasets/"):
            rows = [e for e in rows if not e.get("dataset")]          # dataset snapshots need datasets/ access
        rows.sort(key=lambda e: e["seq"], reverse=True)
        limit = max(1, min(int(limit), 100))
        return scrub({"query": key, "total": len(rows), "returned": min(limit, len(rows)),
                      "note": "metadata only; file contents are never returned",
                      "evidence": [{k: e[k] for k in EVIDENCE_FIELDS if k in e} for e in rows[:limit]]})

    def list_commitments(self, control: str | None = None) -> dict:
        """Active contractual commitments with their state; optionally only those that depend on `control`."""
        from . import commitments as cm
        c = self._ctx()
        if not may_read(c.program, "commitments/"):
            return _denied("list_commitments", access_level(c.program))
        if not cm.register_path(c.dir).exists():
            return {"commitments": [], "note": "no commitments register for this client"}
        reg = cm.load(c.dir)
        st = self._status(c)["controls"]
        items = cm.by_control(reg, control.strip()) if control else cm.active(reg)

        def state(x) -> str:
            if not x.controls:
                return "unmapped"
            if any(st.get(k, {}).get("status") in cm.BAD_STATUSES for k in x.controls):
                return "at risk"
            return "on track" if any(k in st for k in x.controls) else "not tracked"

        return scrub({"commitments": [{"id": x.id, "counterparty": x.counterparty, "source": x.source, "document": x.document,
                                       "clause": x.clause, "summary": x.summary, "controls": x.controls, "state": state(x),
                                       "owner_role": x.owner_role,
                                       "renewal_date": x.renewal_date.isoformat() if x.renewal_date else None}
                                      for x in items], "data_access": access_level(c.program)})

    def search_policies(self, query: str, limit: int = 5) -> dict:
        c = self._ctx()
        if not may_read(c.program, "policies/"):
            return _denied("search_policies", access_level(c.program))
        rows = [{"policy_id": p["id"], "title": p["title"], "heading": h, "approved_at": p["approved_at"], "version": p["version"], "text": t}
                for p in approved_policies(c.dir) for h, t in p["sections"]]
        if not rows:
            return {"results": [], "note": "no approved policies"}
        idx = Index([[(r["title"] + " " + r["heading"], 2.0), (r["text"], 1.0)] for r in rows])
        hits = [{**{k: v for k, v in rows[i].items() if k != "text"}, "excerpt": rows[i]["text"][:500], "score": round(s, 2)}
                for i, s, _ in idx.search(query, max(1, min(int(limit), 20)))]
        return scrub({"results": hits})

    def answer_question(self, question: str) -> dict:
        c = self._ctx()
        r = Bank(build_bank(c)).answer(question)
        cit = dict(r["citations"])
        if not may_read(c.program, EVIDENCE_META):
            cit["evidence_ids"] = []                    # status-only: cite controls and policies, never evidence IDs
        return scrub({"outcome": r["outcome"], "answer": r["answer"], "confidence": r["confidence"], "citations": cit,
                      "citation_text": citation_text(cit),
                      "note": "answers are limited to passing controls, approved policies and attributed published sources"})

    def request_task(self, title: str, body: str) -> dict:
        if access_level(self._ctx().program) == "status-only":
            return _denied("request_task", "status-only")
        if self._env.get("TRUST_MCP_ALLOW_TASKS") != "1":
            return {"ok": False, "error": "refused: task creation is disabled; the operator must set TRUST_MCP_ALLOW_TASKS=1 for this server"}
        if not title.strip() or len(title) > MAX_TITLE or len(body) > MAX_BODY:
            return {"ok": False, "error": f"title required (<= {MAX_TITLE} chars) and body <= {MAX_BODY} chars"}
        exe = shutil.which("trust")
        argv = ([exe] if exe else [sys.executable, "-m", "trustkit.cli"]) + ["task", self.slug, title.strip(), body]
        r = self._run(argv, capture_output=True, text=True, timeout=120)
        return {"ok": r.returncode == 0, "exit_code": r.returncode}


READ_ONLY_TOOLS = ("get_status", "list_gaps", "get_control", "list_evidence", "list_commitments", "search_policies",
                   "answer_question")
DESCRIPTIONS = {
    "get_status": "Readiness per framework and control status counts for this client (computed deterministically).",
    "list_gaps": "Controls and requirements that are not passing (optionally for one framework), with status and owner role.",
    "get_control": "One catalog control with its current status, evidence spec statuses and evidence IDs.",
    "list_evidence": "Evidence metadata (IDs, dates, results, hashes) for a control or evidence spec. Never returns file contents.",
    "list_commitments": "Active contractual commitments (contracts, DPAs, SLAs) mapped to controls, each with state "
                        "on track / at risk / unmapped; optionally only those that depend on one control.",
    "search_policies": "Search approved policies; returns short cited excerpts.",
    "answer_question": "Answer a security-questionnaire style question from passing controls and approved policies, with citations; "
                       "otherwise returns NEEDS HUMAN.",
    "request_task": "Queue a task for the human-supervised grc agent. Refused unless the operator enabled TRUST_MCP_ALLOW_TASKS=1.",
}


def build_server(slug: str, tools: TrustTools | None = None):
    from mcp.server.mcpserver import MCPServer
    from mcp.types import ToolAnnotations

    t = tools or TrustTools(slug)
    level = access_level(ctx(slug).program)
    server = MCPServer(f"trust-{slug}", instructions=f"Read-only compliance readiness data for one client (data-access level: {level}). "
                                                      "Readiness is not an audit opinion.")
    for name in tools_for_level(level):
        server.add_tool(getattr(t, name), name=name, description=DESCRIPTIONS[name],
                        annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False))
    if level != "status-only":
        server.add_tool(t.request_task, name="request_task", description=DESCRIPTIONS["request_task"],
                        annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=False))
    return server


def serve(slug: str) -> None:
    build_server(slug).run("stdio")
