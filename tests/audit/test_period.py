import json
from datetime import date

import pytest

from audit_helpers import NOW
from trustkit.cli import main
from trustkit.client import client_dir
from trustkit.models import Program
from trustkit.period import period_coverage, period_md, required_intervals

JAN1, JAN31 = date(2026, 1, 1), date(2026, 1, 31)
PROG = Program.model_validate({"slug": "a", "name": "Acme", "frameworks": ["soc2-2017"],
                               "systems": {"aws": {"profile": "p", "account_id": "1"}}})
CHECK = "aws.cloudtrail.multi_region"        # LOG-01.A1


def ev(seq, day, result, check=CHECK, zone="main", **extra):
    return {"seq": seq, "id": f"EV-{seq:06d}", "collected_at": f"2026-{day}T10:00:00+00:00", "check": check,
            "result": result, "zone": zone, **extra}


def spec(rep, sid):
    return next(a for a in rep["automated"] if a["spec"] == sid)


def test_pass_fail_pass_gap(catalog):
    entries = [ev(1, "01-01", "pass"), ev(2, "01-11", "fail"), ev(3, "01-21", "pass")]
    rep = period_coverage(catalog, PROG, entries, JAN1, JAN31, "soc2-2017", now=NOW)
    a = spec(rep, "LOG-01.A1")
    assert (a["pass_days"], a["days"], a["pct"]) == (21, 31, 67.7)
    assert a["gaps"] == [{"from": "2026-01-11", "to": "2026-01-20", "days": 10, "fail_days": 10, "no_data_days": 0}]


def test_no_data_before_first_result_is_gap(catalog):
    rep = period_coverage(catalog, PROG, [ev(1, "01-10", "pass")], JAN1, JAN31, now=NOW)
    a = spec(rep, "LOG-01.A1")
    assert a["pass_days"] == 22
    assert a["gaps"][0] == {"from": "2026-01-01", "to": "2026-01-09", "days": 9, "fail_days": 0, "no_data_days": 9}


def test_gap_of_exactly_seven_days_not_listed(catalog):
    entries = [ev(1, "01-01", "pass"), ev(2, "01-11", "fail"), ev(3, "01-18", "pass")]   # fail 11..17 = 7 days
    a = spec(period_coverage(catalog, PROG, entries, JAN1, JAN31, now=NOW), "LOG-01.A1")
    assert a["gaps"] == [] and a["pass_days"] == 24


def test_latest_result_as_of_day_uses_seq_within_same_day(catalog):
    entries = [ev(1, "01-01", "fail"), ev(2, "01-01", "pass")]
    a = spec(period_coverage(catalog, PROG, entries, JAN1, JAN31, now=NOW), "LOG-01.A1")
    assert a["pct"] == 100.0 and a["gaps"] == []


def test_worst_zone_wins_per_day(catalog):
    prog = Program.model_validate({
        "slug": "a", "name": "Acme", "frameworks": ["soc2-2017"],
        "systems": {"aws": {"profile": "p", "account_id": "1"}},
        "zones": [{"id": "eu", "name": "EU", "systems": {"aws": {"profile": "q", "account_id": "2"}}}]})
    entries = [ev(1, "01-01", "pass"), ev(2, "01-16", "pass", zone="eu")]
    a = spec(period_coverage(catalog, prog, entries, JAN1, JAN31, now=NOW), "LOG-01.A1")
    assert a["zones"] == ["main", "eu"]
    assert a["zone_pct"] == {"main": 100.0, "eu": 51.6}
    assert a["pass_days"] == 16 and a["pct"] == 51.6
    assert a["gaps"][0]["days"] == 15 and a["gaps"][0]["no_data_days"] == 15


def test_unconfigured_connector_is_na(catalog):
    prog = Program.model_validate({"slug": "a", "name": "Acme", "frameworks": ["soc2-2017"]})
    a = spec(period_coverage(catalog, prog, [], JAN1, JAN31, now=NOW), "LOG-01.A1")
    assert a["status"] == "n/a" and a["gaps"] == []


def test_excluded_control_skipped(catalog):
    prog = Program.model_validate({"slug": "a", "name": "Acme", "frameworks": ["soc2-2017"],
                                   "systems": {"aws": {"profile": "p", "account_id": "1"}},
                                   "exclusions": [{"control": "LOG-01", "reason": "Handled by parent company"}]})
    rep = period_coverage(catalog, prog, [], JAN1, JAN31, now=NOW)
    assert all(a["control"] != "LOG-01" for a in rep["automated"])


