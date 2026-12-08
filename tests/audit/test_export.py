import hashlib
import json
import shutil
import zipfile
from datetime import date
from pathlib import Path

import pytest
import yaml

from audit_helpers import NOW, dt
from trustkit import audits as A
from trustkit.cli import main
from trustkit.commands._util import ctx
from trustkit.datasets import identities, write_snapshot
from trustkit.export import build_export
from trustkit.sqlchecks import run_sql_check

ROOT = Path(__file__).resolve().parents[2]
ACCOUNTS = [{"system": "okta", "email": "alice@example.com", "username": "alice", "is_admin": True, "mfa": False,
             "status": "active", "last_login": "2026-11-30T00:00:00Z"},
            {"system": "okta", "email": "bob@example.com", "username": "bob", "is_admin": False, "mfa": True,
             "status": "active", "last_login": "2026-11-29T00:00:00Z"}]


@pytest.fixture
def cat_with_sql(tmp_path, monkeypatch):
    """Copy of the catalog plus one SQL-checked control so that dataset dependencies exist."""
    dst = tmp_path / "catalog-copy"
    shutil.copytree(ROOT / "catalog", dst)
    (dst / "sqlchecks").mkdir(exist_ok=True)
    (dst / "sqlchecks" / "zz.yaml").write_text(yaml.safe_dump({
        "id": "sql.test.admin_mfa", "title": "Admins have MFA", "requires": ["accounts"],
        "query": "SELECT username FROM accounts WHERE is_admin AND NOT mfa"}), encoding="utf-8")
    (dst / "controls" / "zz.yaml").write_text(yaml.safe_dump({
        "id": "ZZ-90", "domain": "Test", "title": "Admin MFA (test)", "statement": "test", "frequency": "continuous",
        "owner_role": "Head of IT",
        "evidence": [{"id": "ZZ-90.A1", "description": "admin mfa", "kind": "automated", "check": "sql.test.admin_mfa"}]}),
        encoding="utf-8")
    (dst / "mappings" / "soc2-2017--zz.yaml").write_text("framework: soc2-2017\nmap:\n  ZZ-90: [CC6.1]\n", encoding="utf-8")
    monkeypatch.setenv("TRUST_CATALOG", str(dst))
    return dst


@pytest.fixture
def populated(acme, cat_with_sql):
    c = ctx(acme)
    c.store.add_bytes(b"policy v1 owner carol@example.com", name="policy-v1.txt", now=dt(2026, 10, 1),
                      meta={"source": "manual", "spec": "POL-01.M1"})
    c.store.add_bytes(b"policy v2", name="policy-v2.txt", now=dt(2026, 11, 1),
                      meta={"source": "manual", "spec": "POL-01.M1"})
    snap = write_snapshot(c.dir, c.store, c.program, "accounts", "okta", [dict(r) for r in ACCOUNTS], now=dt(2026, 11, 20))
    chk = run_sql_check(c.catalog.sqlchecks["sql.test.admin_mfa"], c.dir, c.store, c.program, now=dt(2026, 11, 21))
    return c, snap, chk


def members(path):
    with zipfile.ZipFile(path) as z:
        return {n: z.read(n) for n in z.namelist()}


def test_zip_contents(populated):
    c, snap, chk = populated
    r = build_export(c, "soc2-2017", now=NOW)
    z = members(r["path"])
    assert r["path"].parent.name == "reports" and r["path"].name == "export-soc2-2017-20261201-120000.zip"
    assert {"README.md", "matrix-soc2-2017.md", "matrix-soc2-2017.csv", "manifest.jsonl", "verify.txt",
            "evidence-index.csv"} <= set(z)
    readme = z["README.md"].decode()
    for needle in ("Acme Test Co", "soc2-2017", "2026-12-01T12:00:00", c.store.head(),
                   "readiness assessment, not an audit opinion", "How to verify", "sha256"):
        assert needle in readme
    assert z["matrix-soc2-2017.md"].decode().startswith("# SOC 2 Trust Services Criteria: readiness for Acme Test Co")
    assert z["matrix-soc2-2017.csv"].decode().splitlines()[0] == "requirement,title,controls,status"
    assert "0 problems" in z["verify.txt"].decode()
    manifest = [json.loads(l) for l in z["manifest.jsonl"].decode().splitlines()]
    assert len(manifest) == len(c.store.entries()) == 4
    # latest only: policy v2 yes, v1 no; the sql check result and the accounts snapshot it depends on
    paths = {n for n in z if n.startswith("evidence/")}
    assert any("policy-v2" in p for p in paths) and not any("policy-v1" in p for p in paths)
    assert f"evidence/{snap['path']}" in paths and f"evidence/{chk['path']}" in paths
    for e in c.store.entries():
        if f"evidence/{e['path']}" in z:
            assert hashlib.sha256(z[f"evidence/{e['path']}"]).hexdigest() == e["sha256"]


