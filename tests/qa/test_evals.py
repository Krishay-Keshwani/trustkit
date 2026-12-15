import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from trustkit.catalog import Catalog
from trustkit.evals import SUFFIX, derive, extract_ids, known_ids, load_golden, main, run_live, score

ROOT = Path(__file__).resolve().parents[2]
GOLDEN = ROOT / "evals" / "golden.yaml"


@pytest.fixture(scope="module")
def cat():
    return Catalog()


@pytest.fixture(scope="module")
def golden():
    return load_golden(GOLDEN)


def perfect(golden):
    return {q["id"]: "IDs: " + ", ".join(q["expected"]) for q in golden}


def test_golden_has_25_questions_and_known_examples(golden):
    assert len(golden) == 25
    by_q = {q["question"]: q["expected"] for q in golden}
    assert by_q["Which control evidences ISO/IEC 27001:2022 Annex A control A.8.15 (framework id iso27001-2022)?"][0] == "LOG-01"
    assert by_q["Which SOC 2 criteria does CHG-01 map to (framework id soc2-2017)?"] == ["CC8.1"]


def test_golden_expected_ids_exist_and_are_still_derivable(golden, cat):
    ids = {i.upper() for i in known_ids(cat)}
    for q in golden:
        assert {e.upper() for e in q["expected"]} <= ids, q["id"]
        assert set(q["expected"]) <= set(derive(cat, q["kind"], q["args"])), q["id"]     # catalog may only have grown


def test_questions_do_not_leak_their_answers(golden):
    for q in golden:
        assert not any(e in q["question"] for e in q["expected"]), q["id"]


def test_perfect_answers_pass(golden, cat):
    r = score(golden, perfect(golden), cat)
    assert r["verdict"] == "PASS" and r["recall"] == 1.0 and r["hallucinated"] == []


def test_recall_threshold_is_085(golden, cat):
    answers = perfect(golden)
    for q in golden[:3]:                                 # 3 of 25 wrong -> single-ID questions give recall 0.88
        answers[q["id"]] = "I am not sure"
    r = score(golden, answers, cat)
    assert 0.85 <= r["recall"] < 1 and r["verdict"] == "PASS"
    for q in golden[:6]:                                 # 6 of 25 wrong -> 0.76
        answers[q["id"]] = ""
    r = score(golden, answers, cat)
    assert r["recall"] < 0.85 and r["verdict"] == "FAIL"
    assert score(golden, {}, cat)["verdict"] == "FAIL"


def test_one_hallucinated_id_fails_even_with_full_recall(golden, cat):
    answers = perfect(golden)
    answers["Q01"] += ", LOG-99"
    r = score(golden, answers, cat)
    assert r["recall"] == 1.0 and r["hallucinated"] == ["LOG-99"] and r["verdict"] == "FAIL"
    assert r["hallucinated_in"] == ["Q01:LOG-99"]
    answers["Q01"] = "LOG-01, A.8.99"
    assert score(golden, answers, cat)["hallucinated"] == ["A.8.99"]
    answers["Q01"] = "LOG-01, CC99.9"
    assert score(golden, answers, cat)["hallucinated"] == ["CC99.9"]
    answers["Q01"] = "LOG-01, LOG-01.A7"
    assert score(golden, answers, cat)["hallucinated"] == ["LOG-01.A7"]


def test_extraction_rules(cat):
    found, bad = extract_ids("Use LOG-01 (A.8.15), cc8.1 and CC7.2.\nAlso AES-256, TLS 1.2, ISO 27001:2022, v2.3.4 and 5.2.", cat)
    assert found == ["LOG-01", "A.8.15", "CC8.1", "CC7.2", "5.2"]
    assert bad == []                                       # crypto/version strings are not catalog-shaped IDs
    assert extract_ids("A.8.15.", cat)[0] == ["A.8.15"]    # sentence-final period
    assert extract_ids("xLOG-01", cat) == ([], [])         # no partial matches inside words
    assert extract_ids("IAM-01.A1 and IAM-01.M1", cat)[0] == ["IAM-01.A1", "IAM-01.M1"]


