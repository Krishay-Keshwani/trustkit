import subprocess

from trustkit.cli import main
from trustkit.client import client_dir


def no_identity(monkeypatch, tmp_path):
    """Simulate a fresh machine: no global/system git identity, no author env vars."""
    empty = tmp_path / "empty.gitconfig"
    empty.write_text("", encoding="utf-8")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(empty))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for k in ("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL", "EMAIL"):
        monkeypatch.delenv(k, raising=False)


def log(d):
    return subprocess.run(["git", "-C", str(d), "log", "--format=%an <%ae>|%s"], capture_output=True, text=True).stdout


def test_client_init_and_commands_commit_without_global_identity(trust_home, monkeypatch, tmp_path):
    no_identity(monkeypatch, tmp_path)
    assert main(["client", "init", "acme", "--name", "Acme", "--frameworks", "soc2-2017"]) == 0
    assert main(["policy", "init", "acme"]) == 0
    d = client_dir("acme")
    out = log(d)
    assert "trustkit <trustkit@localhost.invalid>|init acme" in out and "policies: init" in out
    assert subprocess.run(["git", "-C", str(d), "status", "--porcelain"], capture_output=True, text=True).stdout == ""


def test_existing_repo_without_identity_is_repaired_at_commit(trust_home, monkeypatch, tmp_path):
    no_identity(monkeypatch, tmp_path)
    assert main(["--no-git", "client", "init", "acme", "--name", "Acme", "--frameworks", "soc2-2017"]) == 0
    d = client_dir("acme")
    subprocess.run(["git", "init", "-q", str(d)], check=True)                 # an old repo with no identity
    assert main(["policy", "init", "acme"]) == 0
    assert "policies: init" in log(d)


def test_configured_identity_is_respected(trust_home, monkeypatch, tmp_path):
    no_identity(monkeypatch, tmp_path)
    monkeypatch.setenv("GIT_AUTHOR_NAME", "Analyst")
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "analyst@example.com")
    monkeypatch.setenv("GIT_COMMITTER_NAME", "Analyst")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "analyst@example.com")
    assert main(["client", "init", "acme", "--name", "Acme", "--frameworks", "soc2-2017"]) == 0
    assert "Analyst <analyst@example.com>|init acme" in log(client_dir("acme"))
