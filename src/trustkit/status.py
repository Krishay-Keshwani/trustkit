"""Compute control and framework status from evidence. Deterministic; no LLM."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Iterable

from .catalog import Catalog
from .models import EvidenceSpec, Program

_RANK = {"pass": 0, "stale": 1, "no-evidence": 2, "error": 3, "fail": 4}


def worst(statuses: Iterable[str]) -> str:
    real = [s for s in statuses if s != "n/a"]
    return max(real, key=_RANK.__getitem__) if real else "no-evidence"


def _spec_status(spec: EvidenceSpec, entries: list[dict], configured: set[str],
                 catalog: Catalog, now: datetime) -> tuple[str, dict | None]:
    if spec.kind == "automated":
        if catalog.checks[spec.check].connector not in configured:
            return "n/a", None
        cands = [e for e in entries if e.get("check") == spec.check]
    else:
        cands = [e for e in entries if e.get("spec") == spec.id]
    if not cands:
        return "no-evidence", None
    last = max(cands, key=lambda e: e["seq"])
    if spec.kind == "automated" and last.get("result") != "pass":
        return last.get("result", "error"), last
    age_days = (now - datetime.fromisoformat(last["collected_at"])).total_seconds() / 86400
    return ("stale" if age_days > spec.freshness_days else "pass"), last


def compute(catalog: Catalog, program: Program, entries: list[dict], now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    configured = {k for k, v in program.systems.model_dump().items() if v}
    excluded = {x.control: x.reason for x in program.exclusions}
    controls: dict[str, dict] = {}
    for c in catalog.controls_for(program.frameworks):
        if c.id in excluded:
            controls[c.id] = {"status": "excluded", "reason": excluded[c.id], "specs": {}}
            continue
        specs = {}
        for s in c.evidence:
            st, e = _spec_status(s, entries, configured, catalog, now)
            specs[s.id] = {"status": st, "evidence": e["id"] if e else None}
        controls[c.id] = {"status": worst(v["status"] for v in specs.values()), "specs": specs}
    frameworks: dict[str, dict] = {}
    for fw in program.frameworks:
        mapping = catalog.mappings.get(fw, {})
        reqs = {}
        for rid, title in catalog.frameworks[fw].requirements.items():
            mapped = [cid for cid, rids in mapping.items() if rid in rids]
            active = [cid for cid in mapped if controls[cid]["status"] != "excluded"]
            if not mapped:
                st = "unmapped"
            elif not active:
                st = "excluded"
            else:
                st = worst(controls[cid]["status"] for cid in active)
            reqs[rid] = {"title": title, "controls": mapped, "status": st}
        applicable = [r for r in reqs.values() if r["status"] != "excluded"]
        passing = sum(r["status"] == "pass" for r in applicable)
        frameworks[fw] = {"readiness": round(100 * passing / len(applicable), 1) if applicable else 0.0,
                          "requirements": reqs}
    return {"generated_at": now.isoformat(timespec="seconds"), "client": program.slug,
            "controls": controls, "frameworks": frameworks}


def diff(old: dict, new: dict) -> list[str]:
    lines = []
    for cid, c in new.get("controls", {}).items():
        before = old.get("controls", {}).get(cid, {}).get("status")
        if before != c["status"]:
            lines.append(f"{cid}: {before or 'new'} -> {c['status']}")
    for fw, f in new.get("frameworks", {}).items():
        before = old.get("frameworks", {}).get(fw, {}).get("readiness")
        if before != f["readiness"]:
            lines.append(f"{fw} readiness: {'new' if before is None else f'{before}%'} -> {f['readiness']}%")
    return lines
