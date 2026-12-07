from datetime import datetime, timezone

from trustkit.evidence import EvidenceStore

NOW = datetime(2026, 12, 1, tzinfo=timezone.utc)


def test_add_and_verify(tmp_path):
    s = EvidenceStore(tmp_path)
    e1 = s.add_bytes(b"one", name="a.json", meta={"spec": "IAM-01.M1"}, now=NOW)
    e2 = s.add_bytes(b"two", name="b.json", meta={"spec": "IAM-01.M1"}, now=NOW)
    assert e1["id"] == "EV-000001" and e2["prev_hash"] == e1["entry_hash"]
    assert (tmp_path / "evidence" / e1["path"]).read_bytes() == b"one"
    assert s.verify() == []


def test_detects_file_tamper(tmp_path):
    s = EvidenceStore(tmp_path)
    e = s.add_bytes(b"one", name="a", meta={}, now=NOW)
    (tmp_path / "evidence" / e["path"]).write_bytes(b"changed")
    assert any("file hash mismatch" in p for p in s.verify())


def test_detects_manifest_edit(tmp_path):
    s = EvidenceStore(tmp_path)
    s.add_bytes(b"one", name="a", meta={"result": "fail"}, now=NOW)
    m = tmp_path / "evidence" / "manifest.jsonl"
    m.write_text(m.read_text(encoding="utf-8").replace('"fail"', '"pass"'), encoding="utf-8")
    assert any("entry modified" in p for p in s.verify())


def test_detects_deleted_entry(tmp_path):
    s = EvidenceStore(tmp_path)
    for n in "abc":
        s.add_bytes(n.encode(), name=n, meta={}, now=NOW)
    m = tmp_path / "evidence" / "manifest.jsonl"
    lines = m.read_text(encoding="utf-8").splitlines()
    m.write_text(lines[0] + "\n" + lines[2] + "\n", encoding="utf-8")
    assert any("chain broken" in p or "seq gap" in p for p in s.verify())
