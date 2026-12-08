import hashlib
import hmac
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from trustkit.cli import main
from trustkit.datasets import latest_snapshots, read_snapshot
from trustkit.endpoint import DeviceRecord, decode_payload, merge_devices, parse_payload, validate_records

AGENTS = Path(__file__).resolve().parents[2] / "agents" / "endpoint"
GOOD = {"device_id": "a" * 64, "email": "Alice@Example.com", "os": "windows", "os_version": "10.0.26300",
        "encrypted": True, "screen_lock": None, "antimalware": True, "firewall": True, "auto_update": False,
        "last_seen": "2026-12-01T10:00:00Z"}


def test_valid_record_normalises():
    r = DeviceRecord.model_validate(GOOD)
    row = r.row()
    assert row["email"] == "alice@example.com" and row["source"] == "endpoint-agent"
    assert row["screen_lock"] is None                      # unknown stays null
    assert DeviceRecord.model_validate({**GOOD, "os": "MacOS"}).os == "macos"


@pytest.mark.parametrize("patch,needle", [
    ({"os": "plan9"}, "os"),
    ({"device_id": "short"}, "device_id"),
    ({"encrypted": "true"}, "encrypted"),                  # strings are not booleans
    ({"firewall": 1}, "firewall"),
    ({"last_seen": "yesterday"}, "last_seen"),
    ({"email": "not-an-email"}, "email"),
    ({"serial_number": "C02XXXX"}, "serial_number"),       # unknown field (raw serials never accepted)
])
def test_invalid_records_rejected(patch, needle):
    good, errors = validate_records([{**GOOD, **patch}], origin="f.json")
    assert not good and len(errors) == 1 and needle in errors[0]
    assert "C02XXXX" not in errors[0] and "alice" not in errors[0].lower()   # no values echoed


def test_non_object_and_missing_fields():
    good, errors = validate_records(["x", {"os": "linux"}])
    assert not good and len(errors) == 2


def test_parse_payload_shapes_and_utf16():
    assert parse_payload(json.dumps(GOOD)) == [GOOD]
    assert parse_payload(json.dumps([GOOD, GOOD])) == [GOOD, GOOD]
    assert parse_payload(json.dumps(GOOD) + "\n" + json.dumps(GOOD)) == [GOOD, GOOD]
    assert parse_payload("   ") == []
    # PowerShell `> file.json` writes UTF-16 LE with BOM
    assert parse_payload(decode_payload(json.dumps(GOOD).encode("utf-16"))) == [GOOD]
    assert parse_payload(decode_payload(b"\xef\xbb\xbf" + json.dumps(GOOD).encode())) == [GOOD]
    with pytest.raises(ValueError):
        parse_payload('{"a": 1}\nnot json')


def test_merge_latest_wins_and_keeps_others():
    old = [{"device_id": "d1" * 4, "last_seen": "2026-12-01T00:00:00Z", "encrypted": False, "person_id": "p1"},
           {"device_id": "d2" * 4, "last_seen": "2026-12-01T00:00:00Z", "encrypted": True}]
    new = [{"device_id": "d1" * 4, "last_seen": "2026-12-02T00:00:00Z", "encrypted": True},
           {"device_id": "d3" * 4, "last_seen": "2026-12-02T00:00:00Z", "encrypted": None},
           {"device_id": "d2" * 4, "last_seen": "2026-11-01T00:00:00Z", "encrypted": False}]   # stale report
    out = {r["device_id"]: r for r in merge_devices(old, new)}
    assert len(out) == 3
    assert out["d1" * 4]["encrypted"] is True and out["d1" * 4]["person_id"] == "p1"
    assert out["d2" * 4]["encrypted"] is True              # older incoming does not overwrite
    assert out["d3" * 4]["encrypted"] is None


def _setup(trust_home):
    assert main(["--no-git", "client", "init", "acme", "--name", "Acme", "--frameworks", "soc2-2017"]) == 0


def test_cli_ingest_merges_with_previous_snapshot(trust_home, capsys):
    _setup(trust_home)
    f1 = trust_home / "a.json"
    f1.write_text(json.dumps(GOOD), encoding="utf-8")
    f2 = trust_home / "b.json"
    f2.write_text(json.dumps([{**GOOD, "device_id": "b" * 64, "email": "bob@example.com", "os": "linux"}]),
                  encoding="utf-16")
    assert main(["--no-git", "endpoint", "ingest", "acme", str(f1), str(f2)]) == 0
    f3 = trust_home / "c.json"      # newer report for device a: now encrypted False
    f3.write_text(json.dumps({**GOOD, "encrypted": False, "last_seen": "2026-12-05T00:00:00Z"}), encoding="utf-8")
    assert main(["--no-git", "endpoint", "ingest", "acme", str(f3)]) == 0
    c = trust_home / "clients" / "acme"
    snap = [p for p in latest_snapshots(c, "devices") if p.parent.name == "endpoint-agent"][0]
    rows = {r["device_id"]: r for r in read_snapshot(snap)}
    assert len(rows) == 2
    assert rows["a" * 64]["encrypted"] is False and rows["a" * 64]["source"] == "endpoint-agent"
    text = snap.read_text(encoding="utf-8")
    assert "@" not in text and all(len(r["person_id"]) == 16 for r in rows.values())   # pseudonymised
    assert main(["--no-git", "evidence", "verify", "acme"]) == 0
    manifest = (c / "evidence" / "manifest.jsonl").read_text(encoding="utf-8")
    assert '"dataset":"devices"' in manifest


