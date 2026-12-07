"""Synthetic 20-question CAIQ-style sheet: citations on every answer, NEEDS HUMAN where unbacked, nothing invented."""
import csv

import pytest
from openpyxl import Workbook, load_workbook

from trustkit.answerbank import Bank, build_bank
from trustkit.questionnaire import col_index, fill_file, fill_rows, safe_text

# (id, question, expected outcome)
CAIQ = [
    ("IAM-12.1", "Are user access rights reviewed on a periodic basis?", "answered"),
    ("IAM-07.1", "Do you revoke access promptly when employees leave the company?", "answered"),
    ("HRS-09.1", "Is security awareness training provided to all personnel?", "answered"),
    ("HRS-02.1", "Do you perform background screening of new hires prior to employment?", "answered"),
    ("GRC-03.1", "Is there an approved information security policy communicated to staff?", "answered"),
    ("GRC-02.1", "Do you conduct formal risk assessments at least annually?", "answered"),
    ("TVM-01.1", "Are endpoints protected by anti-malware software?", "answered"),
    ("GRC-04.1", "Is the information security policy formally approved by management?", "answered"),
    ("IAM-10.1", "How often are access recertifications performed?", "answered"),
    ("DSP-04.1", "What is your retention period for customer data after contract termination?", "answered"),
    ("IAM-14.1", "Do you enforce multi-factor authentication for workforce access?", "needs_human"),
    ("SEF-02.1", "Do you have a documented incident response plan that is tested annually?", "needs_human"),
    ("STA-05.1", "Do you assess third-party vendors before onboarding?", "needs_human"),
    ("TVM-06.1", "Are vulnerabilities remediated within defined SLAs?", "needs_human"),
    ("CEK-03.1", "Is customer data encrypted at rest?", "needs_human"),
    ("DCS-01.1", "Do you operate a physical data center with biometric access controls?", "needs_human"),
    ("CEK-09.1", "Describe your quantum-safe cryptography roadmap.", "needs_human"),
    ("DSP-19.1", "Which geographic regions host customer data?", "needs_human"),
    ("CEK-12.1", "How do you manage secrets and API keys?", "needs_human"),
    ("AIS-04.1", "Do you provide an SLA with service credits for downtime?", "needs_human"),
]


@pytest.fixture
def bank(client):
    return Bank(build_bank(client))


def make_xlsx(path, rows=CAIQ):
    wb = Workbook()
    ws = wb.active
    ws.title = "CAIQ"
    ws.append(["Question ID", "Question", "Answer", "Notes"])
    for qid, q, _ in rows:
        ws.append([qid, q, None, "keep me"])
    wb.create_sheet("Other").append(["untouched"])
    wb.save(path)


def test_xlsx_fill_citations_and_needs_human(bank, tmp_path):
    src, out = tmp_path / "caiq.xlsx", tmp_path / "out.xlsx"
    make_xlsx(src)
    results = fill_file(src, out, bank, question_col="Question", answer_col="Answer", threshold=0.3)
    ws = load_workbook(out)["CAIQ"]
    header = [c.value for c in ws[1]]
    ai, ci, cit_i, ri = (header.index(h) for h in ("Answer", "Confidence", "Citations", "Review"))
    assert header[:4] == ["Question ID", "Question", "Answer", "Notes"]
    for row, (qid, q, expected) in zip(ws.iter_rows(min_row=2, values_only=True), CAIQ):
        ans, conf, cit = row[ai], row[ci], row[cit_i]
        assert row[3] == "keep me" and row[0] == qid
        if expected == "answered":
            assert not ans.startswith("NEEDS HUMAN"), (qid, ans)
            assert cit and 0.3 <= conf <= 1, (qid, cit, conf)
            assert row[ri] in (None, "")
        else:
            assert ans.startswith("NEEDS HUMAN"), (qid, ans)
            assert not cit and row[ri] == "NEEDS HUMAN"
    assert [r["outcome"] for r in results] == [e for _, _, e in CAIQ]
    assert load_workbook(out)["Other"]["A1"].value == "untouched"


