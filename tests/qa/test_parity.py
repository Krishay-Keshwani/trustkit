import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from trustkit.catalog import Catalog
from trustkit.cli import main
from trustkit.parity import (ParityCheck, ParityFile, PytestBackend, evaluate, k_match, load_attestations, load_parity,
                             render, select_nodes, summary_line, to_json)

ROOT = Path(__file__).resolve().parents[2]


# ----------------------------------------------------------------------------- the shipped scorecard
def test_shipped_scorecard_has_41_well_formed_rows():
    pf = load_parity(ROOT / "catalog" / "parity.yaml")
    assert [r.id for r in pf.rows] == list(range(1, 42))
    assert all(r.capability and r.phase for r in pf.rows)
    assert all(r.checks for r in pf.rows)


def test_shipped_scorecard_keeps_honest_thresholds():
    pf = {r.id: r for r in load_parity(ROOT / "catalog" / "parity.yaml").rows}
    assert any(c.metric == "verified_connectors>=130" for c in pf[7].checks)
    assert any(c.type == "catalog_metric" and c.metric == "sqlchecks>=40" for c in pf[8].checks)
    assert any(c.metric == "mapped_frameworks>=26" for c in pf[2].checks)
    assert any(c.metric == "digitised_frameworks>=50" for c in pf[3].checks)
    assert any(c.type == "manual" for c in pf[40].checks) and any(c.type == "manual" for c in pf[39].checks)
    assert any("soc2-2017: readiness" in (c.stdout_regex or "") for c in pf[41].checks)


def test_shipped_commands_use_the_exact_command_names():
    pf = load_parity(ROOT / "catalog" / "parity.yaml")
    used = {c.argv[1] for r in pf.rows for c in r.checks if c.type == "command" and c.argv and c.argv[0] == "trust"}
    expected = {"soa", "period", "audit", "export", "incident", "access-review", "sample", "policy", "risk", "vendor", "privacy",
                "assets", "endpoint", "discover", "ai", "answers", "questionnaire", "kb", "mcp", "portal", "automation",
                "playbook", "notify", "fixit", "dataset", "connector"}
    assert expected <= used


def test_shipped_attestations_file_is_empty_so_row_40_is_honestly_red():
    assert (ROOT / "catalog" / "parity-attestations.yaml").exists()
    assert load_attestations(ROOT / "catalog" / "parity-attestations.yaml") == {}


# ----------------------------------------------------------------------------- selectors
@pytest.mark.parametrize("expr,node,expected", [
    ("soak", "tests/qa/test_soak.py::test_soak_30_nights", True),
    ("auditor and revok", "tests/x.py::test_auditor_access_revoked", True),
    ("auditor and revok", "tests/x.py::test_auditor_sees_chain", False),
    ("a or b", "tests/x.py::test_b", True),
    ("not (a or b)", "tests/x.py::test_c", True),
    ("not a and b", "tests/x.py::test_a_b", False),
    ("CERT_IN", "tests/x.py::test_cert_in_6h", True),
])
def test_k_match(expr, node, expected):
    assert k_match(expr, node) is expected


def test_k_match_rejects_bad_expression():
    with pytest.raises(ValueError):
        k_match("a and", "x")
    with pytest.raises(ValueError):
        k_match("(a", "x")


def test_select_nodes_by_path_and_expression():
    ids = ["tests/a.py::test_x", "tests/a.py::test_y[1]", "tests/ab.py::test_x", "tests/sub/c.py::test_x"]
    assert select_nodes(ParityCheck(type="pytest", node="tests/a.py"), ids) == ids[:2]
    assert select_nodes(ParityCheck(type="pytest", node="tests/sub"), ids) == [ids[3]]
    assert select_nodes(ParityCheck(type="pytest", node="tests/a.py::test_y"), ids) == [ids[1]]
    assert select_nodes(ParityCheck(type="pytest", node="tests/a.py", k="_y"), ids) == [ids[1]]


