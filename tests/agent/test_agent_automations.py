"""Automation rules: strict schema, matching, fires exactly once per monitor change line."""
import subprocess

import pytest
import yaml

from trustkit import automations, outbox
from trustkit.cli import main
from trustkit.client import client_dir

RULES = {"rules": [
    {"id": "pol-missing", "when": {"control": "POL-*", "to": ["no-evidence"], "from": ["new"]},
     "do": [{"create_task": {"title": "Evidence for {control}", "body": "{control} ({title}) is {to}; owner {owner_role}."}},
            {"notify_owner": {}}, {"log": {}}]},
    {"id": "iam-fail", "when": {"control": "IAM-*", "to": ["fail"], "framework": "soc2-2017"},
     "do": [{"log": {}}]},
]}


def make_client(trust_home, rules=RULES, fw="soc2-2017"):
    main(["--no-git", "client", "init", "acme", "--name", "Acme", "--frameworks", fw])
    d = client_dir("acme")
    if rules is not None:
        (d / "automations.yaml").write_text(yaml.safe_dump(rules), encoding="utf-8")
    return d


@pytest.fixture
def tasks(monkeypatch):
    calls = []
    monkeypatch.setattr(automations, "run_task", lambda slug, title, body: calls.append((slug, title, body)) or 0)
    return calls


# ------------------------------------------------------------------ schema
@pytest.mark.parametrize("bad", [
    {"rules": [{"id": "a", "when": {"control": "X", "to": ["fail"]}, "do": [], }]},                       # empty do
    {"rules": [{"id": "a", "when": {"control": "X", "to": ["bogus"]}, "do": [{"log": {}}]}]},              # bad status
    {"rules": [{"id": "a", "when": {"control": "X", "to": []}, "do": [{"log": {}}]}]},                      # empty to
    {"rules": [{"id": "a", "when": {"control": "X", "to": ["fail"], "extra": 1}, "do": [{"log": {}}]}]},    # unknown key
    {"rules": [{"id": "a", "when": {"control": "X", "to": ["fail"]}, "do": [{"log": {}, "notify_owner": {}}]}]},
    {"rules": [{"id": "a", "when": {"control": "X", "to": ["fail"]}, "do": [{"shell": {"cmd": "rm -rf /"}}]}]},
    {"rules": [{"id": "a", "when": {"control": "X", "to": ["fail"]}, "do": [{"create_task": {"title": "t"}}]}]},
    {"rules": [{"id": "a", "when": {"control": "X", "to": ["fail"]}, "do": [{"log": {}}]},
               {"id": "a", "when": {"control": "Y", "to": ["fail"]}, "do": [{"log": {}}]}]},               # duplicate id
    {"rulez": []},
])
def test_schema_rejects(trust_home, bad):
    d = make_client(trust_home, bad)
    with pytest.raises(ValueError):
        automations.load(d)


def test_schema_accepts_and_missing_file_is_empty(trust_home):
    d = make_client(trust_home)
    assert [r.id for r in automations.load(d).rules] == ["pol-missing", "iam-fail"]
    (d / "automations.yaml").unlink()
    assert automations.load(d).rules == []


# ------------------------------------------------------------------ matching
def test_parse_change_ignores_readiness_lines():
    assert automations.parse_change("IAM-01: pass -> fail") == ("IAM-01", "pass", "fail")
    assert automations.parse_change("IAM-01: new -> no-evidence") == ("IAM-01", "new", "no-evidence")
    assert automations.parse_change("soc2-2017 readiness: 10.0% -> 20.0%") is None


def test_matching_rules(trust_home):
    d = make_client(trust_home)
    rule = automations.load(d).rules[1]
    st = {"frameworks": {"soc2-2017": {"requirements": {"CC6.1": {"controls": ["IAM-01"]}}}}}
    assert automations.matches(rule, "IAM-01", "pass", "fail", st)
    assert not automations.matches(rule, "IAM-01", "pass", "stale", st)          # to
    assert not automations.matches(rule, "IAM-02", "pass", "fail", st)           # not in framework
    assert not automations.matches(rule, "LOG-01", "pass", "fail", st)           # glob


def test_from_filter(trust_home):
    d = make_client(trust_home)
    rule = automations.load(d).rules[0]
    assert automations.matches(rule, "POL-01", "new", "no-evidence", {})
    assert not automations.matches(rule, "POL-01", "pass", "no-evidence", {})


