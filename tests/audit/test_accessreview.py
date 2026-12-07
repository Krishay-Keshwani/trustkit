import json

import pytest

from audit_helpers import NOW, dt
from trustkit import accessreview as AR
from trustkit.cli import main
from trustkit.client import client_dir
from trustkit.commands._util import ctx
from trustkit.datasets import identities, write_snapshot
from trustkit.status import compute

ROWS = [
    {"system": "okta", "email": "carol@example.com", "username": "carol", "is_admin": False, "status": "active",
     "last_login": "2026-11-30T09:00:00Z"},
    {"system": "okta", "email": "alice@example.com", "username": "alice", "is_admin": True, "status": "active",
     "last_login": "2026-11-29T09:00:00Z"},
    {"system": "okta", "email": "bob@example.com", "username": "bob", "is_admin": False, "status": "suspended",
     "last_login": None},
    {"system": "okta", "email": "gone@example.com", "username": "gone", "is_admin": False, "status": "deprovisioned"},
    {"system": "github", "email": "alice@example.com", "username": "alice-gh", "is_admin": True, "status": "active"},
]


@pytest.fixture
def seeded(acme):
    c = ctx(acme)
    write_snapshot(c.dir, c.store, c.program, "accounts", "idp", [dict(r) for r in ROWS], now=dt(2026, 11, 30))
    return c


def test_create_campaign_from_latest_snapshot(seeded):
    k = AR.create_campaign(seeded, "okta", "CTO", now=NOW)
    assert k.id == "AR-okta-20261201" and k.reviewer_role == "CTO" and k.status == "open"
    assert [i.username for i in k.items] == ["alice", "bob", "carol"]          # sorted, deprovisioned and github excluded
    assert [i.n for i in k.items] == [1, 2, 3]
    assert k.items[0].is_admin is True and k.items[0].person_id and "@" not in k.items[0].person_id
    assert k.items[1].last_login is None and k.source_snapshots == ["datasets/accounts/idp/2026-11-30.jsonl"]
    assert (seeded.dir / "campaigns" / f"{k.id}.yaml").exists()
    assert AR.create_campaign(seeded, "OKTA", now=NOW).id == "AR-okta-20261201-2"       # no id collision
    assert AR.create_campaign(seeded, "okta", now=NOW).reviewer_role == "Head of Engineering"


def test_create_errors(acme):
    c = ctx(acme)
    with pytest.raises(ValueError, match="no accounts snapshot"):
        AR.create_campaign(c, "okta")
    write_snapshot(c.dir, c.store, c.program, "accounts", "idp", [dict(ROWS[0])], now=dt(2026, 11, 30))
    with pytest.raises(ValueError, match="no active accounts for system 'nope'.*okta"):
        AR.create_campaign(c, "nope")


def test_decide_and_complete_requires_all_decided(seeded):
    k = AR.create_campaign(seeded, "okta", now=NOW)
    AR.decide(seeded, k.id, 1, "keep", "owner", now=NOW)
    AR.decide(seeded, k.id, 2, "revoke", "left the team", now=NOW)
    with pytest.raises(ValueError, match="1 item.*undecided: 3"):
        AR.complete(seeded, k.id, "CTO", now=NOW)
    assert seeded.store.entries() == seeded.store.entries()[:1]                  # nothing written on failure
    for bad in (0, 4):
        with pytest.raises(ValueError, match="between 1 and 3"):
            AR.decide(seeded, k.id, bad, "keep")
    with pytest.raises(ValueError):
        AR.decide(seeded, k.id, 3, "maybe")
    AR.decide(seeded, k.id, 3, "keep", now=NOW)
    AR.decide(seeded, k.id, 2, "keep", "reinstated", now=NOW)                    # decisions may change before completion
    AR.decide(seeded, k.id, 2, "revoke", "left the team", now=NOW)
    done, revoke = AR.complete(seeded, k.id, "CTO", now=NOW)
    assert [i.username for i in revoke] == ["bob"]
    assert done.status == "completed" and done.completed_by == "CTO" and done.evidence_id == "EV-000002"
    with pytest.raises(ValueError, match="already completed"):
        AR.complete(seeded, k.id, "CTO")
    with pytest.raises(ValueError, match="final"):
        AR.decide(seeded, k.id, 1, "revoke")


def test_completion_writes_iam02_evidence_and_passes_spec(seeded):
    k = AR.create_campaign(seeded, "okta", "CTO", now=NOW)
    for n, d in ((1, "keep"), (2, "revoke"), (3, "keep")):
        AR.decide(seeded, k.id, n, d, now=NOW)
    AR.complete(seeded, k.id, "CTO", now=NOW)
    e = seeded.store.entries()[-1]
    assert e["spec"] == "IAM-02.M1" and e["campaign"] == k.id and e["source"] == "access-review"
    body = json.loads((seeded.dir / "evidence" / e["path"]).read_text(encoding="utf-8"))
    assert (body["accounts_reviewed"], body["kept"], body["to_revoke"], body["admin_accounts_reviewed"]) == (3, 2, 1, 1)
    assert body["revoke_list"][0]["username"] == "bob" and body["completed_by"] == "CTO"
    assert body["source_snapshots"] == [{"path": "datasets/accounts/idp/2026-11-30.jsonl", "evidence": "EV-000001"}]
    assert len(body["decisions"]) == 3
    assert "carol@example.com" not in json.dumps(body)                          # pseudonymous ids only
    assert seeded.store.verify() == []
    st = compute(seeded.catalog, seeded.program, seeded.store.entries(), now=NOW)
    assert st["controls"]["IAM-02"]["specs"]["IAM-02.M1"]["status"] == "pass"


def test_cli_flow_prints_revoke_list(seeded, capsys):
    base = ["--no-git", "access-review"]
    assert main(base + ["create", "acme", "--system", "okta", "--reviewer-role", "CTO"]) == 0
    cid = [x for x in capsys.readouterr().out.split() if x.startswith("AR-")][0].rstrip(":")
    assert main(base + ["complete", "acme", cid, "--by", "CTO"]) == 2           # nothing decided yet
    assert main(base + ["decide", "acme", cid, "--item", "1", "--keep"]) == 0
    assert main(base + ["decide", "acme", cid, "--item", "2", "--revoke", "--note", "left"]) == 0
    assert main(base + ["decide", "acme", cid, "--item", "3", "--keep"]) == 0
    capsys.readouterr()
    assert main(base + ["list", "acme"]) == 0 and "3/3 decided" in capsys.readouterr().out
    assert main(base + ["complete", "acme", cid, "--by", "CTO"]) == 0
    out = capsys.readouterr().out
    assert "REVOKE okta bob" in out and "never revokes" in out and "1 to revoke" in out
    assert main(base + ["show", "acme", cid]) == 0
    assert main(base + ["show", "acme", "missing"]) == 2