def test_schema_rejects_incomplete_checks():
    with pytest.raises(ValueError):
        ParityFile.model_validate({"rows": [{"id": 1, "capability": "x", "checks": [{"type": "command"}]}]})
    with pytest.raises(ValueError):
        ParityFile.model_validate({"rows": [{"id": 1, "capability": "x", "checks": [{"type": "catalog_metric", "metric": "mapped >> 2"}]}]})
    with pytest.raises(ValueError):
        ParityFile.model_validate({"rows": [{"id": 1, "capability": "x", "checks": []}]})
    ok = {"id": 1, "capability": "x", "checks": [{"type": "manual"}]}
    with pytest.raises(ValueError):
        ParityFile.model_validate({"rows": [ok, ok]})


# ----------------------------------------------------------------------------- evaluation with a tiny synthetic file
def tiny(tmp_path):
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "deploy-aws.md").write_text("x", encoding="utf-8")
    rows = [
        {"id": 1, "capability": "command ok", "checks": [{"type": "command", "argv": ["trust", "catalog", "validate"], "stdout_regex": "0 errors"}]},
        {"id": 2, "capability": "command wrong exit", "checks": [{"type": "command", "argv": ["trust", "nope"]}]},
        {"id": 3, "capability": "regex mismatch", "checks": [{"type": "command", "argv": ["trust", "x"], "stdout_regex": "^ZZZ"}]},
        {"id": 4, "capability": "glob ok", "checks": [{"type": "file_glob", "glob": "docs/deploy*.md", "min": 1}]},
        {"id": 5, "capability": "glob short", "checks": [{"type": "file_glob", "glob": "docs/deploy*.md", "min": 2}]},
        {"id": 6, "capability": "metric ok", "checks": [{"type": "catalog_metric", "metric": "mapped_frameworks>=2"}]},
        {"id": 7, "capability": "metric short", "checks": [{"type": "catalog_metric", "metric": "verified_connectors>=130"}]},
        {"id": 8, "capability": "manual", "checks": [{"type": "manual", "note": "service"}]},
        {"id": 9, "capability": "pytest ok", "checks": [{"type": "pytest", "k": "good"}]},
        {"id": 10, "capability": "pytest red", "checks": [{"type": "pytest", "k": "bad"}]},
        {"id": 11, "capability": "pytest none", "checks": [{"type": "pytest", "k": "nonexistent"}]},
        {"id": 12, "capability": "mixed", "checks": [{"type": "file_glob", "glob": "docs/*.md"}, {"type": "catalog_metric", "metric": "sqlchecks>=500"}]},
    ]
    return ParityFile.model_validate({"rows": rows}).rows


def fake_cmd(argv):
    return {"validate": (0, "2 frameworks, 19 controls, 9 checks, 0 errors\n"), "nope": (2, ""), "x": (0, "hello\n")}[argv[-1]]


class FakeBackend(PytestBackend):
    def __init__(self):
        super().__init__(Path("."))

    def prepare(self, checks):
        self.nodeids = ["t.py::test_good", "t.py::test_bad", "t.py::test_other"]
        self.outcomes = {"t.py::test_good": "passed", "t.py::test_bad": "failed", "t.py::test_other": "passed"}


def test_runner_scores_each_row_and_counts_green(tmp_path):
    rows = tiny(tmp_path)
    res = evaluate(rows, root=tmp_path, catalog=Catalog(ROOT / "catalog"), command_runner=fake_cmd, pytest_backend=FakeBackend(), attestations={})
    verdict = {r.row.id: r.ok for r in res}
    assert verdict == {1: True, 2: False, 3: False, 4: True, 5: False, 6: True, 7: False, 8: False, 9: True, 10: False, 11: False, 12: False}
    assert summary_line(res) == "4/12 green"
    text = render(res)
    assert "FAIL" in text and "exit 2, expected 0" in text and "no matching tests exist yet" in text
    assert "verified_connectors = 0, need >= 130" in text and text.splitlines()[-1] == "4/12 green"
    assert [r for r in res if r.row.id == 12][0].reason.startswith("catalog sqlchecks>=500")      # mixed: any failing check = red


def test_manual_row_green_only_with_complete_attestation(tmp_path):
    rows = [r for r in tiny(tmp_path) if r.id == 8]
    red = evaluate(rows, root=tmp_path, catalog=Catalog(ROOT / "catalog"), attestations={})[0]
    assert not red.ok and "no attestation for row 8" in red.reason
    att = tmp_path / "att.yaml"
    att.write_text(yaml.safe_dump({"attestations": [
        {"row": 8, "date": "2026-12-01", "by": "Head of Compliance", "note": "engagement letter"},
        {"row": 9, "date": "2026-12-01", "by": "", "note": "incomplete"}]}), encoding="utf-8")
    loaded = load_attestations(att)
    assert set(loaded) == {8}                                    # incomplete entries do not count
    green = evaluate(rows, root=tmp_path, catalog=Catalog(ROOT / "catalog"), attestations=loaded)[0]
    assert green.ok and "attested by Head of Compliance" in green.reason


