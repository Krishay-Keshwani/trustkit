"""Playbook templates (playbooks/*.yaml) that expand into a dependency-ordered kanban task graph.

Each step is a `task` (assigned to the grc profile) or an `approval` (assigned to a human name that no
Hermes profile resolves to, so no worker ever claims it). A step depends on its parents through
`hermes kanban create --parent`, so it stays in todo until every parent is done; approval steps are the
parents of whatever must wait for the human decision.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
from pathlib import Path
from typing import Callable, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

DEFAULT_APPROVER = "krishay"
WORKER = "grc"
_ID = re.compile(r"\bt_[0-9a-f]+\b")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Step(_Strict):
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]*$")
    title: str = Field(min_length=1)
    kind: Literal["task", "approval"]
    body: str = Field(min_length=1)
    depends_on: list[str] = Field(default_factory=list)


class Playbook(_Strict):
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]*$")
    title: str
    description: str = ""
    steps: list[Step] = Field(min_length=1)

    @model_validator(mode="after")
    def _graph(self):
        ids = [s.id for s in self.steps]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate step ids")
        for s in self.steps:
            for d in s.depends_on:
                if d not in ids:
                    raise ValueError(f"step {s.id} depends on unknown step {d}")
                if d == s.id:
                    raise ValueError(f"step {s.id} depends on itself")
        order(self)  # raises on cycles
        return self


def playbooks_dir() -> Path:
    return Path(os.environ.get("TRUST_PLAYBOOKS", Path(__file__).resolve().parents[2] / "playbooks"))


def load_all(root: Path | None = None) -> dict[str, Playbook]:
    root = Path(root or playbooks_dir())
    out: dict[str, Playbook] = {}
    for f in sorted(root.glob("*.yaml")) if root.is_dir() else []:
        try:
            pb = Playbook.model_validate(yaml.safe_load(f.read_text(encoding="utf-8")))
        except (ValidationError, yaml.YAMLError) as exc:
            raise ValueError(f"{f.name}: invalid playbook ({str(exc).splitlines()[0]})") from None
        if pb.id != f.stem:
            raise ValueError(f"{f.name}: playbook id {pb.id!r} must equal the file name")
        out[pb.id] = pb
    return out


def get(name: str, root: Path | None = None) -> Playbook:
    books = load_all(root)
    if name not in books:
        raise ValueError(f"unknown playbook {name!r}; known: {', '.join(sorted(books)) or 'none'}")
    return books[name]


def order(pb: Playbook) -> list[Step]:
    """Topological order, stable with respect to file order. Raises ValueError on a cycle."""
    done: list[Step] = []
    seen: set[str] = set()
    remaining = list(pb.steps)
    while remaining:
        ready = [s for s in remaining if all(d in seen for d in s.depends_on)]
        if not ready:
            raise ValueError("dependency cycle among steps: " + ", ".join(s.id for s in remaining))
        s = ready[0]
        done.append(s)
        seen.add(s.id)
        remaining.remove(s)
    return done


def task_body(slug: str, workdir: str, board: str, pb: Playbook, s: Step) -> str:
    where = f"Playbook {pb.id}, step {s.id}."
    if s.kind == "approval":
        return (f"APPROVAL GATE for a human (not for an agent to action). Client: {slug}. {where} {s.body} "
                f"When you have approved, complete it with: hermes kanban --board {board} complete <this task id>. "
                "Dependent steps wait until then.")
    return (f"Client: {slug}. Work only inside {workdir}; read program.yaml and engagement.md first. "
            f"Use the `trust` CLI for evidence and status; never write evidence files by hand. {where} {s.body}")


def build_create(slug: str, workdir: str, pb: Playbook, s: Step, parent_ids: list[str], approver: str) -> list[str]:
    board = f"grc-{slug}"
    return ["hermes", "kanban", "--board", board, "create", s.title,
            "--assignee", approver if s.kind == "approval" else WORKER,
            "--workspace", f"dir:{workdir}", "--max-retries", "1",
            "--idempotency-key", f"playbook:{slug}:{pb.id}:{s.id}",
            "--body", task_body(slug, workdir, board, pb, s), "--json",
            *[x for pid in parent_ids for x in ("--parent", pid)]]


def parse_task_id(stdout: str) -> str:
    try:
        data = json.loads(stdout)
        if isinstance(data, dict):
            for k in ("id", "task_id"):
                if isinstance(data.get(k), str):
                    return data[k]
    except json.JSONDecodeError:
        pass
    m = _ID.search(stdout)
    if not m:
        raise ValueError("could not read the task id from `hermes kanban create` output")
    return m.group(0)


def run(slug: str, workdir: str, pb: Playbook, *, approver: str = DEFAULT_APPROVER, dry_run: bool = False,
        runner: Callable[..., subprocess.CompletedProcess] | None = None, emit: Callable[[str], None] = print) -> int:
    """Create the tasks in dependency order. Returns a process-style exit code."""
    runner = runner or subprocess.run
    steps = order(pb)
    board = f"grc-{slug}"
    if not dry_run:
        r = runner(["hermes", "kanban", "boards", "list"], capture_output=True, text=True)
        if r.returncode != 0 or not re.search(rf"(^|\s){re.escape(board)}(\s|$)", r.stdout or ""):
            raise ValueError(f"kanban board {board} not found; create it with: trust client init <slug> --name ... --board")
    ids: dict[str, str] = {}
    for s in steps:
        parents = [ids[d] if not dry_run else f"<id:{d}>" for d in s.depends_on]
        cmd = build_create(slug, workdir, pb, s, parents, approver)
        if dry_run:
            emit(shlex.join(cmd))
            ids[s.id] = f"<id:{s.id}>"
            continue
        r = runner(cmd, capture_output=True, text=True)
        if r.returncode != 0:
            emit(f"step {s.id}: hermes kanban create failed (exit {r.returncode}); re-run is safe, existing steps are deduplicated")
            return 1
        ids[s.id] = parse_task_id(r.stdout or "")
        emit(f"{s.kind:8} {s.id} -> {ids[s.id]}" + (f" (waits for {', '.join(s.depends_on)})" if s.depends_on else ""))
    emit(f"{len(steps)} step(s) {'planned' if dry_run else 'created'} on board {board}")
    return 0