def test_no_identities_by_default(populated):
    c, snap, chk = populated
    assert identities(c.dir)                                 # emails exist locally ...
    r = build_export(c, "soc2-2017", now=NOW)
    z = members(r["path"])
    assert "people-mapping.csv" not in z
    for name, data in z.items():
        assert b"alice@example.com" not in data and b"bob@example.com" not in data, name
        assert b"carol@example.com" not in data, name          # emails in text evidence are masked
    # pseudonymous ids are what the auditor sees
    pid = next(iter(identities(c.dir)))
    assert any(pid.encode() in d for n, d in z.items() if n.startswith("evidence/"))


def test_masked_text_is_disclosed(acme):
    c = ctx(acme)
    c.store.add_bytes(b"owner carol@example.com", name="policy.txt", now=dt(2026, 10, 1),
                      meta={"source": "manual", "spec": "POL-01.M1"})
    z = members(build_export(c, "soc2-2017", now=NOW)["path"])
    assert b"carol@example.com" not in z["evidence/files/2026-10-01_000001_policy.txt"]
    assert b"c***@example.com" in z["evidence/files/2026-10-01_000001_policy.txt"]
    assert b"EV-000001" in z["redactions.txt"]


def test_reidentify_adds_mapping(populated, capsys):
    c, snap, chk = populated
    assert main(["--no-git", "export", "acme", "--framework", "soc2-2017", "--reidentify"]) == 0
    cap = capsys.readouterr()
    assert "WARNING" in cap.err and "--reidentify" in cap.err
    zips = sorted((c.dir / "reports").glob("export-soc2-2017-*.zip"))
    z = members(zips[-1])
    rows = z["people-mapping.csv"].decode().splitlines()
    pid = next(p for p, e in identities(c.dir).items() if e == "alice@example.com")
    assert rows[0] == "person_id,email" and f"{pid},alice@example.com" in rows


def test_audit_adds_pbc_and_linked_evidence(populated):
    c, snap, chk = populated
    A.create_audit(c, "soc2-t1", "soc2-2017", "soc2-type1", "Auditors LLP")
    A.add_request(c, "soc2-t1", "Old policy version for comparison", date(2026, 12, 20), ["POL-01"])
    A.provide(c, "soc2-t1", "PBC-001", ["EV-000001"], today=date(2026, 12, 1))
    z = members(build_export(c, "soc2-2017", "soc2-t1", now=NOW)["path"])
    assert "pbc/soc2-t1-pbc.md" in z and "pbc/soc2-t1-pbc.csv" in z
    assert any("policy-v1" in n for n in z)                    # linked evidence is included
    assert b"carol@example.com" not in z["evidence/files/2026-10-01_000001_policy-v1.txt"]
    A.create_audit(c, "iso1", "iso27001-2022", "iso-stage1", "X")
    with pytest.raises(ValueError, match="is for iso27001-2022"):
        build_export(c, "soc2-2017", "iso1", now=NOW)


def test_cli_errors(acme):
    assert main(["--no-git", "export", acme, "--framework", "nope"]) == 2
    assert main(["--no-git", "export", acme, "--framework", "soc2-2017", "--audit", "missing"]) == 2
    assert main(["--no-git", "export", acme, "--framework", "soc2-2017"]) == 0


def test_zip_is_deterministic(populated):
    c, snap, chk = populated
    a = build_export(c, "soc2-2017", now=NOW)["path"].read_bytes()
    b = build_export(c, "soc2-2017", now=NOW)["path"].read_bytes()
    assert a == b
