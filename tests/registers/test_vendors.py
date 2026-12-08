from datetime import date

import pytest
import yaml

from trustkit import vendors as vd
from trustkit.commands._util import ctx

TODAY = date(2026, 12, 8)


def vendor(**over):
    v = {"name": "Cloud Co", "service": "Hosting", "data_types": ["customer-data"], "personal_data": True,
         "tier": 1, "subservice": "inclusive",
         "assurance": [{"type": "SOC2-T2", "period_end": "2026-06-30"},
                       {"type": "questionnaire", "issued": "2026-03-01"}],
         "cuecs": [], "ai_usage": "none", "breach_signals": [], "next_review": "2027-03-01",
         "owner_role": "Head of Operations"}
    v.update(over)
    return vd.Vendor.model_validate(v)


def comps(v):
    s = vd.score(v, TODAY)
    return {c.name: c.points for c in s.components}, s


def test_score_documented_example_low_risk():
    c, s = comps(vendor())
    assert c == {"data_sensitivity": 18, "tier": 15, "assurance": 0, "questionnaire": 0, "ai_usage": 0,
                 "breach_signals": 0, "subservice_cuec": 0}
    assert s.total == 33 and s.band == "Medium"


def test_score_worst_case_is_100():
    v = vendor(data_types=["payment"], tier=1, assurance=[], ai_usage="trains-on-customer-data", subservice="carve-out",
               breach_signals=[{"date": "2026-01-01", "summary": "a", "source_url": "https://example.com/a"},
                               {"date": "2025-06-01", "summary": "b", "source_url": "https://example.com/b"}])
    c, s = comps(v)
    assert c == {"data_sensitivity": 25, "tier": 15, "assurance": 25, "questionnaire": 5, "ai_usage": 10,
                 "breach_signals": 10, "subservice_cuec": 10}
    assert s.total == 100 and s.band == "Critical"


def test_score_is_deterministic_and_bounded():
    v = vendor()
    assert vd.score(v, TODAY) == vd.score(v, TODAY)
    low = vendor(data_types=[], personal_data=False, tier=3, ai_usage="none")
    assert 0 <= vd.score(low, TODAY).total < vd.score(v, TODAY).total


@pytest.mark.parametrize("assurance,pts", [
    ([{"type": "SOC2-T2", "period_end": "2025-12-09"}], 0),          # exactly inside 12 months
    ([{"type": "SOC2-T2", "period_end": "2025-12-07"}], 18),         # one day too old
    ([{"type": "SOC2-T1", "period_end": "2026-10-01"}], 8),
    ([{"type": "ISO27001", "issued": "2024-01-01"}], 0),             # certificates: 36 months
    ([{"type": "ISO27001", "issued": "2022-01-01"}], 18),
    ([{"type": "SOC2-T2"}], 18),                                     # undated is not current
    ([{"type": "questionnaire", "issued": "2026-10-01"}], 25),       # self-attestation is not an attestation
])
def test_assurance_component(assurance, pts):
    assert comps(vendor(assurance=assurance))[0]["assurance"] == pts


def test_other_components():
    assert comps(vendor(assurance=[{"type": "SOC2-T2", "period_end": "2026-06-30"}]))[0]["questionnaire"] == 5
    assert comps(vendor(assurance=[{"type": "pentest", "issued": "2024-01-01"}]))[0]["questionnaire"] == 3
    assert comps(vendor(ai_usage="uses-ai"))[0]["ai_usage"] == 4
    old = [{"date": "2024-01-01", "summary": "old", "source_url": "https://example.com/x"}]
    assert comps(vendor(breach_signals=old))[0]["breach_signals"] == 0          # older than 24 months
    assert comps(vendor(subservice="carve-out", cuecs=["MFA on admin"]))[0]["subservice_cuec"] == 3
    assert comps(vendor(personal_data=True, data_types=["telemetry"]))[0]["data_sensitivity"] == 18
    assert comps(vendor(personal_data=False, data_types=["telemetry"]))[0]["data_sensitivity"] == 5


def test_due_flags():
    v = vendor(name="A", tier=1, assurance=[], subservice="carve-out", next_review="2026-01-01")
    flags = vd.due([v], TODAY)
    kinds = {f.kind for f in flags}
    assert kinds == {"tier-1-no-assurance", "next-review-overdue", "carve-out-no-cuecs"}
    old_soc = vendor(name="B", assurance=[{"type": "SOC2-T2", "period_end": "2025-01-31"}])
    assert [f.kind for f in vd.due([old_soc], TODAY)] == ["soc-report-stale"]
    assert "bridge letter" in vd.due([old_soc], TODAY)[0].detail
    assert vd.due([vendor()], TODAY) == []


def test_strict_schema():
    with pytest.raises(Exception):
        vendor(surprise=1)
    with pytest.raises(Exception):
        vendor(tier=4)
    with pytest.raises(Exception):
        vendor(ai_usage="maybe")


def write(cdir, *vs):
    (cdir / "vendors" / "register.yaml").write_text(
        yaml.safe_dump({"vendors": [v.model_dump(mode="json") for v in vs]}), encoding="utf-8")


def test_cli_list_due_score_review(run, acme, cdir):
    write(cdir, vendor(), vendor(name="Risky", tier=1, assurance=[], subservice="carve-out", next_review="2020-01-01"))
    rc, out = run("vendor", "list", acme)
    assert rc == 0 and "Cloud Co" in out and "Risky" in out
    rc, out = run("vendor", "due", acme)
    assert rc == 0 and "Risky" in out and "tier-1-no-assurance" in out and "carve-out-no-cuecs" in out
    rc, out = run("vendor", "score", acme)
    assert rc == 0 and "data_sensitivity" in out and "subservice_cuec" in out and "Risky" in out
    assert ctx(acme).store.entries() == []
    rc, out = run("vendor", "review", acme)
    assert rc == 0 and ctx(acme).store.entries() == []            # no evidence without the flag
    rc, out = run("vendor", "review", acme, "--evidence")
    assert rc == 0
    ev = ctx(acme).store.entries()
    assert [e["spec"] for e in ev] == ["VEN-01.M1"]
    text = (cdir / "evidence" / ev[0]["path"]).read_text(encoding="utf-8")
    assert "Cloud Co" in text and "data_sensitivity" in text and "not an audit opinion" in text.lower()


def test_cli_init_and_email_rejected(run, acme, cdir):
    assert run("vendor", "init", acme)[0] == 0
    assert run("vendor", "init", acme)[0] == 2
    assert run("vendor", "list", acme)[0] == 0
    p = cdir / "vendors" / "register.yaml"
    p.write_text(p.read_text(encoding="utf-8") + "# contact vendor@example.com\n", encoding="utf-8")
    assert run("vendor", "list", acme)[0] == 2