def test_cli_ingest_reports_invalid_and_exit_codes(trust_home, capsys):
    _setup(trust_home)
    bad = trust_home / "bad.json"
    bad.write_text(json.dumps([{**GOOD, "os": "beos"}]), encoding="utf-8")
    assert main(["--no-git", "endpoint", "ingest", "acme", str(bad)]) == 1
    assert "INVALID bad.json#1" in capsys.readouterr().out
    mixed = trust_home / "mixed.json"
    mixed.write_text(json.dumps([GOOD, {**GOOD, "device_id": "x"}]), encoding="utf-8")
    assert main(["--no-git", "endpoint", "ingest", "acme", str(mixed)]) == 1   # partial: valid one still written
    assert main(["--no-git", "endpoint", "ingest", "acme", str(trust_home / "missing.json")]) == 2


# ---------------------------------------------------------------- agent scripts (static; the OS calls are not unit-tested)
WRITE_CMDLETS = re.compile(r"\b(Set|New|Remove|Enable|Disable|Start|Stop|Restart|Add|Clear)-(?!Object\b)[A-Za-z]+")


def test_ps1_is_read_only_and_has_contract_fields():
    text = (AGENTS / "trust-endpoint.ps1").read_text(encoding="utf-8")
    code = re.sub(r"<#.*?#>", "", text, flags=re.S)
    allowed = {"New-Object"}
    offenders = {m.group(0) for m in WRITE_CMDLETS.finditer(code)} - allowed
    assert not offenders, offenders
    for field in ("device_id", "email", "os_version", "encrypted", "screen_lock", "antimalware", "firewall",
                  "auto_update", "last_seen", "X-Trust-Signature", "TRUST_INGEST_SECRET", "TRUST_ENDPOINT_EMAIL",
                  "/api/ingest/endpoint-agent/devices"):
        assert field in text
    assert "SerialNumber" not in text                      # raw serials are never collected


def test_sh_is_read_only_and_has_contract_fields():
    text = (AGENTS / "trust-endpoint.sh").read_text(encoding="utf-8")
    assert "\r" not in text
    for bad in ("fdesetup enable", "ufw enable", "defaults write", "systemctl start", "systemctl enable",
                "softwareupdate --schedule on", "rm -", "apt install", "sudo "):
        assert bad not in text
    for token in ("fdesetup status", "socketfilterfw", "--getglobalstate", "softwareupdate --schedule", "XProtect",
                  "lsblk", "ufw status", "gsettings", "unattended-upgrades", "dnf-automatic", "X-Trust-Signature",
                  "TRUST_INGEST_SECRET", "/api/ingest/endpoint-agent/devices"):
        assert token in text


def _bash_works() -> bool:
    try:
        return subprocess.run(["bash", "-c", "echo ok"], capture_output=True, text=True, timeout=20).stdout.strip() == "ok"
    except (OSError, subprocess.SubprocessError):
        return False


@pytest.mark.skipif(not _bash_works(), reason="a working bash is not available")
def test_sh_syntax():
    r = subprocess.run(["bash", "-n", str(AGENTS / "trust-endpoint.sh")], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_signature_scheme_matches_portal_contract():
    # Agents sign the raw body (a JSON list) with HMAC-SHA256 and send "sha256=<hex>".
    body = json.dumps([GOOD], separators=(",", ":")).encode()
    sig = hmac.new(b"unit-test-secret", body, hashlib.sha256).hexdigest()
    if shutil.which("openssl"):
        out = subprocess.run(["openssl", "dgst", "-sha256", "-hmac", "unit-test-secret"], input=body,
                             capture_output=True).stdout.decode()
        assert out.strip().split("= ")[-1] == sig
    assert re.fullmatch(r"[0-9a-f]{64}", sig)


@pytest.mark.skipif(shutil.which("powershell") is None, reason="Windows PowerShell not available")
def test_ps1_output_matches_contract():
    r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                        str(AGENTS / "trust-endpoint.ps1"), "-Email", "test@example.com"],
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr
    rec = DeviceRecord.model_validate(json.loads(r.stdout))
    assert rec.os == "windows" and rec.email == "test@example.com"
    assert re.fullmatch(r"[0-9a-f]{64}", rec.device_id)
