import json

from trustkit.answerbank import Bank, approved_policies, build_bank, load_bank, write_bank
from trustkit.commands._util import ctx

from qa_fixtures import PASSING


def by_id(entries):
    return {e["id"]: e for e in entries}


def test_bank_has_control_entries_with_status_and_evidence(client):
    entries = by_id(build_bank(client))
    for cid in PASSING:
        e = entries[f"AB-CTL-{cid}"]
        assert e["status"] == "pass" and e["assertive"] is True
        assert e["source"] == "control" and e["controls"] == [cid]
        assert e["evidence_ids"] and all(x.startswith("EV-") for x in e["evidence_ids"])
        assert cid in e["citation"] and e["evidence_ids"][0] in e["citation"]
        assert e["statement"] == client.catalog.controls[cid].statement      # catalog text only


def test_non_pass_controls_are_flagged_in_progress_not_asserted(client):
    e = by_id(build_bank(client))["AB-CTL-INC-01"]
    assert e["status"] == "no-evidence" and e["assertive"] is False
    assert e["statement"].startswith("IN PROGRESS, not asserted")
    assert e["evidence_ids"] == []


def test_failing_control_is_flagged(client):
    # a failing manual spec cannot exist, so make VEN-01 stale: evidence far in the past
    from datetime import datetime, timezone
    client.store.add_bytes(b"x", name="v.txt", now=datetime(2020, 1, 1, tzinfo=timezone.utc),
                           meta={"source": "manual", "spec": "VEN-01.M1"})
    e = by_id(build_bank(ctx("acme")))["AB-CTL-VEN-01"]
    assert e["status"] == "stale" and e["assertive"] is False


def test_only_approved_policies_enter_the_bank(client):
    assert [p["id"] for p in approved_policies(client.dir)] == ["POL-RET"]
    pol = [e for e in build_bank(client) if e["source"] == "policy"]
    assert pol and all(e["policy_ids"] == ["POL-RET"] and e["status"] == "approved" for e in pol)
    assert "POL-RET" in pol[0]["citation"]
    assert not any("rotated every 90 days" in e["statement"] or "POL-SEC" in e["citation"] for e in build_bank(client))     # draft policy excluded


def test_excluded_controls_are_not_in_bank(client):
    import yaml
    f = client.dir / "program.yaml"
    prog = yaml.safe_load(f.read_text(encoding="utf-8"))
    prog["exclusions"] = [{"control": "HR-02", "reason": "No employees; contractors screened by EOR"}]
    f.write_text(yaml.safe_dump(prog), encoding="utf-8")
    assert "AB-CTL-HR-02" not in by_id(build_bank(ctx("acme")))


def test_write_and_load_roundtrip(client):
    path, entries = write_bank(client)
    assert path == client.dir / "kb" / "answer-bank.json"
    assert load_bank(client.dir) == entries
    assert json.loads(path.read_text(encoding="utf-8"))["client"] == "acme"


def test_cli_answers_build(client, capsys):
    from trustkit.cli import main
    assert main(["--no-git", "answers", "build", "acme"]) == 0
    out = capsys.readouterr().out
    assert "entries" in out and (client.dir / "kb" / "answer-bank.json").exists()


def test_answer_backed_question_cites_control_and_evidence(client):
    r = Bank(build_bank(client)).answer("Do you review user access rights periodically?")
    assert r["outcome"] == "answered" and "IAM-02" in r["citations"]["controls"]
    assert r["citations"]["evidence_ids"]
    assert 0.3 <= r["confidence"] <= 1


def test_answer_from_approved_policy_cites_policy(client):
    r = Bank(build_bank(client)).answer("How long do you retain customer data after contract termination?")
    assert r["outcome"] == "answered" and r["citations"]["policy_ids"] == ["POL-RET"]
    assert "90 days" in r["answer"]


def test_non_pass_topic_needs_human_with_lead(client):
    r = Bank(build_bank(client)).answer("Do you have a documented incident response plan?")
    assert r["outcome"] == "needs_human"
    assert r["answer"].startswith("NEEDS HUMAN") and "INC-01" in r["answer"]
    assert r["citations"] == {"controls": [], "evidence_ids": [], "policy_ids": [], "sources": []}


def test_unknown_topic_needs_human_without_inventing(client):
    r = Bank(build_bank(client)).answer("Which cloud regions host customer data?")
    assert r["outcome"] == "needs_human" and r["answer"].startswith("NEEDS HUMAN")
