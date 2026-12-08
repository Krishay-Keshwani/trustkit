import subprocess

from trustkit.cli import main
from trustkit.client import client_dir
from trustkit.repo_guard import check_client_repo
import pytest


@pytest.fixture(autouse=True)
def git_identity(monkeypatch):
    for k, v in {"GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "test@example.com",
                 "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "test@example.com"}.items():
        monkeypatch.setenv(k, v)


def init(slug="acme"):
    assert main(["client", "init", slug, "--name", "Acme", "--frameworks", "soc2-2017"]) == 0
    return client_dir(slug)


def test_init_installs_pre_push_hook_that_refuses(trust_home, tmp_path):
    d = init()
    hook = d / ".git" / "hooks" / "pre-push"
    assert hook.exists() and "client data" in hook.read_text(encoding="utf-8")
    bare = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True)
    subprocess.run(["git", "-C", str(d), "remote", "add", "origin", str(bare)], check=True)
    r = subprocess.run(["git", "-C", str(d), "push", "-q", "origin", "HEAD:refs/heads/main"], capture_output=True, text=True)
    assert r.returncode != 0
    assert subprocess.run(["git", "--git-dir", str(bare), "rev-parse", "--verify", "-q", "main"],
                          capture_output=True).returncode != 0      # nothing arrived


def test_check_flags_remote_and_missing_hook(trust_home):
    d = init()
    assert check_client_repo(d) == []
    subprocess.run(["git", "-C", str(d), "remote", "add", "origin", "https://github.com/x/y.git"], check=True)
    (d / ".git" / "hooks" / "pre-push").unlink()
    problems = check_client_repo(d)
    assert any("remote" in p and "origin" in p for p in problems)
    assert any("pre-push" in p for p in problems)
    assert all("github.com/x/y" not in p for p in problems)          # never print remote URLs


def test_doctor_exit_codes_and_fix(trust_home, capsys):
    d = init()
    assert main(["doctor"]) == 0
    (d / ".git" / "hooks" / "pre-push").unlink()
    assert main(["doctor"]) == 1
    assert main(["doctor", "--fix"]) == 0
    assert (d / ".git" / "hooks" / "pre-push").exists()
    subprocess.run(["git", "-C", str(d), "remote", "add", "origin", "https://example.com/r.git"], check=True)
    assert main(["doctor", "--fix"]) == 1                              # --fix never removes remotes
    assert "SECURITY" in capsys.readouterr().out


def test_monitor_reports_remote(trust_home, capsys):
    d = init()
    subprocess.run(["git", "-C", str(d), "remote", "add", "origin", "https://example.com/r.git"], check=True)
    main(["monitor", "acme"])
    assert "SECURITY" in capsys.readouterr().out