# ------------------------------------------------------------------ firing
def test_hook_fires_once_per_change_line(trust_home, tasks):
    d = make_client(trust_home)
    from trustkit.commands._util import ctx
    c = ctx("acme")
    lines = automations.monitor_hook(c, {}, {}, ["POL-01: new -> no-evidence", "soc2-2017 readiness: new -> 0.0%"])
    assert len(tasks) == 1 and tasks[0][0] == "acme"
    assert tasks[0][1] == "Evidence for POL-01"
    assert "owner" in tasks[0][2] and "POL-01" in tasks[0][2]
    assert len(outbox.list_outbox(d)) == 1
    assert len([x for x in lines if "task" in x]) == 1 and len(lines) == 3
    # a different change line fires again; the same hook call with no lines fires nothing
    assert automations.monitor_hook(c, {}, {}, []) == []
    assert len(tasks) == 1


def test_monitor_fires_once_then_never_again(trust_home, tasks, capsys):
    d = make_client(trust_home)
    assert main(["--no-git", "monitor", "acme"]) == 0
    first = capsys.readouterr().out
    n = len(tasks)
    assert n >= 1 and all(t[1].startswith("Evidence for POL-") for t in tasks)
    assert len({t[1] for t in tasks}) == n                     # one task per control, no duplicates
    assert "AUTOMATION pol-missing" in first
    assert main(["--no-git", "monitor", "acme"]) == 0          # no status change -> nothing fires
    assert len(tasks) == n
    assert "AUTOMATION" not in capsys.readouterr().out
    assert len(outbox.list_outbox(d)) == n


def test_invalid_automations_do_not_break_monitor(trust_home, tasks, capsys):
    d = make_client(trust_home, {"rules": [{"id": "a"}]})
    assert main(["--no-git", "monitor", "acme"]) == 0
    assert "AUTOMATION-ERROR" in capsys.readouterr().out and tasks == []


def test_run_task_uses_trust_task_subprocess(monkeypatch):
    seen = []
    monkeypatch.setattr(subprocess, "run", lambda cmd, **k: seen.append(cmd) or subprocess.CompletedProcess(cmd, 0))
    assert automations.run_task("acme", "T", "B") == 0
    assert seen[0][-4:] == ["task", "acme", "T", "B"]


def test_failed_task_is_reported_not_raised(trust_home, monkeypatch):
    d = make_client(trust_home)
    monkeypatch.setattr(automations, "run_task", lambda *a: 3)
    from trustkit.commands._util import ctx
    out = automations.monitor_hook(ctx("acme"), {}, {}, ["POL-01: new -> no-evidence"])
    assert any("FAILED (exit 3)" in x for x in out)


def test_outbox_gitignored_and_addresses_not_printed(trust_home, tasks, capsys):
    d = make_client(trust_home)
    (d / "owners.yaml").write_text(yaml.safe_dump({"Head of Engineering": ["alice@example.com"]}), encoding="utf-8")
    from trustkit.commands._util import ctx
    c = ctx("acme")
    out = automations.monitor_hook(c, {}, {}, ["IAM-01: new -> no-evidence"] )
    assert out == []
    rules = {"rules": [{"id": "r", "when": {"control": "IAM-01", "to": ["fail"]}, "do": [{"notify_owner": {}}]}]}
    (d / "automations.yaml").write_text(yaml.safe_dump(rules), encoding="utf-8")
    out = automations.monitor_hook(c, {}, {}, ["IAM-01: pass -> fail"])
    assert out and "alice@example.com" not in " ".join(out)
    eml = outbox.read_message(outbox.list_outbox(d)[0])
    assert eml["To"] == "alice@example.com" and eml["X-Owner-Role"] == "Head of Engineering"
    gi = (d / ".gitignore").read_text(encoding="utf-8")
    assert "owners.yaml" in gi and "outbox/" in gi


# ------------------------------------------------------------------ CLI
def test_cli_list_and_dry_run(trust_home, tasks, capsys):
    d = make_client(trust_home)
    assert main(["automation", "list", "acme"]) == 0
    out = capsys.readouterr().out
    assert "pol-missing" in out and "2 rule(s)" in out
    assert main(["automation", "test", "acme", "--control", "IAM-01", "--to", "fail"]) == 0
    out = capsys.readouterr().out
    assert "iam-fail" in out and "nothing was executed" in out
    assert main(["automation", "test", "acme", "--control", "POL-01", "--to", "no-evidence", "--from", "new"]) == 0
    out = capsys.readouterr().out
    assert "would create task 'Evidence for POL-01'" in out and "3 action(s)" in out
    assert tasks == [] and outbox.list_outbox(d) == []
    assert main(["automation", "test", "acme", "--control", "NOPE-1", "--to", "fail"]) == 2