def test_live_run_uses_grc_profile_and_suffix_and_never_raises_on_timeout(golden, cat):
    calls = []

    def fake(argv, **kw):
        calls.append((argv, kw))
        if len(calls) == 2:
            raise subprocess.TimeoutExpired(argv, kw["timeout"])
        q = golden[len(calls) - 1]
        return SimpleNamespace(returncode=0, stdout=", ".join(q["expected"]))

    answers = run_live(golden[:3], timeout=7, run=fake)
    argv, kw = calls[0]
    assert argv[1:5] == ["-p", "grc", "chat", "-q"] and argv[5] == golden[0]["question"] + SUFFIX
    assert kw["timeout"] == 7
    assert answers["Q02"] == ""                              # timeout = miss
    assert score(golden[:3], answers, cat)["recall"] < 1


def test_live_run_is_quiet_and_strips_colour_codes(golden, cat):
    seen = []

    def fake(argv, **kw):
        seen.append(argv)
        return SimpleNamespace(returncode=0, stdout="\x1b[38;2;255;248;220m" + golden[0]["expected"][0] + "\x1b[0m\n")

    answers = run_live(golden[:1], run=fake)
    assert "-Q" in seen[0]
    assert answers["Q01"].strip() == golden[0]["expected"][0]
    assert score(golden[:1], answers, cat)["recall"] == 1


def test_cli_dry_run_with_recorded_answers_file(golden, tmp_path, capsys):
    f = tmp_path / "answers.json"
    f.write_text(json.dumps(perfect(golden)), encoding="utf-8")
    assert main(["--dry-run", "--answers", str(f)]) == 0
    out = capsys.readouterr().out.strip().splitlines()
    assert out[-1].startswith("PASS recall=1.00") and out[-1].endswith("questions=25")
    bad = dict(perfect(golden), Q02="CRY-77")
    f.write_text(json.dumps(bad), encoding="utf-8")
    assert main(["--dry-run", "--answers", str(f)]) == 1
    assert capsys.readouterr().out.strip().splitlines()[-1].startswith("FAIL")
    assert main(["--dry-run"]) == 2
    assert main(["--dry-run", "--answers", str(tmp_path / "missing.json")]) == 2


def test_cli_live_mode_with_mock_records_answers(golden, tmp_path, capsys):
    byq = {q["question"] + SUFFIX: q["expected"] for q in golden}

    def fake(argv, **kw):
        return SimpleNamespace(returncode=0, stdout=", ".join(byq[argv[5]]))

    rec = tmp_path / "rec" / "latest.json"
    assert main(["--record", str(rec), "--timeout", "5"], run=fake) == 0
    assert json.loads(rec.read_text(encoding="utf-8")) == {q["id"]: ", ".join(q["expected"]) for q in golden}
    assert main(["--dry-run", "--answers", str(rec)]) == 0
    assert capsys.readouterr().out.strip().splitlines()[-1].startswith("PASS")


def test_script_is_runnable_and_json_flag(golden, tmp_path):
    f = tmp_path / "a.json"
    f.write_text(json.dumps(perfect(golden)), encoding="utf-8")
    p = subprocess.run([sys.executable, str(ROOT / "tools" / "run_evals.py"), "--dry-run", "--answers", str(f), "--json"],
                       cwd=ROOT, capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout)["verdict"] == "PASS"


def test_any_of_questions_accept_one_valid_control_and_all_of_questions_need_every_id(golden, cat):
    anyq = [q for q in golden if q.get("match") == "any"]
    assert len(anyq) >= 5 and all(q["kind"] == "controls_for_req" for q in anyq)
    multi = next(q for q in anyq if len(q["expected"]) > 1)
    answers = perfect(golden)
    answers[multi["id"]] = multi["expected"][-1]                  # one of several valid controls: still full credit
    r = score(golden, answers, cat)
    assert r["recall"] == 1.0 and r["verdict"] == "PASS"
    allq = next(q for q in golden if q.get("match", "all") == "all" and len(q["expected"]) > 1)
    answers[allq["id"]] = allq["expected"][0]                     # exact-set question: partial answer is partial credit
    assert score(golden, answers, cat)["recall"] < 1.0