def test_manual_quarterly_intervals(catalog):
    entries = [{"seq": 1, "id": "EV-000001", "collected_at": "2026-02-10T00:00:00+00:00", "spec": "IAM-02.M1"},
               {"seq": 2, "id": "EV-000002", "collected_at": "2026-08-01T00:00:00+00:00", "spec": "IAM-02.M1"}]
    rep = period_coverage(catalog, PROG, entries, date(2026, 1, 1), date(2026, 9, 30), now=NOW)
    m = next(x for x in rep["manual"] if x["spec"] == "IAM-02.M1")
    assert (m["met"], m["required"]) == (2, 3)
    assert m["missing"] == ["2026-04-01..2026-06-30"]
    assert m["intervals"][0]["evidence"] == ["EV-000001"]
    m2 = next(x for x in rep["manual"] if x["spec"] == "IAM-02.M2")
    assert m2["met"] == 0 and m2["required"] == 3


def test_manual_event_and_annual_need_one_record(catalog):
    entries = [{"seq": 1, "id": "EV-000001", "collected_at": "2026-05-10T00:00:00+00:00", "spec": "CHG-01.M1"}]
    rep = period_coverage(catalog, PROG, entries, JAN1, date(2026, 12, 31), now=NOW)
    chg = next(x for x in rep["manual"] if x["spec"] == "CHG-01.M1")      # event control
    assert (chg["met"], chg["required"]) == (1, 1)
    pol = next(x for x in rep["manual"] if x["spec"] == "POL-01.M1")      # annual control
    assert (pol["met"], pol["required"]) == (0, 1)


def test_required_intervals():
    assert required_intervals("quarterly", date(2026, 2, 15), date(2026, 8, 10)) == [
        (date(2026, 2, 15), date(2026, 3, 31)), (date(2026, 4, 1), date(2026, 6, 30)),
        (date(2026, 7, 1), date(2026, 8, 10))]
    assert required_intervals("monthly", date(2026, 11, 20), date(2027, 1, 5)) == [
        (date(2026, 11, 20), date(2026, 11, 30)), (date(2026, 12, 1), date(2026, 12, 31)),
        (date(2027, 1, 1), date(2027, 1, 5))]
    assert required_intervals("annual", JAN1, JAN31) == [(JAN1, JAN31)]
    assert required_intervals("event", JAN1, JAN31) == [(JAN1, JAN31)]
    assert required_intervals("weekly", date(2026, 1, 1), date(2026, 1, 12))[0] == (date(2026, 1, 1), date(2026, 1, 4))
    assert len(required_intervals("daily", JAN1, JAN31)) == 31
    assert required_intervals("continuous", JAN1, JAN31, 90) == [(JAN1, JAN31)]
    assert len(required_intervals("quarterly", date(2025, 11, 1), date(2026, 5, 1))) == 3     # year rollover


def test_deterministic_and_validation(catalog):
    entries = [ev(1, "01-01", "pass")]
    a = period_coverage(catalog, PROG, entries, JAN1, JAN31, now=NOW)
    b = period_coverage(catalog, PROG, entries, JAN1, JAN31, now=NOW)
    assert json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)
    with pytest.raises(ValueError):
        period_coverage(catalog, PROG, entries, JAN31, JAN1, now=NOW)
    with pytest.raises(ValueError):
        period_coverage(catalog, PROG, entries, JAN1, JAN31, "iso27001-2022", now=NOW)
    md = period_md(a, "Acme")
    assert "not an audit opinion" in md and "| LOG-01.A1 |" in md


def test_cli_writes_md_and_json(acme, capsys):
    assert main(["--no-git", "period", acme, "--from", "2026-01-01", "--to", "2026-03-31",
                 "--framework", "iso27001-2022"]) == 0
    d = client_dir(acme) / "reports"
    js = json.loads((d / "period-iso27001-2022-20260101-20260331.json").read_text(encoding="utf-8"))
    assert js["days"] == 90 and js["framework"] == "iso27001-2022"
    assert (d / "period-iso27001-2022-20260101-20260331.md").exists()
    assert main(["--no-git", "period", acme, "--from", "2026-03-31", "--to", "2026-01-01"]) == 2