def test_no_uncited_assertive_answers(bank, tmp_path):
    src, out = tmp_path / "caiq.xlsx", tmp_path / "out.xlsx"
    make_xlsx(src)
    fill_file(src, out, bank, question_col="B", answer_col="C", threshold=0.3)
    ws = load_workbook(out)["CAIQ"]
    statements = {e["statement"] for e in bank.entries}
    for row in ws.iter_rows(min_row=2, values_only=True):
        answer, citations = row[2], row[5]
        if not answer.startswith("NEEDS HUMAN"):
            assert citations, f"uncited assertion: {answer}"
            assert any(s in answer for s in statements), "answer text is not bank text (invented?)"


def test_unbacked_topics_never_leak_in_progress_text(bank, tmp_path):
    src, out = tmp_path / "c.csv", tmp_path / "o.csv"
    src.write_text("Q\nDo you have a documented incident response plan?\n", encoding="utf-8")
    fill_file(src, out, bank, question_col="Q", answer_col="Answer", threshold=0.3)
    row = list(csv.reader(out.open(encoding="utf-8")))[1]
    assert row[1].startswith("NEEDS HUMAN: ") and "INC-01" in row[1]
    assert "Intended statement" not in row[1]


def test_csv_roundtrip_and_new_answer_column(bank, tmp_path):
    src, out = tmp_path / "c.csv", tmp_path / "o.csv"
    with src.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["ID", "Question"])
        w.writerows([[i, q] for i, q, _ in CAIQ])
    results = fill_file(src, out, bank, question_col="Question", answer_col="Answer", threshold=0.3)
    rows = list(csv.reader(out.open(encoding="utf-8")))
    assert rows[0] == ["ID", "Question", "Answer", "Confidence", "Citations", "Review"]
    assert len(rows) == 21 and len(results) == 20
    answered = [r for r in rows[1:] if not r[2].startswith("NEEDS HUMAN")]
    assert len(answered) == 10 and all(r[4] for r in answered)


def test_existing_answers_are_kept_unless_overwrite(bank):
    grid = [["Q", "A"], ["Is security awareness training provided to all personnel?", "manual answer"]]
    g1, r1 = fill_rows(grid, bank, question_col="Q", answer_col="A", threshold=0.3)
    assert g1[1][1] == "manual answer" and r1[0]["outcome"] == "kept"
    g2, r2 = fill_rows(grid, bank, question_col="Q", answer_col="A", threshold=0.3, overwrite=True)
    assert g2[1][1] != "manual answer" and r2[0]["outcome"] == "answered"


def test_higher_threshold_turns_weak_matches_into_needs_human(bank):
    q = "Is security awareness training provided to all personnel?"
    _, low = fill_rows([["Q", "A"], [q, None]], bank, question_col="Q", answer_col="A", threshold=0.3)
    _, high = fill_rows([["Q", "A"], [q, None]], bank, question_col="Q", answer_col="A", threshold=0.99)
    assert low[0]["outcome"] == "answered" and high[0]["outcome"] == "needs_human"


def test_formula_injection_is_neutralised(tmp_path, bank):
    assert safe_text("=cmd|' /C calc'!A0") == "'=cmd|' /C calc'!A0"
    assert safe_text("plain") == "plain"


def test_column_resolution_errors_and_letters():
    assert col_index(["ID", "Question"], "question") == 1
    assert col_index(["ID", "Question"], "C") == 2
    with pytest.raises(ValueError, match="not found"):
        col_index(["ID", "Question"], "Nope")


def test_sheet_selection_and_bad_sheet(bank, tmp_path):
    src = tmp_path / "s.xlsx"
    make_xlsx(src)
    with pytest.raises(ValueError, match="sheet 'Missing' not found"):
        fill_file(src, tmp_path / "o.xlsx", bank, question_col="Question", answer_col="Answer", sheet="Missing", threshold=0.3)
    with pytest.raises(ValueError, match="must be written"):
        fill_file(src, tmp_path / "o.csv", bank, question_col="Question", answer_col="Answer", threshold=0.3)


def test_cli_fill_end_to_end(client, tmp_path, capsys):
    from trustkit.cli import main
    src, out = tmp_path / "caiq.xlsx", tmp_path / "out.xlsx"
    make_xlsx(src)
    rc = main(["--no-git", "questionnaire", "fill", "acme", str(src), "--question-col", "Question",
               "--answer-col", "Answer", "--sheet", "CAIQ", "--out", str(out)])
    assert rc == 0
    text = capsys.readouterr().out
    assert "20 questions: 10 answered with citations" in text and "10 NEEDS HUMAN" in text
