"""Parity scorecard runner: evaluates `catalog/parity.yaml` and prints `N/<rows> green`.

A row is green only if *every* check on it passes. Check types:
  command         argv run as `uv run <argv>` in the repo root; expect exit code (default 0) and optional stdout regex
  pytest          a test selector (`node`: file/dir/node-id prefix, `k`: and/or/not substring expression); every
                  matching test must pass, and at least one must match (no tests = not green)
  file_glob       at least `min` files match a glob relative to the repo root
  catalog_metric  `mapped_frameworks>=26`, `digitised_frameworks`, `connectors`, `verified_connectors`, `sqlchecks`,
                  `coverage_min_mapped` (lowest coverage % across mapped frameworks)
  manual          service rows: green only if `catalog/parity-attestations.yaml` has a complete entry for the row

Nothing here fakes a pass: a missing command, test, file or attestation is a FAIL with the reason printed.
"""
from __future__ import annotations

import json
import operator
import os
import re
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .catalog import Catalog, catalog_dir


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ParityCheck(_Strict):
    type: Literal["command", "pytest", "file_glob", "catalog_metric", "manual"]
    argv: list[str] | None = None
    expect_exit: int = 0
    stdout_regex: str | None = None
    node: str | None = None
    k: str | None = None
    glob: str | None = None
    min: int = Field(default=1, ge=0)
    metric: str | None = None
    note: str | None = None

    @model_validator(mode="after")
    def _shape(self):
        need = {"command": bool(self.argv), "pytest": bool(self.node or self.k), "file_glob": bool(self.glob),
                "catalog_metric": bool(self.metric), "manual": True}[self.type]
        if not need:
            raise ValueError(f"check type {self.type!r} is missing its required field")
        if self.type == "catalog_metric" and not _METRIC.match(self.metric or ""):
            raise ValueError(f"bad metric expression {self.metric!r}")
        if self.stdout_regex:
            re.compile(self.stdout_regex)
        return self

    def label(self) -> str:
        return {"command": lambda: "command " + " ".join(self.argv or []),
                "pytest": lambda: "pytest " + " ".join(x for x in (self.node, f"-k '{self.k}'" if self.k else None) if x),
                "file_glob": lambda: f"files {self.glob} >= {self.min}",
                "catalog_metric": lambda: f"catalog {self.metric}",
                "manual": lambda: "manual attestation"}[self.type]()


class ParityRow(_Strict):
    id: int
    capability: str
    better_on: str = ""
    phase: str = ""
    checks: list[ParityCheck] = Field(min_length=1)


class ParityFile(_Strict):
    rows: list[ParityRow]

    @model_validator(mode="after")
    def _unique(self):
        ids = [r.id for r in self.rows]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate row ids")
        return self


_METRIC = re.compile(r"^(\w+)\s*(>=|<=|==|>|<)\s*(\d+(?:\.\d+)?)$")
_OPS = {">=": operator.ge, "<=": operator.le, "==": operator.eq, ">": operator.gt, "<": operator.lt}


def load_parity(path: Path | None = None) -> ParityFile:
    path = Path(path) if path else catalog_dir() / "parity.yaml"
    return ParityFile.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


def load_attestations(path: Path | None = None) -> dict[int, dict]:
    path = Path(path) if path else catalog_dir() / "parity-attestations.yaml"
    if not path.exists():
        return {}
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    out = {}
    for a in data.get("attestations") or []:
        if isinstance(a, dict) and isinstance(a.get("row"), int) and a.get("by") and a.get("date") and a.get("note"):
            out[a["row"]] = a
    return out


# ---------------------------------------------------------------------------------- pytest selection
def _tokens(expr: str) -> list[str]:
    return re.findall(r"\(|\)|[^\s()]+", expr)


