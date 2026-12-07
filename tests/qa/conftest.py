"""Shared fixtures for the qa stream."""
import pytest
from qa_fixtures import NOW, PASSING, POLICY_APPROVED, POLICY_DRAFT

from trustkit.catalog import Catalog
from trustkit.client import init_client
from trustkit.commands._util import ctx


@pytest.fixture
def client(trust_home):
    """slug 'acme', SOC 2 + ISO 27001, evidence for the PASSING controls only."""
    cat = Catalog()
    d = init_client("acme", "Acme Test Co", ["soc2-2017", "iso27001-2022"], cat, run_git=False)
    c = ctx("acme")
    for cid in PASSING:
        for spec in cat.controls[cid].evidence:
            c.store.add_bytes(b"synthetic evidence", name=f"{spec.id}.txt", now=NOW,
                              meta={"source": "manual", "spec": spec.id, "method": "synthetic"})
    (d / "policies" / "data-retention.md").write_text(POLICY_APPROVED, encoding="utf-8")
    (d / "policies" / "secrets.md").write_text(POLICY_DRAFT, encoding="utf-8")
    return ctx("acme")
