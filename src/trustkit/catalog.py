"""Load and validate the control catalog (frameworks, controls, checks, mappings)."""
from __future__ import annotations

import os
from pathlib import Path

import yaml

from .models import Check, Control, EvidenceSpec, Framework, Mapping


def catalog_dir() -> Path:
    return Path(os.environ.get("TRUST_CATALOG", Path(__file__).resolve().parents[2] / "catalog"))


def _load(path: Path, model) -> dict:
    items: dict = {}
    for f in sorted(path.glob("*.yaml")):
        data = yaml.safe_load(f.read_text(encoding="utf-8"))
        for d in data if isinstance(data, list) else [data]:
            obj = model.model_validate(d)
            if obj.id in items:
                raise ValueError(f"duplicate id {obj.id} in {f.name}")
            items[obj.id] = obj
    return items


class Catalog:
    def __init__(self, root: Path | None = None):
        root = Path(root or catalog_dir())
        self.frameworks: dict[str, Framework] = _load(root / "frameworks", Framework)
        self.controls: dict[str, Control] = _load(root / "controls", Control)
        self.checks: dict[str, Check] = _load(root / "checks", Check)
        self.mappings: dict[str, dict[str, list[str]]] = {}
        for f in sorted((root / "mappings").glob("*.yaml")):
            m = Mapping.model_validate(yaml.safe_load(f.read_text(encoding="utf-8")))
            if m.framework in self.mappings:
                raise ValueError(f"duplicate mapping file for {m.framework}")
            self.mappings[m.framework] = m.map

    def validate(self) -> list[str]:
        errors: list[str] = []
        mapped = {cid for m in self.mappings.values() for cid in m}
        for c in self.controls.values():
            if not c.evidence:
                errors.append(f"{c.id}: no evidence specs")
            if c.id not in mapped:
                errors.append(f"{c.id}: not mapped to any framework")
            for e in c.evidence:
                if not e.id.startswith(c.id + "."):
                    errors.append(f"{c.id}: evidence id {e.id} must start with '{c.id}.'")
                if e.kind == "automated" and e.check not in self.checks:
                    errors.append(f"{e.id}: unknown check {e.check}")
                if e.kind == "manual" and e.check:
                    errors.append(f"{e.id}: manual evidence must not reference a check")
        for fw, m in self.mappings.items():
            if fw not in self.frameworks:
                errors.append(f"mapping for unknown framework {fw}")
                continue
            reqs = self.frameworks[fw].requirements
            for cid, rids in m.items():
                if cid not in self.controls:
                    errors.append(f"{fw}: unknown control {cid}")
                errors += [f"{cid}: {fw} has no requirement {r}" for r in rids if r not in reqs]
        return errors

    def controls_for(self, frameworks: list[str]) -> list[Control]:
        ids = {cid for fw in frameworks for cid in self.mappings.get(fw, {})}
        return [c for c in self.controls.values() if c.id in ids]

    def coverage(self, fw: str) -> dict[str, list[str]]:
        m = self.mappings.get(fw, {})
        return {rid: [cid for cid, rids in m.items() if rid in rids] for rid in self.frameworks[fw].requirements}

    def evidence_spec(self, spec_id: str) -> EvidenceSpec:
        control = self.controls.get(spec_id.split(".")[0])
        for s in control.evidence if control else []:
            if s.id == spec_id:
                return s
        raise ValueError(f"unknown evidence spec {spec_id!r}")
