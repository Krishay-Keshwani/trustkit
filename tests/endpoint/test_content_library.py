import re
from pathlib import Path

import pytest

from trustkit.content import (QUESTIONNAIRE_DIR, POLICY_DIR, TRAINING_DIR, Questionnaire, TrainingModule, check_references,
                              load_policies, load_questionnaires, load_training, parse_policy)

TRAINING = ["security-awareness", "phishing-and-social-engineering", "data-protection-dpdp-gdpr", "secure-coding-basics",
            "ai-acceptable-use", "incident-reporting", "remote-work-and-devices"]
POLICIES = ["information-security", "access-control", "acceptable-use", "asset-management", "business-continuity-dr",
            "change-management", "cryptography", "data-classification", "data-retention-disposal", "incident-response",
            "logging-monitoring", "authentication-passwords", "physical-security", "privacy-data-protection",
            "risk-management", "secure-development", "vendor-management", "vulnerability-management", "hr-security",
            "ai-acceptable-use"]


def test_training_modules_exist_and_parse():
    mods = load_training()
    assert sorted(mods) == sorted(TRAINING)
    for m in mods.values():
        assert m.pass_score == 80 and 6 <= len(m.questions) <= 10
        assert m.body_md.lstrip().startswith("# ")


def test_training_answer_positions_vary_and_scoring():
    mods = load_training()
    positions = {q.answer for m in mods.values() for q in m.questions}
    assert len(positions) >= 3                      # answers are not always the same index
    m = mods["security-awareness"]
    perfect = [q.answer for q in m.questions]
    assert m.score(perfect) == 100 and m.passed(perfect)
    wrong = [(q.answer + 1) % len(q.options) for q in m.questions]
    assert m.score(wrong) == 0 and not m.passed(wrong)
    with pytest.raises(ValueError):
        m.score([0])


def test_training_schema_rejects_bad_answer_index():
    m = load_training()["incident-reporting"].model_dump()
    m["questions"][0]["answer"] = 9
    with pytest.raises(ValueError):
        TrainingModule.model_validate(m)


def test_questionnaires_sizes_and_unique_ids():
    qs = load_questionnaires()
    assert sorted(qs) == ["vendor-ai", "vendor-privacy", "vendor-security-lite"]
    assert len(qs["vendor-security-lite"].all_questions()) >= 55
    assert 22 <= len(qs["vendor-ai"].all_questions()) <= 30
    assert 22 <= len(qs["vendor-privacy"].all_questions()) <= 30
    all_ids = [q.id for qn in qs.values() for q in qn.all_questions()]
    assert len(all_ids) == len(set(all_ids))


def test_questionnaire_schema_rules():
    base = {"id": "x", "title": "X", "sections": [{"title": "S", "questions": [
        {"id": "a", "text": "Is this a valid question?", "type": "choice", "options": ["a", "b"], "maps_to": ["IAM-01"]}]}]}
    Questionnaire.model_validate(base)
    bad = {**base, "sections": [{"title": "S", "questions": [{**base["sections"][0]["questions"][0], "options": None}]}]}
    with pytest.raises(ValueError):
        Questionnaire.model_validate(bad)
    bad2 = {**base, "sections": [{"title": "S", "questions": [{**base["sections"][0]["questions"][0], "type": "yesno"}]}]}
    with pytest.raises(ValueError):                     # options only for choice
        Questionnaire.model_validate(bad2)
    dup = {**base, "sections": [{"title": "S", "questions": base["sections"][0]["questions"] * 2}]}
    with pytest.raises(ValueError):
        Questionnaire.model_validate(dup)


def test_policies_parse_and_have_required_front_matter():
    pols = load_policies()
    assert len(pols) == 20
    assert sorted(p.path.stem for p in pols.values()) == sorted(POLICIES)
    for p in pols.values():
        assert p.meta.version == "0.1" and p.meta.review_cycle_months == 12
        assert p.meta.approved_at is None and p.meta.approved_by is None
        assert "{{COMPANY}}" in p.body and "## 3. Policy" in p.body
        assert 1 <= len(p.meta.evidence_for)
        assert p.placeholders() <= {"COMPANY", "SECURITY_OWNER", "INCIDENT_CONTACT", "PRIVACY_CONTACT", "AI_APPROVER",
                                    "CUSTOMER_DATA_DELETION_DAYS", "RISK_APPETITE_THRESHOLD", "PLACEHOLDERS"}


def test_policy_front_matter_rejects_garbage():
    with pytest.raises(ValueError):
        parse_policy("no front matter here" * 30)
    with pytest.raises(ValueError):
        parse_policy("---\nid: POLICY-1\ntitle: t\nversion: 0.1\nowner_role: r\nevidence_for: [POL-01.M1]\n---\n" + "x" * 400)
    with pytest.raises(ValueError):
        parse_policy("---\nid: POL-999\ntitle: t\nversion: 0.1\nowner_role: r\nevidence_for: [not-a-spec]\n---\n" + "x" * 400)


def test_all_references_exist_in_catalog(catalog):
    errors = check_references(catalog, load_questionnaires(), load_policies())
    assert errors == []


def test_cross_reference_check_detects_unknown_ids(catalog):
    qs = load_questionnaires()
    qs["vendor-ai"].sections[0].questions[0].maps_to = ["NOPE-01"]
    pols = load_policies()
    next(iter(pols.values())).meta.evidence_for = ["POL-01.M9"]
    errors = check_references(catalog, qs, pols)
    assert any("NOPE-01" in e for e in errors) and any("POL-01.M9" in e for e in errors)


def test_content_has_no_banned_claims_or_secrets():
    banned = re.compile(r"\b(we are|is|are) (soc 2|iso 27001)?\s*(compliant|certified)\b", re.I)
    secret = re.compile(r"(AKIA[0-9A-Z]{16}|BEGIN [A-Z ]*PRIVATE KEY|ghp_[A-Za-z0-9]{20,})")
    for d, pat in ((TRAINING_DIR, "*.yaml"), (QUESTIONNAIRE_DIR, "*.yaml"), (POLICY_DIR, "*.md")):
        for f in d.glob(pat):
            text = f.read_text(encoding="utf-8")
            assert not secret.search(text), f.name
            assert not banned.search(text), f.name
