"""Every check has a remediation guide with all sections; `trust fixit` prints guidance and never executes."""
import re
from pathlib import Path
import subprocess

import pytest

from trustkit.cli import main
from trustkit.commands import fixit

PLANNED_SQL = [
    "sql.people.leaver_active_account", "sql.people.active_without_account_owner",
    "sql.accounts.admin_without_mfa", "sql.accounts.no_mfa", "sql.accounts.dormant_90d",
    "sql.people.no_training_365d", "sql.people.no_bgv", "sql.devices.unencrypted",
    "sql.devices.stale_checkin_14d", "sql.devices.person_without_device_record",
    "sql.change.self_approved", "sql.change.merged_without_review", "sql.vuln.sla_breach",
    "sql.incidents.cert_in_6h", "sql.repos.default_branch_unprotected",
]
SECTIONS = ["## Why it matters", "## Console steps", "## CLI", "## Terraform / IaC", "## Verify"]
ROOT = Path(__file__).resolve().parents[2]
REM = ROOT / "catalog" / "remediations"


def all_ids(catalog):
    return sorted(catalog.all_check_ids() | set(PLANNED_SQL))


def test_every_check_has_a_remediation(catalog):
    missing = [i for i in all_ids(catalog) if not (REM / f"{i}.md").is_file()]
    assert missing == []


def test_no_orphan_remediation_files(catalog):
    known = set(all_ids(catalog))
    assert [p.stem for p in REM.glob("*.md") if p.stem not in known] == []


@pytest.mark.parametrize("path", sorted(REM.glob("*.md")), ids=lambda p: p.stem)
def test_remediation_has_all_sections(path):
    text = path.read_text(encoding="utf-8")
    for s in SECTIONS:
        assert s in text, f"{path.name} lacks {s}"
    assert re.search(r"run this yourself", text, re.I), f"{path.name}: change command must be labelled"
    assert f"trust check run <slug> --only {path.stem}" in text
    assert "compliant" not in text.lower().replace("non-compliant", "")


def test_summary_extraction():
    s = fixit.summary(REM / "aws.iam.root_mfa.md")
    assert s and len(s) < 300 and not s.startswith("#")


def _client(trust_home, check_result):
    main(["--no-git", "client", "init", "acme", "--name", "Acme", "--frameworks", "soc2-2017"])
    return trust_home / "clients" / "acme"


def test_fixit_lists_failing_automated_specs(trust_home, capsys, monkeypatch):
    _client(trust_home, "fail")
    status = {"controls": {
        "IAM-01": {"status": "fail", "specs": {
            "IAM-01.A1": {"status": "fail", "evidence": "ev-1"},
            "IAM-01.A2": {"status": "pass", "evidence": "ev-2"},
            "IAM-01.M1": {"status": "no-evidence", "evidence": None}}},
        "LOG-01": {"status": "error", "specs": {"LOG-01.A1": {"status": "error", "evidence": "ev-3"}}},
        "BCK-01": {"status": "pass", "specs": {"BCK-01.A1": {"status": "pass", "evidence": "ev-4"}}}}}
    monkeypatch.setattr(fixit, "compute_status", lambda c: status)
    calls = []
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: calls.append(a))
    assert main(["fixit", "acme"]) == 0
    out = capsys.readouterr().out
    assert "aws.iam.root_mfa" in out and "remediations" in out and "IAM-01.A1" in out
    assert "github.org.2fa_required" not in out          # passing spec not listed
    assert "LOG-01" not in out                            # only failing, not error
    assert calls == []                                    # nothing executed


def test_fixit_nothing_failing(trust_home, capsys, monkeypatch):
    _client(trust_home, "pass")
    monkeypatch.setattr(fixit, "compute_status", lambda c: {"controls": {}})
    assert main(["fixit", "acme"]) == 0
    assert "no failing automated checks" in capsys.readouterr().out
