"""Client automation rules (<client>/automations.yaml): react to monitor status changes.

    rules:
      - id: mfa-regression
        when: {control: "IAM-*", to: [fail], from: [pass], framework: soc2-2017}
        do:
          - create_task: {title: "Fix {control}", body: "{control} went {from} -> {to}. Run trust fixit {slug}."}
          - notify_owner: {}
          - log: {}

Placeholders in title/body: {control} {from} {to} {slug} {owner_role} {title}. A rule fires exactly once
per monitor change line it matches. Rules never touch client systems.
"""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from . import outbox

Status = Literal["pass", "fail", "error", "stale", "no-evidence", "n/a", "excluded", "unmapped"]
FromStatus = Literal["pass", "fail", "error", "stale", "no-evidence", "n/a", "excluded", "unmapped", "new"]
CHANGE_LINE = re.compile(r"^(?P<control>[A-Za-z0-9_.\-]+): (?P<old>[a-z/\-]+) -> (?P<new>[a-z/\-]+)$")
_VARS = re.compile(r"\{(control|from|to|slug|owner_role|title)\}")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class When(_Strict):
    control: str = Field(min_length=1)                       # fnmatch glob, e.g. "IAM-*"
    to: list[Status] = Field(min_length=1)
    from_: list[FromStatus] | None = Field(default=None, alias="from")
    framework: str | None = None


class CreateTask(_Strict):
    title: str = Field(min_length=1)
    body: str = Field(min_length=1)


class Empty(_Strict):
    pass


class Action(_Strict):
    create_task: CreateTask | None = None
    notify_owner: Empty | None = None
    log: Empty | None = None

    @model_validator(mode="after")
    def _one(self):
        if sum(x is not None for x in (self.create_task, self.notify_owner, self.log)) != 1:
            raise ValueError("each do-item must contain exactly one of create_task, notify_owner, log")
        return self

    @property
    def kind(self) -> str:
        return next(k for k in ("create_task", "notify_owner", "log") if getattr(self, k) is not None)


class Rule(_Strict):
    id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.\-]*$")
    when: When
    do: list[Action] = Field(min_length=1)


class Automations(_Strict):
    rules: list[Rule] = Field(default_factory=list)

    @model_validator(mode="after")
    def _unique(self):
        ids = [r.id for r in self.rules]
        dup = sorted({i for i in ids if ids.count(i) > 1})
        if dup:
            raise ValueError(f"duplicate rule id(s): {', '.join(dup)}")
        return self


def load(client_dir: Path) -> Automations:
    f = Path(client_dir) / "automations.yaml"
    if not f.exists():
        return Automations()
    try:
        return Automations.model_validate(yaml.safe_load(f.read_text(encoding="utf-8")) or {})
    except yaml.YAMLError:
        raise ValueError("automations.yaml: invalid YAML") from None
    except ValidationError as exc:
        raise ValueError("automations.yaml invalid: " + "; ".join(
            f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors())) from None


def parse_change(line: str) -> tuple[str, str, str] | None:
    m = CHANGE_LINE.match(line.strip())
    return (m["control"], m["old"], m["new"]) if m else None


def framework_controls(status: dict, framework: str) -> set[str]:
    reqs = status.get("frameworks", {}).get(framework, {}).get("requirements", {})
    return {c for r in reqs.values() for c in r.get("controls", [])}


def matches(rule: Rule, control: str, old: str, new: str, status: dict) -> bool:
    w = rule.when
    if not fnmatchcase(control, w.control) or new not in w.to:
        return False
    if w.from_ is not None and old not in w.from_:
        return False
    if w.framework is not None and control not in framework_controls(status, w.framework):
        return False
    return True


def render(template: str, values: dict[str, str]) -> str:
    return _VARS.sub(lambda m: values[m.group(1)], template)


def run_task(slug: str, title: str, body: str) -> int:
    """Queue a kanban task through `trust task` (subprocess; mocked in tests)."""
    exe = shutil.which("trust")
    cmd = [exe] if exe else [sys.executable, "-m", "trustkit.cli"]
    return subprocess.run([*cmd, "task", slug, title, body], capture_output=True, text=True).returncode


def _values(c, control: str, old: str, new: str) -> dict[str, str]:
    ctl = c.catalog.controls.get(control)
    return {"control": control, "from": old, "to": new, "slug": c.slug,
            "owner_role": ctl.owner_role if ctl else "unknown", "title": ctl.title if ctl else control}


def plan(c, status: dict, change_lines: list[str], only_control: str | None = None) -> list[tuple[Rule, Action, dict[str, str]]]:
    """(rule, action, values) for every rule matching every change line, in file order per line."""
    auto = load(c.dir)
    out = []
    for line in change_lines:
        parsed = parse_change(line)
        if not parsed or (only_control and parsed[0] != only_control):
            continue
        control, old, new = parsed
        values = _values(c, control, old, new)
        for rule in auto.rules:
            if matches(rule, control, old, new, status):
                out += [(rule, action, values) for action in rule.do]
    return out


def execute(c, rule: Rule, action: Action, v: dict[str, str]) -> str:
    if action.kind == "create_task":
        title, body = render(action.create_task.title, v), render(action.create_task.body, v)  # type: ignore[union-attr]
        rc = run_task(c.slug, title, body)
        return f"AUTOMATION {rule.id}: task for {v['control']} " + ("queued" if rc == 0 else f"FAILED (exit {rc})")
    if action.kind == "notify_owner":
        subject = f"[{c.slug}] {v['control']}: {v['from']} -> {v['to']}"
        body = (f"Control {v['control']} ({v['title']}) changed from {v['from']} to {v['to']}.\n"
                f"Owner role: {v['owner_role']}.\n"
                f"Next step: run `trust fixit {c.slug}` or `trust status {c.slug}`.\n"
                "Readiness signal from the monitor; not an audit opinion.\n")
        outbox.write_message(c.dir, v["owner_role"], subject, body, kind="alert")
        return f"AUTOMATION {rule.id}: message for {v['owner_role']} written to outbox"
    return f"AUTOMATION {rule.id}: {v['control']} {v['from']} -> {v['to']}"


def monitor_hook(c, old_status: dict, new_status: dict, change_lines: list[str]) -> list[str]:
    """MONITOR_HOOKS entry. Fires each matching action exactly once per change line."""
    try:
        todo = plan(c, new_status, change_lines)
    except ValueError as exc:
        return [f"AUTOMATION-ERROR {exc}"]
    return [execute(c, rule, action, v) for rule, action, v in todo]
