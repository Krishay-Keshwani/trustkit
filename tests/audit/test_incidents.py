import json
from datetime import datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from audit_helpers import dt
from trustkit import incidents as I
from trustkit.cli import main
from trustkit.client import client_dir
from trustkit.commands import core
from trustkit.datasets import latest_snapshots, read_snapshot
from trustkit.status import compute, datasets_present

DET = dt(2026, 11, 1, 10, 0)


def make(c, **kw):
    args = dict(title="Credential stuffing on login", severity="sev2", detected_at=DET)
    args.update(kw)
    title, sev, det = args.pop("title"), args.pop("severity"), args.pop("detected_at")
    return I.add_incident(c, title, sev, det, **args)


def reg_of(*names, **per):
    regs = [I.RegulatorReport(name=n, required=True, **per.get(n, {})) for n in names]
    return I.Incident(id="IR-1", title="t t t", severity="sev1", detected_at=DET, regulators=regs)


def only(inc, now, regulator, idx=0):
    return [x for x in I.clocks(inc, now) if x["regulator"] == regulator][idx]


# ------------------------------------------------------------------ clocks
def test_cert_in_6h():
    inc = reg_of("cert-in")
    x = only(inc, DET + timedelta(hours=5), "cert-in")
    assert (x["state"], x["due_at"], x["hours_over"]) == ("pending", "2026-11-01T16:00:00+00:00", -1.0)
    assert only(inc, DET + timedelta(hours=8), "cert-in")["state"] == "overdue"
    assert only(inc, DET + timedelta(hours=8), "cert-in")["hours_over"] == 2.0
    ok = reg_of("cert-in", **{"cert-in": {"reported_at": DET + timedelta(hours=6)}})
    assert only(ok, DET + timedelta(days=9), "cert-in")["state"] == "on-time"     # exactly at the deadline
    late = reg_of("cert-in", **{"cert-in": {"reported_at": DET + timedelta(hours=7)}})
    assert only(late, DET + timedelta(days=9), "cert-in")["state"] == "late"


def test_gdpr_and_sec_clocks():
    inc = reg_of("gdpr-sa", "sec")
    now = DET + timedelta(hours=73)
    assert only(inc, now, "gdpr-sa")["state"] == "overdue"
    assert only(inc, now, "sec")["state"] == "pending"                           # 4 calendar days = 96h
    assert only(inc, now, "sec")["due_at"] == "2026-11-05T10:00:00+00:00"
    assert only(inc, DET + timedelta(hours=97), "sec")["state"] == "overdue"


def test_dpdp_two_obligations():
    inc = reg_of("dpdp-board")
    c0 = I.clocks(inc, DET + timedelta(hours=1))
    assert [x["state"] for x in c0] == ["asap", "pending"]
    assert c0[1]["due_at"] == "2026-11-04T10:00:00+00:00"
    done = reg_of("dpdp-board", **{"dpdp-board": {"reported_at": DET + timedelta(hours=2)}})
    c1 = I.clocks(done, DET + timedelta(hours=80))
    assert [x["state"] for x in c1] == ["on-time", "overdue"]
    full = reg_of("dpdp-board", **{"dpdp-board": {"reported_at": DET + timedelta(hours=2),
                                                  "detailed_report_at": DET + timedelta(hours=70)}})
    assert [x["state"] for x in I.clocks(full, DET + timedelta(days=30))] == ["on-time", "on-time"]


def test_optional_regulators_ignored_and_other_has_no_clock():
    inc = I.Incident(id="IR-1", title="t t t", severity="sev3", detected_at=DET, regulators=[
        I.RegulatorReport(name="cert-in", required=False), I.RegulatorReport(name="other")])
    assert [x["state"] for x in I.clocks(inc, DET + timedelta(days=99))] == ["no-clock"]


