from datetime import date, datetime, timedelta, timezone

import pytest
import yaml

from trustkit import privacy as pv
from trustkit.commands._util import ctx


def today():
    return datetime.now(timezone.utc).date()


def activity(**over):
    a = {"id": "ROPA-01", "activity": "Customer account administration", "purpose": "Provide the service",
         "lawful_basis": "contract", "data_categories": ["name", "business contact"], "data_subjects": ["customers"],
         "recipients": ["Cloud hosting provider"], "transfers": ["none"], "retention": "Contract term plus 12 months",
         "security_measures": ["encryption at rest", "role-based access"], "dpia_required": False}
    a.update(over)
    return a


def write_ropa(cdir, *acts, **top):
    (cdir / "privacy").mkdir(exist_ok=True)
    (cdir / "privacy" / "ropa.yaml").write_text(yaml.safe_dump({"activities": list(acts), **top}), encoding="utf-8")


def write_dsar(cdir, *reqs):
    (cdir / "privacy").mkdir(exist_ok=True)
    (cdir / "privacy" / "dsar.yaml").write_text(yaml.safe_dump({"requests": list(reqs)}, default_flow_style=False),
                                                encoding="utf-8")


def evidence(acme, spec):
    return [e for e in ctx(acme).store.entries() if e.get("spec") == spec]


# ----------------------------------------------------------------------------- RoPA
def test_ropa_init_and_list(run, acme, cdir):
    assert run("privacy", "ropa", acme, "--init")[0] == 0
    assert run("privacy", "ropa", acme, "--init")[0] == 2
    rc, out = run("privacy", "ropa", acme)
    assert rc == 0 and "0 errors" in out


def test_ropa_validation(run, acme, cdir):
    write_ropa(cdir, activity(), activity(), activity(id="ROPA-02", dpia_required=True))
    rc, out = run("privacy", "ropa", acme)
    assert rc == 1 and "duplicate" in out and "ROPA-01" in out
    write_ropa(cdir, activity(id="ROPA-02", dpia_required=True))
    rc, out = run("privacy", "ropa", acme)
    assert rc == 0 and "WARN" in out and "DPIA" in out                      # missing DPIA is a warning here
    write_ropa(cdir, activity(lawful_basis="because"))
    assert run("privacy", "ropa", acme)[0] == 2
    write_ropa(cdir, activity(data_categories=[]))
    assert run("privacy", "ropa", acme)[0] == 2
    write_ropa(cdir, activity(owner_email="x"))
    assert run("privacy", "ropa", acme)[0] == 2


def test_ropa_accepts_dpdp_bases_and_flags_sensitive_without_dpia(run, acme, cdir):
    write_ropa(cdir, activity(lawful_basis="dpdp-legitimate-use", data_categories=["health records"]))
    rc, out = run("privacy", "ropa", acme)
    assert rc == 0 and "dpia_required" in out                               # high-risk hint


def test_ropa_evidence(run, acme, cdir):
    write_ropa(cdir, activity())
    rc, out = run("privacy", "ropa", acme, "--evidence")
    assert rc == 0 and len(evidence(acme, "PRV-90.M1")) == 1
    write_ropa(cdir, activity(), activity())
    assert run("privacy", "ropa", acme, "--evidence")[0] == 1
    assert len(evidence(acme, "PRV-90.M1")) == 1


# ----------------------------------------------------------------------------- DPIA
def test_dpia_new_and_approve(run, acme, cdir):
    write_ropa(cdir, activity(id="ROPA-02", dpia_required=True))
    assert run("privacy", "dpia", "new", acme, "NOPE")[0] == 2
    rc, out = run("privacy", "dpia", "new", acme, "ROPA-02")
    assert rc == 0
    f = cdir / "privacy" / "dpia" / "ROPA-02.md"
    text = f.read_text(encoding="utf-8")
    assert "Acme Widgets" in text and "{{" not in text and "TODO:" in text
    assert run("privacy", "dpia", "new", acme, "ROPA-02")[0] == 2           # never overwrite
    assert run("privacy", "dpia", "approve", acme, "ROPA-02", "--by", "DPO")[0] == 2    # still a template
    rc, out = run("privacy", "dpia", "list", acme)
    assert "ROPA-02" in out and "DRAFT" in out
    f.write_text(text.replace("TODO:", "Done:"), encoding="utf-8")
    assert run("privacy", "dpia", "approve", acme, "ROPA-02", "--by", "ceo@example.com")[0] == 2
    rc, out = run("privacy", "dpia", "approve", acme, "ROPA-02", "--by", "DPO")
    assert rc == 0
    meta = yaml.safe_load(f.read_text(encoding="utf-8").split("---")[1])
    assert meta["status"] == "approved" and meta["approved_by"] == "DPO" and meta["approved_at"]
    assert len(evidence(acme, "PRV-91.M1")) == 1
    rc, out = run("privacy", "dpia", "list", acme)
    assert "approved" in out and "MISSING" not in out


