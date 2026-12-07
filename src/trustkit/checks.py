"""Run declarative read-only checks and store their output as evidence."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from datetime import datetime
from types import SimpleNamespace
from typing import Any, Callable

import jmespath

from .evidence import EvidenceStore
from .models import Assertion, Check, Program, Systems
from .readonly import assert_read_only
from .redact import redact

Executor = Callable[[list[str], dict], tuple[int, str, str]]
_RANK = {"pass": 0, "fail": 1, "error": 2}


def default_executor(argv: list[str], env: dict) -> tuple[int, str, str]:
    exe = shutil.which(argv[0])          # resolves gcloud.cmd / az.cmd on Windows
    if not exe:
        return 127, "", f"{argv[0]} not found on PATH"
    p = subprocess.run([exe, *argv[1:]], capture_output=True, text=True, env=env, timeout=120)
    return p.returncode, p.stdout, p.stderr


def _ns(v: Any) -> Any:
    if isinstance(v, dict):
        return SimpleNamespace(**{k: _ns(x) for k, x in v.items()})
    if isinstance(v, list):
        return [_ns(x) for x in v]
    return v


def build_argv(check: Check, systems: dict, item: Any = None) -> list[str]:
    ns = {k: _ns(v) for k, v in systems.items()}
    argv = [tok.format(**ns, item=_ns(item)) for tok in check.command]
    if check.connector == "aws":
        argv += ["--profile", systems["aws"]["profile"], "--output", "json"]
    elif check.connector == "gcp":
        argv += [f"--configuration={systems['gcp']['configuration']}", "--format=json"]
    return argv


def evaluate(expect: Assertion, data: Any) -> tuple[bool, Any]:
    value = jmespath.search(expect.select, data)
    sized = isinstance(value, (list, dict, str))
    match expect.op:
        case "eq":
            ok = value == expect.value
        case "ne":
            ok = value != expect.value
        case "gte":
            ok = isinstance(value, (int, float)) and value >= expect.value
        case "lte":
            ok = isinstance(value, (int, float)) and value <= expect.value
        case "empty":
            ok = value is None or (sized and len(value) == 0)
        case "not_empty":
            ok = sized and len(value) > 0
        case "all_true":
            ok = isinstance(value, list) and bool(value) and all(v is True for v in value)
    return ok, value


def _zone_systems(program: Program, zone: str) -> Systems:
    if zone == "main":
        return program.systems
    for z in program.zones:
        if z.id == zone:
            return z.systems
    raise ValueError(f"client {program.slug!r} has no zone {zone!r}")


def run_check(check: Check, program: Program, store: EvidenceStore,
              executor: Executor = default_executor, now: datetime | None = None,
              zone: str = "main") -> dict:
    zone_systems = _zone_systems(program, zone)
    systems = zone_systems.model_dump()
    if systems.get(check.connector) is None:
        raise ValueError(f"client {program.slug!r} has no '{check.connector}' system configured"
                         + ("" if zone == "main" else f" in zone {zone!r}"))
    env = dict(os.environ)
    if check.connector == "github" and zone_systems.github is not None:
        var = zone_systems.github.token_env
        token = os.environ.get(var)
        if not token:
            raise ValueError(f"env var {var} is not set (needed for {check.id})")
        env["GH_TOKEN"] = token
    items: list[Any] = [None]
    if check.foreach:
        items = jmespath.search(check.foreach, systems) or []
        if not items:
            raise ValueError(f"{check.id}: '{check.foreach}' is empty in program.yaml")
    runs, overall = [], "pass"
    for item in items:
        argv = build_argv(check, systems, item)
        assert_read_only(check.connector, argv)
        rc, out, err = executor(argv, env)
        parsed, value = None, None
        if rc != 0:
            result = "fail" if check.error_means_fail else "error"
        else:
            try:
                parsed = json.loads(out)
            except json.JSONDecodeError:
                result = "error"
            else:
                ok, value = evaluate(check.expect, parsed)
                result = "pass" if ok else "fail"
        runs.append({"argv": argv, "item": item, "exit_code": rc, "result": result, "selected": value,
                     "output": parsed if parsed is not None else out[-4000:], "stderr": err[-2000:]})
        overall = max(overall, result, key=_RANK.__getitem__)
    body = json.dumps({"check": check.id, "title": check.title, "expect": check.expect.model_dump(),
                       "runs": runs}, indent=2, default=str)
    body = redact(body, mask_emails=program.redact_emails)
    return store.add_bytes(body.encode("utf-8"), name=f"{check.id}.json", now=now, meta={
        "source": check.connector, "check": check.id, "result": overall, "zone": zone,
        "method": " ; ".join(" ".join(r["argv"]) for r in runs)})
