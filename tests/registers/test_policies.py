from datetime import datetime, timezone

import yaml

from trustkit import policies
from trustkit.commands._util import ctx
from trustkit.status import compute


def front(path):
    text = path.read_text(encoding="utf-8")
    return yaml.safe_load(text.split("---")[1])


def test_init_copies_templates_and_never_overwrites(run, cdir):
    rc, out = run("policy", "init", "acme")
    assert rc == 0
    names = {p.name for p in (cdir / "policies").glob("*.md")}
    assert {"information-security.md", "access-control.md", "incident-response.md"} <= names
    text = (cdir / "policies" / "access-control.md").read_text(encoding="utf-8")
    assert "Acme Widgets" in text and "{{COMPANY}}" not in text
    mine = cdir / "policies" / "access-control.md"
    mine.write_text(text + "\nlocal edit\n", encoding="utf-8")
    rc, out = run("policy", "init", "acme")
    assert rc == 0 and "skipped" in out
    assert mine.read_text(encoding="utf-8").endswith("local edit\n")


def test_list_shows_draft(run, acme):
    run("policy", "init", "acme")
    rc, out = run("policy", "list", "acme")
    assert rc == 0 and "POL-101" in out and "DRAFT" in out


def test_approve_bumps_version_and_writes_evidence(run, acme, cdir):
    run("policy", "init", acme)
    rc, out = run("policy", "approve", acme, "POL-110", "--by", "CEO")
    assert rc == 0
    meta = front(cdir / "policies" / "incident-response.md")
    assert str(meta["version"]) == "1.0" and meta["approved_by"] == "CEO" and meta["approved_at"]
    ev = [e for e in ctx(acme).store.entries()]
    assert {e["spec"] for e in ev} == {"POL-01.M1", "INC-01.M1"}
    assert all(e["source"] == "manual" for e in ev)
    c = ctx(acme)
    st = compute(c.catalog, c.program, c.store.entries())
    assert st["controls"]["POL-01"]["specs"]["POL-01.M1"]["status"] == "pass"
    assert c.store.verify() == []


def test_approve_rejects_unknown_and_email_roles(run, acme):
    run("policy", "init", acme)
    assert run("policy", "approve", acme, "POL-999", "--by", "CEO")[0] == 2
    assert run("policy", "approve", acme, "POL-101", "--by", "ceo@example.com")[0] == 2


def test_due_lists_overdue_and_unapproved(run, acme, cdir):
    run("policy", "init", acme)
    run("policy", "approve", acme, "POL-101", "--by", "CEO")
    f = cdir / "policies" / "information-security.md"
    f.write_text(f.read_text(encoding="utf-8").replace(
        f"approved_at: {datetime.now(timezone.utc):%Y-%m-%d}", "approved_at: 2024-01-15"), encoding="utf-8")
    rc, out = run("policy", "due", acme)
    assert rc == 0
    assert "OVERDUE POL-101" in out and "due 2025-01-15" in out
    assert "UNAPPROVED POL-102" in out


def test_record_acknowledgements(run, acme, cdir):
    run("policy", "init", acme)
    c = ctx(acme)
    now = datetime(2026, 12, 8, tzinfo=timezone.utc)
    import pytest
    with pytest.raises(ValueError):                     # unapproved policy
        policies.record_acknowledgements(c, "POL-101", ["a1b2c3d4e5f60718"], now)
    run("policy", "approve", acme, "POL-101", "--by", "CEO")
    c = ctx(acme)
    e = policies.record_acknowledgements(c, "POL-101", ["a1b2c3d4e5f60718", "0011223344556677"], now)
    assert e["spec"] == "POL-01.M2"
    body = (c.dir / "evidence" / e["path"]).read_text(encoding="utf-8")
    assert "a1b2c3d4e5f60718" in body and "0011223344556677" in body and "@" not in body
    e2 = policies.record_acknowledgements(c, "POL-101", ["a1b2c3d4e5f60718", "ffeeddccbbaa9988"], now)
    body2 = (c.dir / "evidence" / e2["path"]).read_text(encoding="utf-8")
    assert body2.count("a1b2c3d4e5f60718") == 1 and "ffeeddccbbaa9988" in body2   # cumulative, deduped
    with pytest.raises(ValueError):
        policies.record_acknowledgements(c, "POL-101", ["alice@example.com"], now)
    with pytest.raises(ValueError):
        policies.record_acknowledgements(c, "POL-101", [], now)