def test_dpia_list_flags_missing_required(run, acme, cdir):
    write_ropa(cdir, activity(id="ROPA-03", dpia_required=True))
    rc, out = run("privacy", "dpia", "list", acme)
    assert "ROPA-03" in out and "REQUIRED" in out and "MISSING" in out


# ----------------------------------------------------------------------------- DSAR
@pytest.mark.parametrize("jur,days", [("gdpr", 30), ("ccpa", 45), ("dpdp", 90)])
def test_default_deadlines(jur, days):
    r = pv.DsarRequest(id="D-1", received_at=date(2026, 1, 1), type="access", jurisdiction=jur)
    assert pv.due_date(r) == date(2026, 1, 1) + timedelta(days=days)
    r2 = pv.DsarRequest(id="D-1", received_at=date(2026, 1, 1), type="access", jurisdiction=jur, due_days=60)
    assert pv.due_date(r2) == date(2026, 1, 1) + timedelta(days=60)


def test_dsar_validation_rules():
    ok = dict(id="D-1", received_at=date(2026, 1, 1), jurisdiction="gdpr")
    reg = pv.DsarRegister(requests=[
        pv.DsarRequest(**ok, type="nomination"),                                   # DPDP-only right
        pv.DsarRequest(**{**ok, "id": "D-2"}, type="access", due_days=120),         # beyond statutory ceiling
        pv.DsarRequest(**{**ok, "id": "D-3"}, type="access", closed_at=date(2025, 12, 1)),
        pv.DsarRequest(**{**ok, "id": "D-1"}, type="access")])
    errors, warnings = pv.validate_dsar(reg, date(2026, 6, 1))
    text = "\n".join(errors)
    assert "D-1" in text and "nomination" in text and "duplicate" in text
    assert "D-2" in text and "ceiling" in text
    assert "D-3" in text and "before received_at" in text


def test_dsar_cli_flow(run, acme, cdir):
    t = today()
    assert run("privacy", "dsar", "add", acme, "D-1", "--type", "access", "--jurisdiction", "gdpr",
               "--received", str(t - timedelta(days=5)))[0] == 0
    assert run("privacy", "dsar", "add", acme, "D-1", "--type", "access", "--jurisdiction", "gdpr",
               "--received", str(t))[0] == 2                                        # duplicate id
    rc, out = run("privacy", "dsar", "due", acme)
    assert rc == 0 and "D-1" in out and "25 days left" in out and "OVERDUE" not in out
    assert run("privacy", "dsar", "list", acme, "--evidence")[0] == 0
    assert len(evidence(acme, "PRV-92.M1")) == 1
    assert run("privacy", "dsar", "close", acme, "D-1")[0] == 0
    rc, out = run("privacy", "dsar", "due", acme)
    assert "D-1" not in out and "0 open" in out


def test_dsar_overdue_blocks_evidence(run, acme, cdir):
    t = today()
    write_dsar(cdir, {"id": "D-9", "received_at": str(t - timedelta(days=60)), "type": "erasure", "jurisdiction": "gdpr"})
    rc, out = run("privacy", "dsar", "due", acme)
    assert "OVERDUE D-9" in out
    rc, out = run("privacy", "dsar", "list", acme, "--evidence")
    assert rc == 1 and "overdue" in out.lower()
    assert evidence(acme, "PRV-92.M1") == []


def test_dsar_late_close_is_reported_not_hidden(run, acme, cdir):
    t = today()
    write_dsar(cdir, {"id": "D-5", "received_at": str(t - timedelta(days=100)), "type": "access", "jurisdiction": "gdpr",
                      "closed_at": str(t - timedelta(days=50))})
    rc, out = run("privacy", "dsar", "list", acme, "--evidence")
    assert rc == 0 and "LATE" in out
    body = (cdir / "evidence" / evidence(acme, "PRV-92.M1")[0]["path"]).read_text(encoding="utf-8")
    assert "late" in body.lower() and "D-5" in body and "@" not in body


def test_dsar_schema_has_no_place_for_requester_identity(run, acme, cdir):
    t = today()
    write_dsar(cdir, {"id": "D-1", "received_at": str(t), "type": "access", "jurisdiction": "gdpr", "requester": "Jane"})
    assert run("privacy", "dsar", "list", acme)[0] == 2
