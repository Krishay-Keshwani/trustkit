from datetime import date
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from trustkit.aisystems import AIRegister, AISystem, validate_register
from trustkit.cli import main

TODAY = date(2026, 12, 8)
BASE = {"id": "support-bot", "name": "Support bot", "vendor": "Acme AI", "model": "gpt-x", "purpose": "Draft replies",
        "data_shared": ["ticket text"], "personal_data": True, "risk_tier": "limited", "role": "deployer",
        "approved_by": "CTO", "approved_at": "2026-11-01", "review_due": "2027-05-01", "human_oversight": "agent reviews"}


def reg(*overrides):
    return AIRegister.model_validate({"systems": [{**BASE, "id": f"s{i}-bot", **o} for i, o in enumerate(overrides)]})


def msgs(r):
    return [str(f) for f in validate_register(r, TODAY)]


def test_clean_register_has_no_findings():
    assert msgs(reg({})) == []


def test_flags_each_rule():
    out = msgs(reg({"risk_tier": "high", "human_oversight": None}, {"review_due": "2026-12-01"},
                   {"risk_tier": "prohibited"}, {"approved_by": None}, {"review_due": None}))
    assert any("s0-bot" in m and "human_oversight" in m and m.startswith("ERROR") for m in out)
    assert any("s1-bot" in m and "overdue" in m and m.startswith("ERROR") for m in out)
    assert any("s2-bot" in m and "prohibited" in m and m.startswith("ERROR") for m in out)
    assert any("s3-bot" in m and "not approved" in m and m.startswith("WARN") for m in out)
    assert any("s4-bot" in m and "no review_due" in m and m.startswith("WARN") for m in out)
    assert not any("s0-bot" in m and "overdue" in m for m in out)


def test_high_risk_with_oversight_is_fine():
    assert msgs(reg({"risk_tier": "high"})) == []
    assert any("human_oversight" in m for m in msgs(reg({"risk_tier": "high", "human_oversight": "  "})))


@pytest.mark.parametrize("patch", [{"risk_tier": "scary"}, {"role": "user"}, {"extra": 1}, {"id": "Bad Id"},
                                   {"personal_data": None}, {"review_due": "soon"}])
def test_strict_schema(patch):
    with pytest.raises(ValidationError):
        AISystem.model_validate({**BASE, **patch})


def test_duplicate_ids_rejected():
    with pytest.raises(ValidationError):
        AIRegister.model_validate({"systems": [BASE, BASE]})


def _client(trust_home, systems):
    assert main(["--no-git", "client", "init", "acme", "--name", "Acme", "--frameworks", "soc2-2017,iso27001-2022"]) == 0
    c = trust_home / "clients" / "acme"
    (c / "ai-systems").mkdir(exist_ok=True)
    (c / "ai-systems" / "register.yaml").write_text(yaml.safe_dump({"systems": systems}), encoding="utf-8")
    return c


def test_cli_list_validate_and_evidence(trust_home, capsys):
    c = _client(trust_home, [{**BASE, "review_due": "2099-01-01"}])
    assert main(["ai", "list", "acme"]) == 0
    assert "support-bot" in capsys.readouterr().out
    assert main(["--no-git", "ai", "validate", "acme", "--evidence"]) == 0
    out = capsys.readouterr().out
    assert "AIG-100.M1" in out and "0 errors" in out
    entries = [__import__("json").loads(l) for l in (c / "evidence" / "manifest.jsonl").read_text(encoding="utf-8").splitlines()]
    assert entries[-1]["spec"] == "AIG-100.M1" and entries[-1]["source"] == "manual"
    assert main(["evidence", "verify", "acme"]) == 0


def test_cli_validate_fails_and_withholds_evidence(trust_home, capsys):
    c = _client(trust_home, [{**BASE, "risk_tier": "high", "human_oversight": None, "review_due": "2099-01-01"}])
    assert main(["--no-git", "ai", "validate", "acme", "--evidence"]) == 1
    assert "evidence NOT written" in capsys.readouterr().out
    assert not (c / "evidence" / "manifest.jsonl").exists()


def test_cli_validate_schema_error_and_missing_file(trust_home):
    c = _client(trust_home, [{**BASE, "risk_tier": "weird"}])
    assert main(["--no-git", "ai", "validate", "acme"]) == 2
    (c / "ai-systems" / "register.yaml").unlink()
    assert main(["--no-git", "ai", "validate", "acme"]) == 2


def test_cli_propose_does_not_touch_register(trust_home, capsys):
    c = _client(trust_home, [])
    d = c / "datasets" / "apps" / "okta"
    d.mkdir(parents=True)
    (d / "2026-12-01.jsonl").write_text('{"app": "Claude", "users": 3, "is_ai": true, "source": "okta"}\n', encoding="utf-8")
    before = (c / "ai-systems" / "register.yaml").read_text(encoding="utf-8")
    assert main(["--no-git", "ai", "propose", "acme"]) == 0
    assert (c / "ai-systems" / "register.yaml").read_text(encoding="utf-8") == before
    prop = yaml.safe_load((c / "ai-systems" / "proposed.yaml").read_text(encoding="utf-8"))
    assert [p["id"] for p in prop["proposals"]] == ["claude"]


def test_control_aig_100_is_in_catalog_and_mapped(catalog):
    assert "AIG-100" in catalog.controls and catalog.evidence_spec("AIG-100.M1").kind == "manual"
    assert set(catalog.mappings["iso27001-2022"]["AIG-100"]) == {"A.5.9", "A.5.23"}
    assert catalog.mappings["soc2-2017"]["AIG-100"] == ["CC3.2"]
    assert catalog.validate() == []
