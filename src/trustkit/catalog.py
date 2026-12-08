"""Load and validate the control catalog (frameworks, controls, checks, SQL checks, connectors, mappings).

A client may add its own frameworks + mappings (contracts, customer commitments) under
`<client>/commitments/{frameworks,mappings}/`. Those are loaded only for that client.
"""
from __future__ import annotations

import os
from pathlib import Path

import yaml

from .models import Check, ConnectorSpec, Control, EvidenceSpec, Framework, Mapping, SqlCheck


def catalog_dir() -> Path:
    return Path(os.environ.get("TRUST_CATALOG", Path(__file__).resolve().parents[2] / "catalog"))


def _load(path: Path, model, into: dict | None = None) -> dict:
    items: dict = {} if into is None else into
    if not path.exists():
        return items
    for f in sorted(path.glob("*.yaml")):
        data = yaml.safe_load(f.read_text(encoding="utf-8"))
        if data is None:
            continue
        for d in data if isinstance(data, list) else [data]:
            obj = model.model_validate(d)
            if obj.id in items:
                raise ValueError(f"duplicate id {obj.id} in {f.name}")
            items[obj.id] = obj
    return items


def _load_mappings(path: Path, into: dict[str, dict[str, list[str]]]) -> None:
    """Load `<fw>.yaml` plus any fragments `<fw>--<area>.yaml`; fragments merge (union) into one map."""
    if not path.exists():
        return
    for f in sorted(path.glob("*.yaml"), key=lambda p: ("--" in p.stem, p.name)):   # base file first
        m = Mapping.model_validate(yaml.safe_load(f.read_text(encoding="utf-8")))
        stem_fw = f.stem.split("--", 1)[0]
        if stem_fw != m.framework:
            raise ValueError(f"{f.name}: file name must start with its framework id {m.framework!r}")
        target = into.setdefault(m.framework, {})
        for cid, rids in m.map.items():
            merged = target.setdefault(cid, [])
            merged.extend(r for r in rids if r not in merged)


class Catalog:
    def __init__(self, root: Path | None = None, extra_dirs: list[Path] | None = None):
        root = Path(root or catalog_dir())
        self.root = root
        self.frameworks: dict[str, Framework] = _load(root / "frameworks", Framework)
        self.controls: dict[str, Control] = _load(root / "controls", Control)
        self.checks: dict[str, Check] = _load(root / "checks", Check)
        self.sqlchecks: dict[str, SqlCheck] = _load(root / "sqlchecks", SqlCheck)
        self.connectors: dict[str, ConnectorSpec] = _load(root / "connectors", ConnectorSpec)
        self.mappings: dict[str, dict[str, list[str]]] = {}
        _load_mappings(root / "mappings", self.mappings)
        self.local_frameworks: set[str] = set()
        for extra in extra_dirs or []:
            before = set(self.frameworks)
            _load(Path(extra) / "frameworks", Framework, into=self.frameworks)
            _load(Path(extra) / "controls", Control, into=self.controls)
            _load_mappings(Path(extra) / "mappings", self.mappings)
            self.local_frameworks |= set(self.frameworks) - before

    @classmethod
    def for_client(cls, client_dir: Path, root: Path | None = None) -> "Catalog":
        return cls(root, extra_dirs=[Path(client_dir) / "commitments"])

    # ------------------------------------------------------------------ queries
    def all_check_ids(self) -> set[str]:
        return set(self.checks) | set(self.sqlchecks)

    def check_applicable(self, check_id: str, available: set[str]) -> bool:
        """`available` holds configured connectors ("aws") and present datasets ("dataset:people")."""
        if check_id in self.checks:
            return self.checks[check_id].connector in available
        if check_id in self.sqlchecks:     # needs every dataset it joins; otherwise n/a (not an error)
            return all(f"dataset:{d}" in available for d in self.sqlchecks[check_id].requires)
        return False

    def controls_for(self, frameworks: list[str]) -> list[Control]:
        ids = {cid for fw in frameworks for cid in self.mappings.get(fw, {})}
        return [c for c in self.controls.values() if c.id in ids]

    def coverage(self, fw: str) -> dict[str, list[str]]:
        m = self.mappings.get(fw, {})
        return {rid: [cid for cid, rids in m.items() if rid in rids] for rid in self.frameworks[fw].requirements}

    def coverage_pct(self, fw: str) -> float:
        cov = self.coverage(fw)
        return round(100 * sum(1 for v in cov.values() if v) / len(cov), 1) if cov else 0.0

    def mapped_frameworks(self) -> list[str]:
        return sorted(fw for fw in self.frameworks if self.mappings.get(fw))

    def digitised_frameworks(self) -> list[str]:
        return sorted(fw for fw in self.frameworks if not self.mappings.get(fw))

    def evidence_spec(self, spec_id: str) -> EvidenceSpec:
        control = self.controls.get(spec_id.split(".")[0])
        for s in control.evidence if control else []:
            if s.id == spec_id:
                return s
        raise ValueError(f"unknown evidence spec {spec_id!r}")

    # ------------------------------------------------------------------ validation
    def validate(self) -> list[str]:
        errors: list[str] = []
        mapped = {cid for m in self.mappings.values() for cid in m}
        known_checks = self.all_check_ids()
        for c in self.controls.values():
            if not c.evidence:
                errors.append(f"{c.id}: no evidence specs")
            if c.id not in mapped:
                errors.append(f"{c.id}: not mapped to any framework")
            seen: set[str] = set()
            for e in c.evidence:
                if e.id in seen:
                    errors.append(f"{c.id}: duplicate evidence id {e.id}")
                seen.add(e.id)
                if not e.id.startswith(c.id + "."):
                    errors.append(f"{c.id}: evidence id {e.id} must start with '{c.id}.'")
                if e.kind == "automated" and e.check not in known_checks:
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
        for conn in self.connectors.values():
            if not conn.base_url.startswith("https://"):
                errors.append(f"connector {conn.id}: base_url must be https")
            names = [d.name for d in conn.datasets]
            if len(names) != len(set(names)):
                errors.append(f"connector {conn.id}: duplicate dataset names")
        for q in self.sqlchecks.values():
            if not q.query.lstrip().lower().startswith(("select", "with")):
                errors.append(f"{q.id}: query must be a SELECT/WITH statement")
        return errors
