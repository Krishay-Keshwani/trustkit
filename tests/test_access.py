import pytest

from trustkit.access import agent_may_read, agent_rules
from trustkit.cli import main
from trustkit.client import load_program
from trustkit.models import Program


def prog(level):
    return Program.model_validate({"slug": "a", "name": "A", "frameworks": ["soc2-2017"], "agent_access": level})


def test_default_is_pseudonymised():
    assert Program.model_validate({"slug": "a", "name": "A", "frameworks": ["soc2-2017"]}).agent_access == "pseudonymised"


@pytest.mark.parametrize("level,path,ok", [
    ("status-only", "status/latest.json", True),
    ("status-only", "policies/access-control.md", True),
    ("status-only", "reports/soc2-2017-20261201.md", True),
    ("status-only", "datasets/accounts/okta/2026-12-01.jsonl", False),
    ("status-only", "evidence/manifest.jsonl", False),
    ("pseudonymised", "datasets/accounts/okta/2026-12-01.jsonl", True),
    ("pseudonymised", "evidence/manifest.jsonl", True),
    ("pseudonymised", "evidence/files/2026-12-01_000001_policy.pdf", False),
    ("full", "evidence/files/2026-12-01_000001_policy.pdf", True),
    ("full", "datasets/_identities.jsonl", False),
    ("full", "datasets/.salt", False),
    ("full", "../other-client/program.yaml", False),
])
def test_agent_may_read(level, path, ok):
    assert agent_may_read(prog(level), path) is ok


def test_rules_text_names_level_and_forbidden_files():
    text = agent_rules(prog("status-only"))
    assert "status-only" in text and "_identities.jsonl" in text and "datasets/" in text


def test_cli_show_and_set_preserves_header(trust_home, capsys):
    main(["--no-git", "client", "init", "acme", "--name", "Acme", "--frameworks", "soc2-2017"])
    assert main(["--no-git", "client", "access", "acme"]) == 0
    assert "pseudonymised" in capsys.readouterr().out
    assert main(["--no-git", "client", "access", "acme", "--set", "status-only"]) == 0
    assert load_program("acme").agent_access == "status-only"
    text = (trust_home / "clients" / "acme" / "program.yaml").read_text(encoding="utf-8")
    assert text.startswith("# Compliance program definition")
    assert main(["--no-git", "client", "access", "acme", "--set", "everything"]) == 2


def test_task_body_carries_access_rules(trust_home, monkeypatch):
    import subprocess as sp
    seen = {}
    monkeypatch.setattr(sp, "run", lambda cmd, **k: seen.setdefault("cmd", cmd) and type("R", (), {"returncode": 0})())
    main(["--no-git", "client", "init", "acme", "--name", "Acme", "--frameworks", "soc2-2017"])
    main(["--no-git", "client", "access", "acme", "--set", "status-only"])
    assert main(["task", "acme", "Gap review", "Review gaps"]) == 0
    body = seen["cmd"][seen["cmd"].index("--body") + 1]
    assert "status-only" in body and "datasets/" in body
