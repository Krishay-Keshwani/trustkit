import json
from datetime import datetime, timezone

import pytest

from trustkit.checks import build_argv, run_check
from trustkit.evidence import EvidenceStore
from trustkit.models import Program
from trustkit.readonly import WriteAttempt

NOW = datetime(2026, 12, 1, tzinfo=timezone.utc)
PROGRAM = Program.model_validate({
    "slug": "acme", "name": "Acme", "frameworks": ["soc2-2017"],
    "systems": {
        "aws": {"profile": "acme-ro", "account_id": "111122223333", "region": "ap-south-1"},
        "github": {"org": "acme", "token_env": "ACME_GH_TOKEN",
                   "repos": [{"name": "api", "branch": "main"}, {"name": "web", "branch": "prod"}]},
    },
})


def fake(responses):
    calls = []

    def ex(argv, env):
        calls.append((argv, env))
        joined = " ".join(argv)
        for frag, (rc, out) in responses.items():
            if frag in joined:
                return rc, out if isinstance(out, str) else json.dumps(out), ""
        return 1, "", "no fake response"

    ex.calls = calls
    return ex


def test_build_argv_adds_profile(catalog):
    argv = build_argv(catalog.checks["aws.guardduty.enabled"], PROGRAM.systems.model_dump())
    assert argv == ["aws", "guardduty", "list-detectors", "--region", "ap-south-1",
                    "--profile", "acme-ro", "--output", "json"]


def test_pass(catalog, tmp_path):
    ex = fake({"get-account-summary": (0, {"SummaryMap": {"AccountMFAEnabled": 1}})})
    e = run_check(catalog.checks["aws.iam.root_mfa"], PROGRAM, EvidenceStore(tmp_path), executor=ex, now=NOW)
    assert e["result"] == "pass" and e["check"] == "aws.iam.root_mfa"


def test_fail(catalog, tmp_path):
    ex = fake({"get-account-summary": (0, {"SummaryMap": {"AccountMFAEnabled": 0}})})
    e = run_check(catalog.checks["aws.iam.root_mfa"], PROGRAM, EvidenceStore(tmp_path), executor=ex, now=NOW)
    assert e["result"] == "fail"


def test_cli_error_is_error(catalog, tmp_path):
    ex = fake({"get-account-summary": (255, "AccessDenied")})
    e = run_check(catalog.checks["aws.iam.root_mfa"], PROGRAM, EvidenceStore(tmp_path), executor=ex, now=NOW)
    assert e["result"] == "error"


def test_foreach_all_must_pass_and_token_not_stored(catalog, tmp_path, monkeypatch):
    token = "ghp_" + "x" * 36
    monkeypatch.setenv("ACME_GH_TOKEN", token)
    ex = fake({"api/branches/main": (0, {"required_pull_request_reviews": {"required_approving_review_count": 1}}),
               "web/branches/prod": (1, "Branch not protected")})
    e = run_check(catalog.checks["github.repo.review_required"], PROGRAM, EvidenceStore(tmp_path), executor=ex, now=NOW)
    assert e["result"] == "fail"
    assert len(ex.calls) == 2 and all(env["GH_TOKEN"] == token for _, env in ex.calls)
    assert token not in (tmp_path / "evidence" / e["path"]).read_text(encoding="utf-8")


def test_missing_token(catalog, tmp_path, monkeypatch):
    monkeypatch.delenv("ACME_GH_TOKEN", raising=False)
    with pytest.raises(ValueError, match="ACME_GH_TOKEN"):
        run_check(catalog.checks["github.org.2fa_required"], PROGRAM, EvidenceStore(tmp_path), executor=fake({}), now=NOW)


def test_unconfigured_connector(catalog, tmp_path):
    prog = Program.model_validate({"slug": "x", "name": "X", "frameworks": ["soc2-2017"]})
    with pytest.raises(ValueError, match="no 'aws' system"):
        run_check(catalog.checks["aws.iam.root_mfa"], prog, EvidenceStore(tmp_path), executor=fake({}), now=NOW)


def test_write_command_refused_before_execution(catalog, tmp_path):
    chk = catalog.checks["aws.iam.root_mfa"].model_copy(update={"command": ["aws", "iam", "delete-user"]})
    ex = fake({})
    with pytest.raises(WriteAttempt):
        run_check(chk, PROGRAM, EvidenceStore(tmp_path), executor=ex, now=NOW)
    assert ex.calls == []
