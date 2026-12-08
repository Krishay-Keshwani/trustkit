import pytest

from trustkit.cli import main


@pytest.fixture
def acme(trust_home):
    assert main(["--no-git", "client", "init", "acme", "--name", "Acme Widgets",
                 "--frameworks", "soc2-2017,iso27001-2022"]) == 0
    return "acme"


@pytest.fixture
def cdir(trust_home, acme):
    return trust_home / "clients" / acme


@pytest.fixture
def run(capsys):
    """run(*argv) -> (exit code, stdout)"""
    def _run(*argv):
        capsys.readouterr()
        rc = main(["--no-git", *argv])
        return rc, capsys.readouterr().out
    return _run
