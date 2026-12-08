from datetime import datetime, timezone

import yaml

from trustkit import commitments as cm
from trustkit.cli import main
from trustkit.commands import core
from trustkit.commands._util import ctx


def base(**over):
    c = {"id": "COM-001", "counterparty": "Globex", "source": "msa", "document": "Globex MSA 2026",
         "clause": "Sch. 3 s4.2", "summary": "Customer data encrypted at rest", "controls": ["POL-01"],
         "owner_role": "CTO", "status": "active"}
    c.update(over)
    return c


def write(cdir, *items):
    (cdir / "commitments").mkdir(exist_ok=True)
    (cdir / "commitments" / "register.yaml").write_text(yaml.safe_dump({"commitments": list(items)}), encoding="utf-8")


def give_evidence(slug, *specs):
    c = ctx(slug)
    for spec in specs:
        c.store.add_bytes(b"x", name="x", meta={"source": "manual", "spec": spec})


def test_init_creates_valid_template_and_refuses_overwrite(run, acme, cdir):
    assert run("commitments", "init", acme)[0] == 0
    assert cm.load(cdir).commitments
    rc, out = run("commitments", "validate", acme)
    assert rc == 0 and "0 errors" in out
    assert run("commitments", "init", acme)[0] == 2


def test_validate_rules(run, acme, cdir):
    write(cdir, base(id="COM-001", controls=["NOPE-99"]), base(id="COM-002", controls=[]),
          base(id="COM-002"), base(id="COM-004", renewal_date="2020-01-01"))
    rc, out = run("commitments", "validate", acme)
    assert rc == 1
    assert "COM-001: control NOPE-99 is not in the catalog" in out
    assert "COM-002: duplicate id" in out
    assert "COM-002: no controls mapped" in out                    # warning
    assert "COM-004: renewal date" in out                           # warning


def test_register_rejects_email_addresses(run, acme, cdir):
    write(cdir, base(owner_role="jane@globex.com"))
    rc, _ = run("commitments", "validate", acme)
    assert rc == 2


def test_report_flags_at_risk_and_registers_evidence(run, acme, cdir):
    write(cdir, base(id="COM-001", controls=["POL-01"]), base(id="COM-002", counterparty="Initech", controls=["RSK-01"]))
    give_evidence(acme, "POL-01.M1", "POL-01.M2")
    rc, out = run("commitments", "report", acme)
    assert rc == 0 and "1 at risk" in out
    text = next((cdir / "reports").glob("commitments-*.md")).read_text(encoding="utf-8")
    flagged = [l for l in text.splitlines() if "**at risk**" in l]
    assert len(flagged) == 1 and "COM-002" in flagged[0] and "RSK-01" in flagged[0] and "Initech" in flagged[0]
    table = [l for l in text.splitlines() if l.startswith("| COM-")]
    assert [l.split("|")[7].strip() for l in table] == ["on track", "AT RISK"]
    assert "not an audit opinion" in text.lower()
    e = [x for x in ctx(acme).store.entries() if x["spec"] == "CMP-10.M1"]
    assert len(e) == 1 and e[0]["source"] == "manual"


def test_report_refuses_invalid_register(run, acme, cdir):
    write(cdir, base(controls=["NOPE-99"]))
    assert run("commitments", "report", acme)[0] == 1
    assert not [x for x in ctx(acme).store.entries() if x.get("spec") == "CMP-10.M1"]


def test_by_control_lists_affected_commitments(run, acme, cdir):
    write(cdir, base(id="COM-001", controls=["POL-01", "RSK-01"]), base(id="COM-002", controls=["RSK-01"]),
          base(id="COM-003", controls=["RSK-01"], status="expired"))
    rc, out = run("commitments", "list", acme, "--control", "RSK-01")
    assert rc == 0 and "COM-001" in out and "COM-002" in out and "COM-003" not in out


def test_monitor_hook_reports_only_newly_broken_commitments(run, acme, cdir):
    write(cdir, base(id="COM-001", controls=["POL-01"]), base(id="COM-002", controls=["RSK-01"]))
    hooks = [h for h in core.MONITOR_HOOKS if h.__name__ == "_commitments_monitor_hook"]
    assert len(hooks) == 1
    c = ctx(acme)
    old = {"controls": {"POL-01": {"status": "pass"}, "RSK-01": {"status": "no-evidence"}}}
    new = {"controls": {"POL-01": {"status": "fail"}, "RSK-01": {"status": "no-evidence"}}}
    lines = hooks[0](c, old, new, [])
    assert len(lines) == 1 and lines[0].startswith("COMMITMENT COM-001") and "POL-01" in lines[0]
    assert hooks[0](c, new, new, []) == []                          # no change -> silent
    assert hooks[0](c, {}, new, []) == []                           # first run -> silent


def test_monitor_hook_silent_without_register(run, acme):
    hook = next(h for h in core.MONITOR_HOOKS if h.__name__ == "_commitments_monitor_hook")
    assert hook(ctx(acme), {"controls": {"POL-01": {"status": "pass"}}},
                {"controls": {"POL-01": {"status": "fail"}}}, []) == []


def test_commitment_does_not_leak_to_other_client(run, acme, cdir, trust_home):
    assert main(["--no-git", "client", "init", "beta", "--name", "Beta", "--frameworks", "soc2-2017"]) == 0
    write(cdir, base(counterparty="SecretCustomerAcme", summary="ACME-ONLY-CLAUSE"))
    rc, out = run("commitments", "list", "beta")
    assert rc == 2 and "SecretCustomerAcme" not in out                # beta has no register
    write(trust_home / "clients" / "beta", base(counterparty="BetaCustomer"))
    rc, out = run("commitments", "list", "beta")
    assert rc == 0 and "BetaCustomer" in out and "SecretCustomerAcme" not in out
    run("commitments", "report", "beta")
    beta = trust_home / "clients" / "beta"
    blob = "".join(p.read_text(encoding="utf-8", errors="ignore") for p in beta.rglob("*") if p.is_file() and ".git" not in p.parts)
    assert "SecretCustomerAcme" not in blob and "ACME-ONLY-CLAUSE" not in blob
    hook = next(h for h in core.MONITOR_HOOKS if h.__name__ == "_commitments_monitor_hook")
    lines = hook(ctx("beta"), {"controls": {"POL-01": {"status": "pass"}}}, {"controls": {"POL-01": {"status": "fail"}}}, [])
    assert lines and all("SecretCustomerAcme" not in l for l in lines)