def test_broken_check_is_a_red_row_not_a_crash(tmp_path):
    rows = ParityFile.model_validate({"rows": [{"id": 1, "capability": "x", "checks": [{"type": "catalog_metric", "metric": "bogus_metric>=1"}]},
                                               {"id": 2, "capability": "y", "checks": [{"type": "file_glob", "glob": "*.md", "min": 0}]}]}).rows
    res = evaluate(rows, root=tmp_path, catalog=Catalog(ROOT / "catalog"), attestations={})
    assert not res[0].ok and "unknown metric" in res[0].reason and res[1].ok


def test_json_output_shape(tmp_path):
    rows = tiny(tmp_path)[3:6]
    js = to_json(evaluate(rows, root=tmp_path, catalog=Catalog(ROOT / "catalog"), attestations={}))
    assert js["total"] == 3 and js["green"] == 2
    assert js["rows"][1]["checks"][0]["passed"] is False


# ----------------------------------------------------------------------------- real pytest plumbing (plugin, one batch)
def test_pytest_backend_with_real_plugin_runs_union_once(tmp_path):
    proj = tmp_path / "proj"
    (proj / "tests").mkdir(parents=True)
    (proj / "tests" / "test_demo.py").write_text(
        "import pytest\n\ndef test_good(): pass\n\ndef test_bad(): assert False\n\n"
        "@pytest.mark.skip\ndef test_skipped(): pass\n\ndef test_not_selected(): raise SystemExit(9)\n", encoding="utf-8")
    runs = []

    def runner(argv, env):
        runs.append("collect" if "--collect-only" in argv else "run")
        p = subprocess.run([sys.executable, "-m", *argv], cwd=proj, env={**os.environ, **env}, capture_output=True)
        return p.returncode

    be = PytestBackend(proj, runner=runner)
    checks = [ParityCheck(type="pytest", k="good"), ParityCheck(type="pytest", k="bad"), ParityCheck(type="pytest", k="skipped"),
              ParityCheck(type="pytest", node="tests/test_demo.py", k="test_good or test_bad")]
    be.prepare(checks)
    assert runs == ["collect", "run"]                            # one collection, one run for all rows
    assert be.lookup(checks[0]) == (True, "1 tests passed")
    ok, why = be.lookup(checks[1])
    assert not ok and "test_bad" in why and "failed" in why
    ok, why = be.lookup(checks[2])
    assert not ok and "skipped" in why                           # a skipped test is not a pass
    assert not be.lookup(checks[3])[0]
    assert "tests/test_demo.py::test_not_selected" not in be.outcomes


# ----------------------------------------------------------------------------- CLI
def test_cli_parity_prints_n_of_m_green_and_exit_code(tmp_path, capsys):
    f = tmp_path / "parity.yaml"
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "a.md").write_text("x", encoding="utf-8")
    f.write_text(yaml.safe_dump({"rows": [
        {"id": 1, "capability": "has docs", "checks": [{"type": "file_glob", "glob": "docs/*.md"}]},
        {"id": 2, "capability": "needs two", "checks": [{"type": "file_glob", "glob": "docs/*.md", "min": 2}]}]}), encoding="utf-8")
    assert main(["parity", "--file", str(f), "--root", str(tmp_path)]) == 1
    out = capsys.readouterr().out
    assert " 1 PASS" in out and " 2 FAIL" in out and out.strip().splitlines()[-1] == "1/2 green"
    assert main(["parity", "--file", str(f), "--root", str(tmp_path), "--row", "1"]) == 0
    assert capsys.readouterr().out.strip().splitlines()[-1] == "1/1 green"
    assert main(["parity", "--file", str(f), "--root", str(tmp_path), "--json"]) == 1
    assert json.loads(capsys.readouterr().out)["green"] == 1
    assert main(["parity", "--file", str(f), "--root", str(tmp_path), "--row", "99"]) == 2
