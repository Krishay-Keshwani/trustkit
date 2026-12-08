"""Every SQL check in catalog/sqlchecks: a 'pass' fixture must pass and a 'fail' fixture must fail.

Fixtures: tests/sqlchecks/fixtures/<check id>/{pass,fail}/<dataset>.jsonl (one file per dataset in `requires`).
Fixtures always carry every column the query touches (contract columns the vendor does not supply are null), which is also
how real connectors behave: they emit the full contract with nulls (see catalog/connectors/*.yaml).
"""
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

import pytest

from trustkit.catalog import Catalog
from trustkit.evidence import EvidenceStore
from trustkit.models import Program
from trustkit.sqlchecks import run_sql_check

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = Path(__file__).parent / "fixtures"
CATALOG = Catalog(ROOT / "catalog")
IDS = sorted(CATALOG.sqlchecks)
NOW = datetime(2026, 12, 8, tzinfo=timezone.utc)
PROGRAM = Program.model_validate({"slug": "acme", "name": "Acme", "frameworks": ["soc2-2017"], "regulators": ["cert-in"]})
PROGRAM_PLAIN = Program.model_validate({"slug": "acme", "name": "Acme", "frameworks": ["soc2-2017"]})
REQUIRED_IDS = """sql.people.leaver_active_account sql.people.active_without_account_owner sql.accounts.admin_without_mfa
sql.accounts.no_mfa sql.accounts.dormant_90d sql.people.no_training_365d sql.people.no_bgv sql.devices.unencrypted
sql.devices.stale_checkin_14d sql.devices.person_without_device_record sql.change.self_approved sql.change.merged_without_review
sql.vuln.sla_breach sql.incidents.cert_in_6h sql.repos.default_branch_unprotected""".split()


def _load(check_id, kind, tmp_path, monkeypatch=None):
    client = tmp_path / kind
    for ds in CATALOG.sqlchecks[check_id].requires:
        src = FIXTURES / check_id / kind / f"{ds}.jsonl"
        assert src.exists(), f"{check_id}: missing fixture {kind}/{ds}.jsonl"
        dst = client / "datasets" / ds / "fixture"
        dst.mkdir(parents=True)
        shutil.copy(src, dst / "2026-12-08.jsonl")
    return client


def _run(check_id, kind, tmp_path, program=PROGRAM):
    client = _load(check_id, kind, tmp_path)
    return client, run_sql_check(CATALOG.sqlchecks[check_id], client, EvidenceStore(client), program=program, now=NOW)


def test_pack_size_and_required_ids():
    assert len(IDS) >= 40
    assert set(REQUIRED_IDS) <= set(IDS)
    assert all(i.startswith("sql.") and i.count(".") == 2 for i in IDS)
    assert {p.name for p in FIXTURES.iterdir() if p.is_dir()} == set(IDS), "fixture dir without a check (or vice versa)"


@pytest.mark.parametrize("check_id", IDS)
def test_pass_fixture_passes(check_id, tmp_path):
    _, e = _run(check_id, "pass", tmp_path)
    assert e["result"] == "pass" and e["records"] == 0


@pytest.mark.parametrize("check_id", IDS)
def test_fail_fixture_fails(check_id, tmp_path):
    client, e = _run(check_id, "fail", tmp_path)
    assert e["result"] == "fail" and e["records"] >= 1
    body = json.loads((client / "evidence" / e["path"]).read_text(encoding="utf-8"))
    assert body["exception_count"] == e["records"] and "@" not in json.dumps(body["exceptions"])


def test_cert_in_check_is_silent_without_regulator(tmp_path):
    _, e = _run("sql.incidents.cert_in_6h", "fail", tmp_path, program=PROGRAM_PLAIN)
    assert e["result"] == "pass"


def test_sla_uses_program_sla_params(tmp_path):
    slow = Program.model_validate({"slug": "a", "name": "A", "frameworks": ["soc2-2017"], "sla": {"critical": 60, "low": 365}})
    _, e = _run("sql.vuln.sla_breach", "fail", tmp_path, program=slow)
    assert e["result"] == "pass"        # critical opened 2026-11-01 is 37 days old: inside a 60-day SLA


def test_admin_mfa_merges_companion_report_rows(tmp_path):
    client, e = _run("sql.accounts.admin_without_mfa", "fail", tmp_path)
    body = json.loads((client / "evidence" / e["path"]).read_text(encoding="utf-8"))
    assert [(r["system"], r["person_id"]) for r in body["exceptions"]] == [("microsoft-entra", "p1")]