def k_match(expr: str, nodeid: str) -> bool:
    """pytest-like -k: `a or b`, `a and not b`, parentheses; words match case-insensitively as substrings."""
    toks = _tokens(expr)
    pos = 0
    path, _, rest = nodeid.partition("::")
    hay = (path.rsplit("/", 1)[-1] + ("::" + rest if rest else "")).lower()      # like pytest: file, class, test names; not directories

    def peek():
        return toks[pos] if pos < len(toks) else None

    def take():
        nonlocal pos
        pos += 1
        return toks[pos - 1]

    def p_or():
        v = p_and()
        while peek() == "or":
            take()
            r = p_and()
            v = v or r
        return v

    def p_and():
        v = p_not()
        while peek() == "and":
            take()
            r = p_not()
            v = v and r
        return v

    def p_not():
        if peek() == "not":
            take()
            return not p_not()
        return p_atom()

    def p_atom():
        t = peek()
        if t is None:
            raise ValueError(f"bad -k expression {expr!r}")
        take()
        if t == "(":
            v = p_or()
            if peek() != ")":
                raise ValueError(f"bad -k expression {expr!r}")
            take()
            return v
        return t.lower() in hay

    v = p_or()
    if pos != len(toks):
        raise ValueError(f"bad -k expression {expr!r}")
    return v


def select_nodes(check: ParityCheck, nodeids: list[str]) -> list[str]:
    out = []
    for n in nodeids:
        if check.node:
            base = check.node.replace("\\", "/").rstrip("/")
            if not (n == base or n.startswith(base + "::") or n.startswith(base + "/") or n.startswith(base + "[")):
                continue
        if check.k and not k_match(check.k, n):
            continue
        out.append(n)
    return out


class PytestBackend:
    """Collect once, resolve every pytest check to node ids, run the union once, map outcomes back."""

    def __init__(self, root: Path, runner: Callable | None = None):
        self.root = Path(root)
        self.runner = runner or self._default_runner
        self.nodeids: list[str] = []
        self.outcomes: dict[str, str] = {}
        self.error: str | None = None

    def _default_runner(self, argv: list[str], env: dict) -> int:
        return subprocess.run(["uv", "run", *argv], cwd=self.root, env={**os.environ, **env}, capture_output=True, timeout=1800).returncode

    def prepare(self, checks: list[ParityCheck]) -> None:
        if not checks:
            return
        base = ["pytest", "-q", "-p", "trustkit.parity_plugin", "--continue-on-collection-errors", "-p", "no:cacheprovider"]
        with tempfile.TemporaryDirectory() as tmp:
            collect, select, results = (Path(tmp) / n for n in ("collect.json", "select.json", "results.json"))
            self.runner(base + ["--collect-only"], {"PARITY_COLLECT": str(collect)})
            if not collect.exists():
                self.error = "pytest collection produced no result (is pytest installed?)"
                return
            self.nodeids = json.loads(collect.read_text(encoding="utf-8"))
            wanted = sorted({n for c in checks for n in select_nodes(c, self.nodeids)})
            if not wanted:
                return
            select.write_text(json.dumps(wanted), encoding="utf-8")
            self.runner(base, {"PARITY_SELECT": str(select), "PARITY_RESULTS": str(results)})
            if results.exists():
                self.outcomes = json.loads(results.read_text(encoding="utf-8"))

    def lookup(self, check: ParityCheck) -> tuple[bool, str]:
        if self.error:
            return False, self.error
        matched = select_nodes(check, self.nodeids)
        if not matched:
            return False, "no matching tests exist yet"
        bad = [n for n in matched if self.outcomes.get(n) != "passed"]
        if bad:
            return False, f"{len(bad)}/{len(matched)} tests not passing, e.g. {bad[0]} ({self.outcomes.get(bad[0], 'not run')})"
        return True, f"{len(matched)} tests passed"


# ---------------------------------------------------------------------------------- evaluation
@dataclass
class CheckResult:
    label: str
    ok: bool
    reason: str


@dataclass
class RowResult:
    row: ParityRow
    checks: list[CheckResult] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return bool(self.checks) and all(c.ok for c in self.checks)

    @property
    def reason(self) -> str:
        bad = [c for c in self.checks if not c.ok]
        if bad:
            return f"{bad[0].label}: {bad[0].reason}"
        return self.checks[0].reason if len(self.checks) == 1 and self.checks[0].reason != "ok" else f"all {len(self.checks)} checks ok"


