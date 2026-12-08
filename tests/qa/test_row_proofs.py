"""Acceptance proofs for scorecard rows 4 (drift), 5 (soak) and 24 (zones), built on core APIs only."""
from datetime import datetime, timedelta, timezone

import pytest
import yaml

from trustkit.catalog import Catalog
from trustkit.cli import main
from trustkit.client import init_client
from trustkit.commands import core
from trustkit.commands._util import ctx
from trustkit.datasets import import_csv
from trustkit.sqlchecks import run_sql_check
from trustkit.status import compute, diff

T0 = datetime(2026, 11, 1, tzinfo=timezone.utc)
AWS = {"profile": "acme-ro", "account_id": "111122223333", "region": "ap-south-1"}


def new_client(**program_extra):
    d = init_client("acme", "Acme Test Co", ["soc2-2017"], Catalog(), run_git=False)
    f = d / "program.yaml"
    prog = yaml.safe_load(f.read_text(encoding="utf-8"))
    prog.update(program_extra)
    f.write_text(yaml.safe_dump(prog), encoding="utf-8")
    return ctx("acme")


def add_check(c, check, result, when, zone="main"):
    return c.store.add_bytes(b"{}", name=f"{check}.json", now=when,
                             meta={"source": "aws", "check": check, "result": result, "zone": zone})


# ------------------------------------------------------------------------------------- row 4
def test_monitor_pass_to_fail_emits_exactly_one_control_line_and_then_is_silent(trust_home, monkeypatch, capsys):
    c = new_client(systems={"aws": AWS})
    monkeypatch.setattr(core, "run_cli_checks", lambda *a, **k: [])       # never call the aws CLI in tests
    add_check(c, "aws.cloudtrail.multi_region", "pass", datetime.now(timezone.utc))
    assert main(["--no-git", "monitor", "acme"]) == 0
    capsys.readouterr()                                                    # baseline run prints "new" lines
    add_check(c, "aws.cloudtrail.multi_region", "fail", datetime.now(timezone.utc))
    assert main(["--no-git", "monitor", "acme"]) == 0
    lines = [ln for ln in capsys.readouterr().out.splitlines() if "LOG-01" in ln]
    assert lines == ["[acme] LOG-01: pass -> fail"]
    assert main(["--no-git", "monitor", "acme"]) == 0
    assert capsys.readouterr().out == ""                                   # nothing changed: silent


def test_status_diff_reports_only_changes():
    old = {"controls": {"A": {"status": "pass"}, "B": {"status": "pass"}}, "frameworks": {}}
    new = {"controls": {"A": {"status": "fail"}, "B": {"status": "pass"}}, "frameworks": {}}
    assert diff(old, new) == ["A: pass -> fail"] and diff(new, new) == []


# ------------------------------------------------------------------------------------- row 5
def test_soak_30_nightly_runs_keep_the_evidence_chain_valid(trust_home, tmp_path):
    c = new_client()
    people = tmp_path / "people.csv"
    accounts = tmp_path / "accounts.csv"
    leaver_check = Catalog().sqlchecks.get("sql.people.leaver_active_account")
    if leaver_check is None:                                # fall back to the fixture check shape when the pack is not merged
        from trustkit.models import SqlCheck
        leaver_check = SqlCheck.model_validate({
            "id": "sql.people.leaver_active_account", "title": "Leavers have no active accounts", "requires": ["people", "accounts"],
            "query": "select a.system, a.person_id from accounts a join people p using (person_id) "
                     "where p.status = 'terminated' and a.status = 'active'"})
    for night in range(30):
        when = T0 + timedelta(days=night, hours=2)
        status = "terminated" if night >= 20 else "active"                # a leaver appears on night 20
        end = "2026-10-21" if status == "terminated" else ""
        people.write_text(f"Email,Status,End\nalice@example.com,{status},{end}\nbob@example.com,active,\n", encoding="utf-8")
        accounts.write_text("Email,System,State\nalice@example.com,okta,active\nbob@example.com,okta,active\n", encoding="utf-8")
        import_csv(c.dir, c.store, c.program, "people", people, {"email": "Email", "status": "Status", "end_date": "End"}, source="hr-csv", now=when)
        import_csv(c.dir, c.store, c.program, "accounts", accounts, {"email": "Email", "system": "System", "status": "State"},
                   source="okta-csv", now=when)
        e = run_sql_check(leaver_check, c.dir, c.store, program=c.program, now=when)
        assert e["result"] == ("fail" if night >= 20 else "pass")
    assert len(c.store.entries()) == 90
    assert c.store.verify() == []
    st = compute(c.catalog, c.program, c.store.entries(), T0 + timedelta(days=30))
    assert "controls" in st


def test_soak_chain_detects_tampering(trust_home, tmp_path):
    c = new_client()
    for i in range(5):
        c.store.add_bytes(f"night {i}".encode(), name="n.txt", now=T0 + timedelta(days=i), meta={"source": "manual", "spec": "POL-01.M1"})
    assert c.store.verify() == []
    victim = c.store.root / c.store.entries()[2]["path"]
    victim.write_bytes(b"edited after the fact")
    problems = c.store.verify()
    assert len(problems) == 1 and "file hash mismatch" in problems[0] and "EV-000003" in problems[0]


# ------------------------------------------------------------------------------------- row 24
def test_zone_status_worst_zone_wins_and_is_reported_per_zone(trust_home):
    c = new_client(systems={"aws": AWS}, zones=[{"id": "eu-entity", "name": "EU entity", "systems": {"aws": {**AWS, "region": "eu-west-1"}}}])
    now = datetime.now(timezone.utc)
    add_check(c, "aws.cloudtrail.multi_region", "pass", now, zone="main")
    add_check(c, "aws.cloudtrail.multi_region", "fail", now, zone="eu-entity")
    st = compute(c.catalog, c.program, c.store.entries(), now)
    spec = st["controls"]["LOG-01"]["specs"]["LOG-01.A1"]
    assert st["controls"]["LOG-01"]["status"] == "fail"
    assert spec["zones"] == {"main": "pass", "eu-entity": "fail"}
    add_check(c, "aws.cloudtrail.multi_region", "pass", now, zone="eu-entity")
    st = compute(c.catalog, c.program, c.store.entries(), now)
    assert st["controls"]["LOG-01"]["status"] == "pass"
