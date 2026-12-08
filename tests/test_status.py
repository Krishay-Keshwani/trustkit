from datetime import datetime, timedelta, timezone

from trustkit.models import Program
from trustkit.status import compute, diff

NOW = datetime(2026, 12, 1, tzinfo=timezone.utc)
AWS_ONLY = Program.model_validate({"slug": "a", "name": "A", "frameworks": ["soc2-2017", "iso27001-2022"],
                                   "systems": {"aws": {"profile": "p", "account_id": "1"}}})


def entry(seq, days_ago, **kw):
    return {"seq": seq, "id": f"EV-{seq:06d}",
            "collected_at": (NOW - timedelta(days=days_ago)).isoformat(timespec="seconds"), **kw}


def test_nothing_collected(catalog):
    st = compute(catalog, AWS_ONLY, [], now=NOW)
    assert st["controls"]["IAM-01"]["status"] == "no-evidence"
    assert st["frameworks"]["soc2-2017"]["readiness"] == 0.0


def test_latest_result_wins(catalog):
    es = [entry(1, 3, check="aws.cloudtrail.multi_region", result="pass"),
          entry(2, 1, check="aws.cloudtrail.multi_region", result="fail")]
    assert compute(catalog, AWS_ONLY, es, now=NOW)["controls"]["LOG-01"]["status"] == "fail"


def test_fresh_then_stale(catalog):
    fresh = [entry(1, 1, check="aws.cloudtrail.multi_region", result="pass")]
    old = [entry(1, 30, check="aws.cloudtrail.multi_region", result="pass")]
    assert compute(catalog, AWS_ONLY, fresh, now=NOW)["controls"]["LOG-01"]["status"] == "pass"
    assert compute(catalog, AWS_ONLY, old, now=NOW)["controls"]["LOG-01"]["status"] == "stale"


def test_unconfigured_connector_is_na(catalog):
    es = [entry(1, 1, check="aws.iam.root_mfa", result="pass"), entry(2, 1, spec="IAM-01.M1", source="manual")]
    st = compute(catalog, AWS_ONLY, es, now=NOW)
    assert st["controls"]["IAM-01"]["specs"]["IAM-01.A2"]["status"] == "n/a"
    assert st["controls"]["IAM-01"]["status"] == "pass"


def test_requirements_and_unmapped(catalog):
    for cid, rids in catalog.mappings["iso27001-2022"].items():   # isolate from catalog growth
        for r in ("A.8.15", "A.7.1"):
            if r in rids and not (cid == "LOG-01" and r == "A.8.15"):
                rids.remove(r)
    es = [entry(1, 1, check="aws.cloudtrail.multi_region", result="pass")]
    reqs = compute(catalog, AWS_ONLY, es, now=NOW)["frameworks"]["iso27001-2022"]["requirements"]
    assert reqs["A.8.15"]["status"] == "pass"
    assert reqs["A.7.1"]["status"] == "unmapped"


def test_exclusion(catalog):
    prog = Program.model_validate({**AWS_ONLY.model_dump(),
                                   "exclusions": [{"control": "HR-02", "reason": "No employees in scope"}]})
    st = compute(catalog, prog, [], now=NOW)
    assert st["controls"]["HR-02"]["status"] == "excluded"
    assert st["frameworks"]["iso27001-2022"]["requirements"]["A.6.1"]["status"] == "excluded"


def test_diff():
    old = {"controls": {"LOG-01": {"status": "pass"}}, "frameworks": {"soc2-2017": {"readiness": 10.0}}}
    new = {"controls": {"LOG-01": {"status": "fail"}}, "frameworks": {"soc2-2017": {"readiness": 8.0}}}
    assert diff(old, new) == ["LOG-01: pass -> fail", "soc2-2017 readiness: 10.0% -> 8.0%"]
    assert diff(new, new) == []