def metric_value(name: str, catalog: Catalog) -> float:
    if name == "mapped_frameworks":
        return len(catalog.mapped_frameworks())
    if name == "digitised_frameworks":
        return len(catalog.digitised_frameworks())
    if name == "connectors":
        return len(catalog.connectors)
    if name == "sqlchecks":
        return len(catalog.sqlchecks)
    if name == "verified_connectors":
        from .commands.datasets import verified_connectors
        return len(verified_connectors(catalog) & set(catalog.connectors))
    if name == "coverage_min_mapped":
        pcts = [catalog.coverage_pct(fw) for fw in catalog.mapped_frameworks()]
        return min(pcts) if pcts else 0.0
    raise ValueError(f"unknown metric {name!r}")


def default_command_runner(root: Path, timeout: int = 300) -> Callable[[list[str]], tuple[int, str]]:
    def run(argv: list[str]) -> tuple[int, str]:
        try:
            r = subprocess.run(["uv", "run", *argv], cwd=root, capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            return 124, ""
        return r.returncode, r.stdout
    return run


def evaluate(rows: list[ParityRow], *, root: Path, catalog: Catalog | None = None,
             command_runner: Callable[[list[str]], tuple[int, str]] | None = None,
             pytest_backend: PytestBackend | None = None, attestations: dict[int, dict] | None = None) -> list[RowResult]:
    root = Path(root)
    catalog = catalog or Catalog()
    command_runner = command_runner or default_command_runner(root)
    attestations = load_attestations() if attestations is None else attestations
    pychecks = [c for r in rows for c in r.checks if c.type == "pytest"]
    backend = pytest_backend or PytestBackend(root)
    backend.prepare(pychecks)
    results = []
    for row in rows:
        rr = RowResult(row)
        for chk in row.checks:
            rr.checks.append(CheckResult(chk.label(), *_run_check(row, chk, root, catalog, command_runner, backend, attestations)))
        results.append(rr)
    return results


def _run_check(row: ParityRow, chk: ParityCheck, root: Path, catalog: Catalog, run_cmd, backend: PytestBackend,
               attestations: dict[int, dict]) -> tuple[bool, str]:
    try:
        if chk.type == "command":
            code, out = run_cmd(chk.argv or [])
            if code != chk.expect_exit:
                return False, f"exit {code}, expected {chk.expect_exit}"
            if chk.stdout_regex and not re.search(chk.stdout_regex, out, re.M):
                return False, f"output does not match /{chk.stdout_regex}/"
            return True, "ok"
        if chk.type == "pytest":
            return backend.lookup(chk)
        if chk.type == "file_glob":
            n = len([p for p in root.glob(chk.glob or "") if p.is_file() and p.name != ".gitkeep"])
            return n >= chk.min, f"{n} files, need >= {chk.min}"
        if chk.type == "catalog_metric":
            m = _METRIC.match(chk.metric or "")
            assert m
            got = metric_value(m.group(1), catalog)
            ok = _OPS[m.group(2)](got, float(m.group(3)))
            return ok, f"{m.group(1)} = {got:g}, need {m.group(2)} {m.group(3)}"
        if row.id in attestations:
            a = attestations[row.id]
            return True, f"attested by {a['by']} on {a['date']}"
        return False, f"no attestation for row {row.id} in catalog/parity-attestations.yaml" + (f" ({chk.note})" if chk.note else "")
    except Exception as exc:     # a broken check is a red row, never a crash that hides the rest
        return False, f"error: {type(exc).__name__}: {str(exc)[:120]}"


def summary_line(results: list[RowResult]) -> str:
    return f"{sum(r.ok for r in results)}/{len(results)} green"


def render(results: list[RowResult], verbose: bool = False) -> str:
    lines = []
    for r in results:
        lines.append(f"{r.row.id:>2} {'PASS' if r.ok else 'FAIL'}  {r.row.capability[:46]:46}  {r.reason}")
        if verbose:
            lines += [f"      {'ok  ' if c.ok else 'FAIL'} {c.label}: {c.reason}" for c in r.checks]
    lines.append(summary_line(results))
    return "\n".join(lines)


def to_json(results: list[RowResult]) -> dict:
    return {"green": sum(r.ok for r in results), "total": len(results),
            "rows": [{"id": r.row.id, "capability": r.row.capability, "phase": r.row.phase, "passed": r.ok,
                      "checks": [{"check": c.label, "passed": c.ok, "reason": c.reason} for c in r.checks]} for r in results]}
