from datetime import datetime, timezone

import yaml

from trustkit import assets
from trustkit.commands._util import ctx
from trustkit.datasets import write_snapshot

T1 = datetime(2026, 11, 1, tzinfo=timezone.utc)
T2 = datetime.now(timezone.utc)


def snap(acme, dataset, source, rows, when=T2):
    c = ctx(acme)
    write_snapshot(c.dir, c.store, c.program, dataset, source, rows, now=when)


def report(cdir):
    files = sorted((cdir / "reports").glob("assets-*.md"))
    assert files
    return files[-1].read_text(encoding="utf-8")


def test_no_sources_is_an_error(run, acme):
    rc, _ = run("assets", acme)
    assert rc == 2


def test_register_from_snapshots_and_manual(run, acme, cdir):
    snap(acme, "devices", "jamf", [
        {"device_id": "D-1", "person_id": "aaaaaaaaaaaaaaaa", "os": "macos", "os_version": "15.1", "encrypted": True,
         "last_seen": T2.isoformat()},
        {"device_id": "D-2", "person_id": "bbbbbbbbbbbbbbbb", "os": "windows", "encrypted": False,
         "last_seen": "2020-01-01T00:00:00+00:00"}])
    snap(acme, "repos", "github", [{"system": "github", "repo": "acme/api", "visibility": "private", "protected": True}])
    snap(acme, "apps", "okta", [{"app": "Slack", "vendor": "Salesforce", "users": 12, "category": "chat", "is_ai": False},
                               {"app": "Assistant", "vendor": "AI Co", "users": 3, "is_ai": True}])
    snap(acme, "accounts", "okta", [
        {"system": "aws", "person_id": "aaaaaaaaaaaaaaaa", "username": "u1", "is_admin": True, "mfa": True, "status": "active"},
        {"system": "aws", "person_id": "bbbbbbbbbbbbbbbb", "username": "u2", "is_admin": False, "mfa": False, "status": "active"},
        {"system": "github", "person_id": "aaaaaaaaaaaaaaaa", "username": "u1", "is_admin": False, "mfa": True, "status": "active"}])
    (cdir / "assets").mkdir()
    (cdir / "assets" / "manual.yaml").write_text(yaml.safe_dump({"assets": [
        {"id": "M-1", "name": "Office safe", "type": "facility", "owner_role": "Head of Operations",
         "classification": "confidential"}]}), encoding="utf-8")
    rc, out = run("assets", acme)
    assert rc == 0
    text = report(cdir)
    for needle in ("D-1", "D-2", "acme/api", "Slack", "Assistant", "aws", "github", "Office safe", "M-1"):
        assert needle in text
    assert "u1" not in text and "u2" not in text                       # no usernames
    assert "Devices: 2" in text and "not encrypted: 1" in text and "not seen in 30 days: 1" in text
    assert "AI apps: 1" in text and "accounts: 3" in text
    ev = [e for e in ctx(acme).store.entries() if e.get("spec") == "AST-93.M1"]
    assert len(ev) == 1 and ev[0]["source"] == "manual"
    assert "compliant" not in text.lower() and "not an audit opinion" in text.lower()
    assert ctx(acme).store.verify() == []


def test_uses_latest_snapshot_per_source(run, acme, cdir):
    snap(acme, "devices", "jamf", [{"device_id": "OLD-1"}], when=T1)
    snap(acme, "devices", "jamf", [{"device_id": "NEW-1"}], when=T2)
    snap(acme, "devices", "intune", [{"device_id": "INT-1"}], when=T1)
    assert run("assets", acme)[0] == 0
    text = report(cdir)
    assert "NEW-1" in text and "INT-1" in text and "OLD-1" not in text


def test_manual_only_and_strict_schema(run, acme, cdir):
    (cdir / "assets").mkdir()
    f = cdir / "assets" / "manual.yaml"
    f.write_text(yaml.safe_dump({"assets": [{"id": "M-1", "name": "NAS", "type": "server", "owner_role": "CEO"}]}))
    assert run("assets", acme)[0] == 0
    f.write_text(yaml.safe_dump({"assets": [{"id": "M-1", "name": "NAS", "type": "server", "owner_role": "CEO", "x": 1}]}))
    assert run("assets", acme)[0] == 2