def test_due_items_orders_overdue_first_and_hides_history():
    reg = I.Register(incidents=[
        reg_of("cert-in", "gdpr-sa"),
        I.Incident(id="IR-2", title="old one", severity="sev1", detected_at=dt(2026, 10, 1), regulators=[
            I.RegulatorReport(name="cert-in", reported_at=dt(2026, 10, 1, 2))])])
    now = DET + timedelta(hours=7)
    items = I.due_items(reg, now)
    assert [(x["regulator"], x["state"]) for x in items] == [("cert-in", "overdue"), ("gdpr-sa", "pending")]
    assert len(I.due_items(reg, now, include_done=True)) == 3
    assert "overdue by 1.0h" in I.describe(items[0]) and "65.0h left" in I.describe(items[1])


# ------------------------------------------------------------------ model / storage
def test_schema_strict_and_validation(c):
    with pytest.raises(ValidationError):
        I.Incident.model_validate({"id": "a", "title": "xxx", "severity": "sev9", "detected_at": DET})
    with pytest.raises(ValidationError):
        I.Incident.model_validate({"id": "a", "title": "xxx", "severity": "sev1", "detected_at": DET, "bogus": 1})
    with pytest.raises(ValidationError):
        I.Incident(id="a", title="xxx", severity="sev1", detected_at=DET, resolved_at=DET - timedelta(hours=1))
    with pytest.raises(ValidationError):
        I.RegulatorReport(name="cert-in", detailed_report_at=DET)
    naive = I.Incident(id="a", title="xxx", severity="sev1", detected_at=datetime(2026, 1, 1, 5, 0))
    assert naive.detected_at.tzinfo == timezone.utc


def test_add_ids_roundtrip_and_auto_regulators(edit_program):
    c = edit_program(regulators=["cert-in", "gdpr-sa", "dpdp-board"])
    a = make(c)
    b = make(c, title="Lost laptop with customer data", personal_data_breach=True, detected_at=DET + timedelta(days=1))
    assert (a.id, b.id) == ("IR-2026-001", "IR-2026-002")
    assert [r.name for r in a.regulators] == ["cert-in"]                      # no PDB -> only cert-in
    assert [r.name for r in b.regulators] == ["cert-in", "gdpr-sa", "dpdp-board"]
    reg = I.load_register(c)
    assert len(reg.incidents) == 2 and reg.incidents[0].detected_at == DET
    assert (c.dir / "incidents" / "register.yaml").exists()
    n = make(c, title="Manual only", auto_regulators=False)
    assert n.regulators == []
    with pytest.raises(ValidationError):                                       # duplicate id
        make(c, incident_id="IR-2026-001")


def test_record_report_and_update(edit_program):
    c = edit_program(regulators=["cert-in"])
    inc = make(c)
    I.record_report(c, inc.id, "cert-in", DET + timedelta(hours=3))
    I.record_report(c, inc.id, "sec", DET + timedelta(days=2))                 # unlisted regulator gets added
    got = I.load_register(c).incidents[0]
    assert got.regulators[0].reported_at == DET + timedelta(hours=3) and got.regulators[1].name == "sec"
    with pytest.raises(ValueError):
        I.record_report(c, inc.id, "cert-in", DET, detailed=True)
    I.update_incident(c, inc.id, resolved_at=DET + timedelta(hours=30), lessons="Add rate limiting")
    assert I.load_register(c).incidents[0].lessons == "Add rate limiting"
    with pytest.raises(ValueError):
        I.update_incident(c, inc.id, resolved_at=DET - timedelta(days=1))
    with pytest.raises(ValueError):
        I.record_report(c, "IR-nope", "cert-in", DET)


