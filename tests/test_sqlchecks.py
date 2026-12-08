import json
from datetime import datetime, timezone

import duckdb
import pytest

from trustkit.evidence import EvidenceStore
from trustkit.models import Program, SqlCheck
from trustkit.sqlchecks import run_sql_check

NOW = datetime(2026, 12, 1, tzinfo=timezone.utc)
PROGRAM = Program.model_validate({"slug": "a", "name": "A", "frameworks": ["soc2-2017"]})
LEAVER = SqlCheck.model_validate({
    "id": "sql.people.leaver_active_account", "title": "Leavers have no active accounts",
    "requires": ["people", "accounts"],
    "query": "select a.system, a.person_id from accounts a join people p using (person_id) "
             "where p.status = 'terminated' and a.status = 'active'"})


def snap(root, dataset, source, rows):
    d = root / "datasets" / dataset / source
    d.mkdir(parents=True, exist_ok=True)
    (d / "2026-12-01.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")


def test_leaver_with_active_account_fails(tmp_path):
    snap(tmp_path, "people", "hr", [{"person_id": "p1", "status": "terminated"}, {"person_id": "p2", "status": "active"}])
    snap(tmp_path, "accounts", "okta", [{"system": "okta", "person_id": "p1", "status": "active"}])
    e = run_sql_check(LEAVER, tmp_path, EvidenceStore(tmp_path), program=PROGRAM, now=NOW)
    assert e["result"] == "fail" and e["records"] == 1
    body = json.loads((tmp_path / "evidence" / e["path"]).read_text(encoding="utf-8"))
    assert body["exceptions"] == [{"system": "okta", "person_id": "p1"}]


def test_clean_passes(tmp_path):
    snap(tmp_path, "people", "hr", [{"person_id": "p1", "status": "terminated"}])
    snap(tmp_path, "accounts", "okta", [{"system": "okta", "person_id": "p1", "status": "deprovisioned"}])
    assert run_sql_check(LEAVER, tmp_path, EvidenceStore(tmp_path), program=PROGRAM, now=NOW)["result"] == "pass"


def test_multiple_sources_unioned(tmp_path):
    snap(tmp_path, "people", "hr", [{"person_id": "p1", "status": "terminated"}])
    snap(tmp_path, "accounts", "okta", [{"system": "okta", "person_id": "p9", "status": "active"}])
    snap(tmp_path, "accounts", "github", [{"system": "github", "person_id": "p1", "status": "active", "is_admin": True}])
    e = run_sql_check(LEAVER, tmp_path, EvidenceStore(tmp_path), program=PROGRAM, now=NOW)
    assert e["records"] == 1


def test_missing_dataset_hint(tmp_path):
    snap(tmp_path, "people", "hr", [{"person_id": "p1", "status": "active"}])
    with pytest.raises(ValueError, match="accounts"):
        run_sql_check(LEAVER, tmp_path, EvidenceStore(tmp_path), program=PROGRAM, now=NOW)


def test_params_table_exposes_sla(tmp_path):
    snap(tmp_path, "findings", "snyk", [{"finding_id": "f1", "severity": "critical", "status": "open",
                                         "opened_at": "2026-10-01T00:00:00Z"}])
    q = SqlCheck.model_validate({
        "id": "sql.vuln.sla_breach", "title": "t", "requires": ["findings"],
        "query": "select finding_id from findings f where status = 'open' and "
                 "date_diff('day', cast(opened_at as timestamp), (select cast(value as timestamp) from params where key = 'now')) "
                 "> (select cast(value as integer) from params where key = 'sla_' || f.severity)"})
    assert run_sql_check(q, tmp_path, EvidenceStore(tmp_path), program=PROGRAM, now=NOW)["result"] == "fail"


def test_query_cannot_read_files(tmp_path):
    snap(tmp_path, "people", "hr", [{"person_id": "p1", "status": "active"}])
    evil = SqlCheck.model_validate({"id": "sql.x", "title": "x", "requires": ["people"],
                                    "query": "select * from read_csv('C:/Windows/win.ini')"})
    with pytest.raises(duckdb.Error):
        run_sql_check(evil, tmp_path, EvidenceStore(tmp_path), program=PROGRAM, now=NOW)


def test_missing_optional_contract_columns_are_null_typed(tmp_path):
    # accounts snapshot without username / is_admin / mfa columns (typical CSV import)
    snap(tmp_path, "accounts", "csv", [{"system": "okta", "person_id": "p1", "status": "active"}])
    q = SqlCheck.model_validate({
        "id": "sql.t.cols", "title": "t", "requires": ["accounts"],
        "query": "select coalesce(person_id, username) as who from accounts where is_admin and not mfa "
                 "group by system, coalesce(person_id, username)"})
    e = run_sql_check(q, tmp_path, EvidenceStore(tmp_path), program=PROGRAM, now=NOW)
    assert e["result"] == "pass"            # unknown admin/mfa (NULL) is never flagged
