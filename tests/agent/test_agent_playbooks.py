"""Playbooks: template validity, ordering, kanban command construction (subprocess mocked)."""
import json
import shlex
import subprocess
from pathlib import Path

import pytest
import yaml

from trustkit import playbooks
from trustkit.cli import main

NAMES = {"new-soc2-client", "new-iso27001-client", "annual-risk-assessment", "vendor-onboarding", "incident-tabletop"}


def test_repo_templates_load_and_are_valid():
    books = playbooks.load_all()
    assert set(books) == NAMES
    for pb in books.values():
        assert any(s.kind == "approval" for s in pb.steps)
        order = [s.id for s in playbooks.order(pb)]
        for s in pb.steps:                                   # parents always come first
            assert all(order.index(d) < order.index(s.id) for d in s.depends_on)
        text = json.dumps(pb.model_dump()).lower()
        assert "compliant" not in text.replace("non-compliant", "")


def mk(steps, id_="x"):
    return playbooks.Playbook.model_validate({"id": id_, "title": "T", "steps": steps})


def st(id_, deps=(), kind="task"):
    return {"id": id_, "title": id_.upper(), "kind": kind, "body": "do " + id_, "depends_on": list(deps)}


def test_schema_rejects_bad_graphs():
    for bad in ([st("a", ["b"])], [st("a", ["a"])], [st("a", ["b"]), st("b", ["a"])], [st("a"), st("a")]):
        with pytest.raises(ValueError):
            mk(bad)
    with pytest.raises(ValueError):
        mk([{**st("a"), "kind": "shell"}])
    with pytest.raises(ValueError):
        mk([{**st("a"), "extra": 1}])


def test_order_is_stable_topological():
    pb = mk([st("c", ["a", "b"]), st("a"), st("b", ["a"])])
    assert [s.id for s in playbooks.order(pb)] == ["a", "b", "c"]


class FakeHermes:
    def __init__(self, boards="grc-acme", fail_on=None):
        self.calls, self.n, self.boards, self.fail_on = [], 0, boards, fail_on

    def __call__(self, cmd, **kw):
        self.calls.append(cmd)
        if cmd[:4] == ["hermes", "kanban", "boards", "list"]:
            return subprocess.CompletedProcess(cmd, 0, f"SLUG NAME COUNTS\n  {self.boards}   X  done=1\n", "")
        self.n += 1
        if self.fail_on == self.n:
            return subprocess.CompletedProcess(cmd, 1, "", "boom")
        return subprocess.CompletedProcess(cmd, 0, json.dumps({"id": f"t_{self.n:04x}"}), "")


def creates(h):
    return [c for c in h.calls if "create" in c]


def test_run_creates_in_order_with_parents_and_assignees():
    pb = mk([st("a"), st("ok", ["a"], "approval"), st("b", ["ok"]), st("c", ["a", "ok"])])
    h = FakeHermes()
    out = []
    assert playbooks.run("acme", "C:/Users/x/compliance/clients/acme", pb, runner=h, emit=out.append) == 0
    cs = creates(h)
    assert [c[c.index("create") + 1] for c in cs] == ["A", "OK", "B", "C"]
    assert all(c[:5] == ["hermes", "kanban", "--board", "grc-acme", "create"] for c in cs)
    assign = {c[5]: c[c.index("--assignee") + 1] for c in cs}
    assert assign == {"A": "grc", "OK": "krishay", "B": "grc", "C": "grc"}
    parents = {c[5]: [c[i + 1] for i, x in enumerate(c) if x == "--parent"] for c in cs}
    assert parents == {"A": [], "OK": ["t_0001"], "B": ["t_0002"], "C": ["t_0001", "t_0002"]}
    keys = {c[c.index("--idempotency-key") + 1] for c in cs}
    assert "playbook:acme:x:ok" in keys and len(keys) == 4
    for c in cs:
        assert "dir:C:/Users/x/compliance/clients/acme" in c and "--json" in c
    ok_body = cs[1][cs[1].index("--body") + 1]
    assert "APPROVAL GATE" in ok_body and "complete" in ok_body
    assert "Work only inside C:/Users/x/compliance/clients/acme" in cs[0][cs[0].index("--body") + 1]


def test_custom_approver():
    pb = mk([st("a", kind="approval")])
    h = FakeHermes()
    playbooks.run("acme", "C:/w", pb, approver="alice-lead", runner=h, emit=lambda s: None)
    assert creates(h)[0][creates(h)[0].index("--assignee") + 1] == "alice-lead"


def test_failure_stops_and_reports():
    pb = mk([st("a"), st("b", ["a"]), st("c", ["b"])])
    h = FakeHermes(fail_on=2)
    out = []
    assert playbooks.run("acme", "C:/w", pb, runner=h, emit=out.append) == 1
    assert len(creates(h)) == 2 and any("failed" in o for o in out)


def test_missing_board_is_an_error():
    pb = mk([st("a")])
    with pytest.raises(ValueError, match="board grc-acme not found"):
        playbooks.run("acme", "C:/w", pb, runner=FakeHermes(boards="grc-other"), emit=lambda s: None)


def test_parse_task_id_variants():
    assert playbooks.parse_task_id('{"id": "t_ab12"}') == "t_ab12"
    assert playbooks.parse_task_id("created task t_ef5d on board") == "t_ef5d"
    with pytest.raises(ValueError):
        playbooks.parse_task_id("nothing")


def make_client(trust_home):
    main(["--no-git", "client", "init", "acme", "--name", "Acme", "--frameworks", "soc2-2017"])


def test_cli_list(trust_home, capsys):
    assert main(["playbook", "list"]) == 0
    out = capsys.readouterr().out
    assert "new-soc2-client" in out and "5 playbooks" in out


def test_cli_dry_run_prints_commands_and_runs_nothing(trust_home, capsys, monkeypatch):
    make_client(trust_home)
    calls = []
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: calls.append(a) or subprocess.CompletedProcess(a, 0, "", ""))
    assert main(["playbook", "run", "acme", "vendor-onboarding", "--dry-run"]) == 0
    out = capsys.readouterr().out.strip().splitlines()
    assert calls == []
    cmds = [shlex.split(l) for l in out if l.startswith("hermes ")]
    assert len(cmds) == 6 and "<id:score>" in cmds[4]
    approve = cmds[4]
    assert approve[approve.index("--assignee") + 1] == "krishay"
    assert out[-1].startswith("6 step(s) planned")


def test_cli_run_uses_hermes_and_unknown_inputs_fail(trust_home, capsys, monkeypatch):
    make_client(trust_home)
    h = FakeHermes()
    monkeypatch.setattr(subprocess, "run", h)
    assert main(["playbook", "run", "acme", "incident-tabletop"]) == 0
    assert len(creates(h)) == 7
    assert main(["playbook", "run", "acme", "nope", "--dry-run"]) == 2
    assert main(["playbook", "run", "ghost", "vendor-onboarding", "--dry-run"]) == 2