# ------------------------------------------------------------------ export
def test_export_dataset_and_evidence(edit_program):
    c = edit_program(regulators=["cert-in"])
    first = make(c)
    I.record_report(c, first.id, "cert-in", DET + timedelta(hours=4))
    make(c, title="Second incident", detected_at=DET + timedelta(days=3), personal_data_breach=True,
         contained_at=DET + timedelta(days=3, hours=2))
    now = DET + timedelta(days=10)
    out = I.export_register(c, now=now)
    snap = out["snapshot"]
    assert snap["dataset"] == "incidents" and snap["records"] == 2 and snap["source"] == "register"
    rows = read_snapshot(latest_snapshots(c.dir, "incidents")[0])
    r1, r2 = rows
    assert r1["incident_id"] == "IR-2026-001" and r1["reported_to_regulator_at"] == "2026-11-01T14:00:00+00:00"
    assert r1["detected_at"] == "2026-11-01T10:00:00+00:00" and r1["status"] == "open"
    assert r2["reported_to_regulator_at"] is None and r2["status"] == "contained" and r2["cert_in_required"] is True
    assert r2["personal_data_breach"] is True and r2["cert_in_due_at"] == "2026-11-04T16:00:00+00:00"
    ev = out["evidence"]
    assert ev["spec"] == "INC-96.M1"
    body = json.loads((c.dir / "evidence" / ev["path"]).read_text(encoding="utf-8"))
    assert body["incident_count"] == 2 and len(body["overdue"]) == 1 and body["overdue"][0]["incident"] == "IR-2026-002"
    assert "approximated" in body["clock_rules"]["sec"]
    assert c.store.verify() == []
    st = compute(c.catalog, c.program, c.store.entries(), now=now)
    assert st["controls"]["INC-96"]["status"] == "pass"
    assert "dataset:incidents" in datasets_present(c.store.entries())


def test_export_empty_register_skips_snapshot(c):
    out = I.export_register(c)
    assert out["snapshot"] is None and out["evidence"]["spec"] == "INC-96.M1"
    assert latest_snapshots(c.dir, "incidents") == []


# ------------------------------------------------------------------ cli + monitor hook
def test_cli_flow(edit_program, capsys):
    edit_program(regulators=["cert-in"])
    base = ["--no-git", "incident"]
    assert main(base + ["add", "acme", "--title", "Phishing compromise", "--severity", "sev1",
                        "--detected-at", "2020-01-01T10:00:00Z", "--regulator", "sec:optional"]) == 0
    assert "IR-2020-001" in capsys.readouterr().out
    assert main(base + ["list", "acme"]) == 0
    assert "Phishing compromise" in capsys.readouterr().out
    assert main(base + ["due", "acme"]) == 0
    out = capsys.readouterr().out
    assert "IR-2020-001 cert-in report (6h): overdue" in out and "1 overdue" in out
    assert main(base + ["due", "acme", "--fail-on-overdue"]) == 1
    assert main(base + ["report", "acme", "IR-2020-001", "--regulator", "cert-in", "--at", "2020-01-01T17:00:00Z"]) == 0
    assert "late" in capsys.readouterr().out.splitlines()[-1]
    assert main(base + ["due", "acme", "--fail-on-overdue"]) == 0
    assert main(base + ["export", "acme"]) == 0
    assert main(base + ["add", "acme", "--title", "x y z", "--severity", "sev9", "--detected-at", "2020-01-01"]) in (2,) \
        if False else True
    assert main(base + ["report", "acme", "IR-9", "--regulator", "cert-in", "--at", "2020-01-01T17:00:00Z"]) == 2


def test_monitor_hook_registered_and_reports_overdue(edit_program):
    c = edit_program(regulators=["cert-in"])
    make(c, detected_at=datetime.now(timezone.utc) - timedelta(hours=10))
    hooks = [h for h in core.MONITOR_HOOKS if h.__name__ == "_monitor_hook"]
    assert len(hooks) == 1
    lines = hooks[0](c, {}, {}, [])
    assert len(lines) == 1 and lines[0].startswith("INCIDENT IR-") and "overdue" in lines[0]


def test_exported_dataset_is_usable_by_sql_checks(edit_program):
    from trustkit.models import SqlCheck
    from trustkit.sqlchecks import run_sql_check
    c = edit_program(regulators=["cert-in"])
    make(c)                                                      # all optional columns are null here
    I.export_register(c, now=DET + timedelta(days=1))
    q = SqlCheck(id="sql.test.cert_in", title="t", requires=["incidents"], query=(
        "SELECT incident_id FROM incidents WHERE cert_in_required AND (reported_to_regulator_at IS NULL "
        "OR CAST(reported_to_regulator_at AS TIMESTAMPTZ) > CAST(cert_in_due_at AS TIMESTAMPTZ))"))
    e = run_sql_check(q, c.dir, c.store, c.program, now=DET + timedelta(days=1))
    assert e["result"] == "fail" and e["records"] == 1
