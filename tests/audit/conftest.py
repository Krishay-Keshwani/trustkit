import pytest
import yaml

from trustkit.cli import main
from trustkit.client import client_dir
from trustkit.commands._util import ctx

@pytest.fixture
def acme(trust_home):
    """A synthetic client `acme` scoped to SOC 2 + ISO 27001 (no git)."""
    assert main(["--no-git", "client", "init", "acme", "--name", "Acme Test Co",
                 "--frameworks", "soc2-2017,iso27001-2022"]) == 0
    return "acme"


@pytest.fixture
def edit_program(acme):
    def _edit(**changes):
        f = client_dir(acme) / "program.yaml"
        data = yaml.safe_load(f.read_text(encoding="utf-8"))
        data.update(changes)
        f.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
        return ctx(acme)
    return _edit


@pytest.fixture
def c(acme):
    return ctx(acme)
