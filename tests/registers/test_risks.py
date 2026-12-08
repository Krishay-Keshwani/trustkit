from datetime import date, datetime, timezone

import yaml

from trustkit import risks
from trustkit.commands._util import ctx

NOW = datetime(2026, 12, 8, tzinfo=timezone.utc)


def base(**over):
    r = {"id": "R-01", "title": "T", "asset": "prod", "threat": "x", "likelihood": 4, "impact": 4,
         "treatment": "mitigate", "controls": ["POL-01"], "residual_likelihood": 2, "residual_impact": 3,
         "owner_role": "CEO", "review_date": "2027-06-01", "status": "open"}
    r.update(over)
    return r


def write(cdir, *items):
    (cdir / "risks" / "register.yaml").write_text(yaml.safe_dump({"risks": list(items)}), encoding="utf-8")


def test_init_creates_ten_valid_risks_and_refuses_overwrite(run, acme, cdir):
    assert run("risk", "init", acme)[0] == 0
    reg = risks.load(cdir)
    assert len(reg.risks) == 10
    rc, out = run("risk", "validate", acme)
    assert rc == 0 and "0 errors" in out
    assert run("risk", "init", acme)[0] == 2


def test_validate_rules(run, acme, cdir):
    write(cdir,
          base(id="R-01", controls=["NOPE-99"]),
          base(id="R-02", residual_likelihood=5),
          base(id="R-03", treatment="accept"),
          base(id="R-04", review_date="2020-01-01"),
          base(id="R-05", review_date="2020-01-01", status="closed"),
          base(id="R-06", treatment="accept", accepted_by="CEO"),
          base(id="R-06"))
    rc, out = run("risk", "validate", acme)
    assert rc == 1
    assert "R-01" in out and "NOPE-99" in out
    assert "R-02" in out and "residual" in out
    assert "R-03" in out and "accepted_by" in out
    assert "R-04" in out and "review_date" in out
    assert "R-05" not in out and "R-06: " in out and "duplicate" in out


def test_schema_is_strict(run, acme, cdir):
    write(cdir, base(extra_field=1))
    rc, out = run("risk", "validate", acme)
    assert rc == 2
    write(cdir, base(likelihood=6))
    assert run("risk", "validate", acme)[0] == 2


def test_report_heatmap_and_evidence(run, acme, cdir):
    write(cdir, base())
    rc, out = run("risk", "report", acme)
    assert rc == 0
    files = list((cdir / "reports").glob("risk-register-*.md"))
    assert len(files) == 1
    text = files[0].read_text(encoding="utf-8")
    assert "Inherent" in text and "Residual" in text
    row4 = [l for l in text.splitlines() if l.startswith("| 4 |")][0]       # inherent: likelihood 4, impact 4
    assert row4.split("|")[5].strip() == "R-01"
    e = [x for x in ctx(acme).store.entries() if x["spec"] == "RSK-01.M1"]
    assert len(e) == 1 and e[0]["source"] == "manual"
    assert "compliant" not in text.lower() and "not an audit opinion" in text.lower()


def test_report_flags_ineffective_treatment(run, acme, cdir):
    write(cdir, base(id="R-01", controls=["POL-01"]), base(id="R-02", controls=["RSK-01"]))
    c = ctx(acme)
    for spec in ("POL-01.M1", "POL-01.M2"):
        c.store.add_bytes(b"x", name="x", meta={"source": "manual", "spec": spec})
    run("risk", "report", acme)
    text = next((cdir / "reports").glob("risk-register-*.md")).read_text(encoding="utf-8")
    flagged = [l for l in text.splitlines() if "treatment ineffective" in l.lower() and "R-0" in l]
    assert len(flagged) == 1 and "R-02" in flagged[0] and "RSK-01" in flagged[0] and "no-evidence" in flagged[0]


def test_report_refuses_invalid_register(run, acme, cdir):
    write(cdir, base(controls=["NOPE-99"]))
    rc, _ = run("risk", "report", acme)
    assert rc == 1
    assert not list((cdir / "reports").glob("risk-register-*.md"))
    assert not [x for x in ctx(acme).store.entries() if x.get("spec") == "RSK-01.M1"]


def test_levels():
    assert [risks.level(s) for s in (1, 4, 5, 9, 10, 15, 16, 25)] == [
        "Low", "Low", "Medium", "Medium", "High", "High", "Critical", "Critical"]
