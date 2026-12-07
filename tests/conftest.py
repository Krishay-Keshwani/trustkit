from pathlib import Path

import pytest

from trustkit.catalog import Catalog

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def catalog():
    return Catalog(ROOT / "catalog")


@pytest.fixture
def trust_home(tmp_path, monkeypatch):
    monkeypatch.setenv("TRUST_HOME", str(tmp_path))
    return tmp_path
