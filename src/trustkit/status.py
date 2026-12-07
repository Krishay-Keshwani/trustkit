"""Compute control and framework status from evidence. Deterministic; no LLM.

Precedence (worst wins): fail > error > stale > no-evidence > pass. `n/a` is ignored; a control
whose specs are all `n/a` is `no-evidence`. CLI checks are evaluated per zone (entity); the
worst zone wins. SQL checks and manual evidence are zone-agnostic.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Iterable

from .catalog import Catalog
from .models import EvidenceSpec, Program, Systems

_RANK = {"pass": 0, "no-evidence": 1, "stale": 2, "error": 3, "fail": 4}


def worst(statuses: Iterable[str]) -> str:
    real = [s for s in statuses if s != "n/a"]
    return max(real, key=_RANK.__getitem__) if real else "no-evidence"


def zones_of(program: Program) -> list[tuple[str, Systems]]:
    return [("main", program.systems)] + [(z.id, z.systems) for z in program.zones]


def datasets_present(entries: list[dict]) -> set[str]:
    return {f"dataset:{e['dataset']}" for e in entries if e.get("dataset")}


def _latest_status(cands: list[dict], spec: EvidenceSpec, now: datetime, automated: bool) -> tuple[str, dict | None]:
    if not cands:
        return "no-evidence", None
    last = max(cands, key=lambda e: e["seq"])
    if automated and last.get("result") != "pass":
        return str(last.get("result", "error")), last
    age_days = (now - datetime.fromisoformat(last["collected_at"])).total_seconds() / 86400
    return ("stale" if age_days > spec.freshness_days else "pass"), last


def _spec_status(spec: EvidenceSpec, entries: list[dict], program: Program, catalog: Catalog,
                 now: datetime, present: set[str]) -> tuple[str, dict | None, dict[str, str]]:
    if spec.kind == "manual":
        st, e = _latest_status([x for x in entries if x.get("spec") == spec.id], spec, now, False)
        return st, e, {}
    check_id = spec.check or ""
    if check_id in catalog.sqlchecks:
        if not catalog.check_applicable(check_id, present):
            return "n/a", None, {}
        st, e = _latest_status([x for x in entries if x.get("check") == check_id], spec, now, True)
        return st, e, {}
    per_zone: dict[str, str] = {}
    last_seen: dict | None = None
    for zid, systems in zones_of(program):
        available = {k for k, v in systems.model_dump().items() if v}
        if not catalog.check_applicable(check_id, available):
            continue
        cands = [x for x in entries if x.get("check") == check_id and x.get("zone", "main") == zid]
        st, e = _latest_status(cands, spec, now, True)
        per_zone[zid] = st
        if e and (last_seen is None or e["seq"] > last_seen["seq"]):
            last_seen = e
    if not per_zone:
        return "n/a", None, {}
    return worst(per_zone.values()), last_seen, per_zone


def compute(catalog: Catalog, program: Program, entries: list[dict], now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    present = datasets_present(entries)
    excluded = {x.control: x.reason for x in program.exclusions}
    controls: dict[str, dict] = {}
    for c in catalog.controls_for(program.frameworks):
        if c.id in excluded:
            controls[c.id] = {"status": "excluded", "reason": excluded[c.id], "specs": {}}
            continue
        specs = {}
        for s in c.evidence:
            st, e, zones = _spec_status(s, entries, program, catalog, now, present)
            specs[s.id] = {"status": st, "evidence": e["id"] if e else None}
            if len(zones) > 1:
                specs[s.id]["zones"] = zones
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
