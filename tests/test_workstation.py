import json
import sqlite3
import subprocess
import tarfile
from datetime import datetime, timezone
from pathlib import Path

import pytest

from trustkit.cli import main
from trustkit.workstation import (SensitiveContent, backup, check_destination, check_recipient, find_sensitive,
                                  skills_manifest, snapshot)

RECIPIENT = "age1" + "q" * 58     # syntactically valid public key; tests never call real age


@pytest.fixture(autouse=True)
def git_identity(monkeypatch):
    for k, v in {"GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "test@example.com",
                 "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "test@example.com"}.items():
        monkeypatch.setenv(k, v)


def fake_home(tmp_path: Path, soul: str = "# GRC analyst\nUse `trust status <slug>`.\n") -> Path:
    home = tmp_path / "hermes"
    g = home / "profiles" / "grc"
    (g / "skills" / "compliance" / "grc-gap").mkdir(parents=True)
    (g / "skills" / "compliance" / "grc-gap" / "SKILL.md").write_text("---\nname: grc-gap\n---\nGap analysis.\n")
    (g / "scripts").mkdir()
    (g / "scripts" / "trust-monitor.sh").write_text("#!/bin/sh\ntrust monitor \"$slug\"\n")
    (g / "SOUL.md").write_text(soul, encoding="utf-8")
    (g / "profile.yaml").write_text("description: test\n")
    (g / "sessions").mkdir()
    (g / "sessions" / "s1.jsonl").write_text('{"text": "client Acme Ltd, cfo@acme-real.com"}\n')
    (g / "memories").mkdir()
    (g / "memories" / "MEMORY.md").write_text("Acme's auditor is ...\n")
    (g / "state.db").write_bytes(b"x")
    (g / ".env").write_text("ANTHROPIC_API_KEY=«redacted:sk-…»\n")
    (g / "cron").mkdir()
    (g / "cron" / "jobs.json").write_text(json.dumps({"jobs": [{"id": "1", "name": "grc-monitor", "script": "trust-monitor.sh",
                                                               "schedule": {"expr": "0 6 * * *"}, "last_error": "x",
                                                               "origin": {"chat_id": "12345"}}]}))
    (home / "skills" / ".hub").mkdir(parents=True)
    (home / "skills" / ".hub" / "lock.json").write_text(json.dumps({"version": 1, "installed": {
        "brainstorming": {"identifier": "skills-sh/obra/superpowers/brainstorming", "install_path": "superpowers/brainstorming",
                          "scan_verdict": "safe", "metadata": {"source_url": "https://github.com/obra/superpowers/tree/abc",
                                                               "source_revision": "abc"}}}}))
    (home / "skills" / "superpowers" / "brainstorming").mkdir(parents=True)
    (home / "skills" / "superpowers" / "brainstorming" / "SKILL.md").write_text("x")
    (home / "skills" / "design" / "ui-styling").mkdir(parents=True)
    (home / "skills" / "design" / "ui-styling" / "SKILL.md").write_text("x")
    (home / "skills" / "productivity" / "work-log").mkdir(parents=True)
    (home / "skills" / "productivity" / "work-log" / "SKILL.md").write_text("own skill")
    (home / "skills" / "apple" / "apple-notes").mkdir(parents=True)
    (home / "skills" / "apple" / "apple-notes" / "SKILL.md").write_text("x")
    (home / "skills" / ".bundled_manifest").write_text("apple-notes:abc123\n")
    (home / "profiles" / ".deleted" / "old").mkdir(parents=True)
    (home / "skill-exceptions.md").write_text(
        "| Date | Skill | Source (pinned) | Why | Approved by | Notes |\n|---|---|---|---|---|---|\n"
        "| 2026-12-15 | design/ui-styling | github.com/x/y @ 8b1c526 | Blocked by scan | Agentyo admin | ok |\n")
    return home


# ------------------------------------------------------------------ guards
def test_find_sensitive():
    assert find_sensitive("contact cfo@acme-real.com") == ["email address"]
    assert find_sensitive("user@example.com and x@foo.invalid") == []
    assert "secret-like assignment" in find_sensitive("api_key = abcdefghijklmnop1234")
    assert "private key" in find_sensitive("-----BEGIN OPENSSH PRIVATE KEY-----")
    assert find_sensitive("Use `trust status <slug>`; TRUST_HOME is a path.") == []


def test_destination_refuses_git_tree_and_cloud_folders(tmp_path, monkeypatch):
    monkeypatch.delenv("OneDrive", raising=False)
    ok = tmp_path / "usb" / "TrustKit-Backups"
    ok.mkdir(parents=True)
    assert check_destination(ok) == []
    repo = tmp_path / "repo"
    (repo / "sub").mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    assert any("git work tree" in p for p in check_destination(repo / "sub"))
    gd = tmp_path / "My Drive" / "backups"
    gd.mkdir(parents=True)
    assert any("cloud-synced" in p for p in check_destination(gd))
    od = tmp_path / "od"
    od.mkdir()
    monkeypatch.setenv("OneDrive", str(od))
    assert any("OneDrive" in p for p in check_destination(od))
    assert any("does not exist" in p for p in check_destination(tmp_path / "missing"))


def test_recipient_must_be_public_key():
    check_recipient(RECIPIENT)
    check_recipient("age1pq1" + "q" * 1900)          # age >= 1.4 hybrid post-quantum recipient
    for bad in ("", "AGE-SECRET-KEY-1QQQ", "age1short", "age1" + "b" * 58, "age1pq1"):
        with pytest.raises(ValueError):
            check_recipient(bad)


# ------------------------------------------------------------------ snapshot
def test_snapshot_copies_only_reproducible_parts(tmp_path):
    home, repo = fake_home(tmp_path), tmp_path / "repo"
    r = snapshot(home, repo)
    out = repo / "hermes" / "grc"
    assert set(r["files"]) == {"SOUL.md", "profile.yaml", "skills/compliance/grc-gap/SKILL.md",
                               "scripts/trust-monitor.sh", "cron-jobs.json"}
    assert not any((out / x).exists() for x in ("sessions", "memories", "state.db", ".env"))
    jobs = json.loads((out / "cron-jobs.json").read_text())
    assert jobs == [{"name": "grc-monitor", "schedule": {"expr": "0 6 * * *"}, "script": "trust-monitor.sh"}]
    man = json.loads((repo / "hermes" / "skills-manifest.json").read_text())
    hub = man["profiles"]["default"]["hub"]
    assert hub[0]["identifier"] == "skills-sh/obra/superpowers/brainstorming" and hub[0]["source_revision"] == "abc"
    assert man["profiles"]["default"]["other_local"] == ["design/ui-styling", "productivity/work-log"]  # bundled excluded
    assert r["default_skills"] == ["productivity/work-log"]                        # manual copy ui-styling not copied
    assert (repo / "hermes" / "default" / "skills" / "productivity" / "work-log" / "SKILL.md").read_text() == "own skill"
    assert not (repo / "hermes" / "default" / "skills" / "design").exists()
    assert man["profiles"]["default"]["bundled_with_hermes"] == 1
    assert man["manual_copies"][0]["skill"] == "design/ui-styling" and "8b1c526" in man["manual_copies"][0]["source"]


def test_snapshot_refuses_when_profile_config_holds_client_data(tmp_path):
    home, repo = fake_home(tmp_path, soul="Client contact: cfo@acme-real.com\n"), tmp_path / "repo"
    (repo / "hermes" / "grc").mkdir(parents=True)
    (repo / "hermes" / "grc" / "keep.txt").write_text("previous snapshot")
    with pytest.raises(SensitiveContent, match="SOUL.md: email address"):
        snapshot(home, repo)
    assert (repo / "hermes" / "grc" / "keep.txt").exists()          # previous snapshot untouched


def test_skills_manifest_lists_profiles(tmp_path):
    man = skills_manifest(fake_home(tmp_path))
    assert set(man["profiles"]) == {"default", "grc"}


# ------------------------------------------------------------------ backup
def _client(trust_home: Path, slug: str) -> tuple[Path, sqlite3.Connection]:
    assert main(["client", "init", slug, "--name", slug.title(), "--frameworks", "soc2-2017"]) == 0
    d = trust_home / "clients" / slug
    (d / "portal").mkdir(exist_ok=True)
    con = sqlite3.connect(d / "portal" / "app.db")
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("CREATE TABLE t(x)")
    con.execute("INSERT INTO t VALUES (42)")
    con.commit()                     # left open: data may still sit in the WAL file
    (d / "datasets").mkdir(exist_ok=True)
    (d / "datasets" / ".salt").write_text("s")
    return d, con


def test_backup_archives_clients_and_profile_encrypted_only(trust_home, tmp_path):
    d, con = _client(trust_home, "acme")
    legacy = trust_home / "clients" / "old-format"            # no program.yaml, no git: still client data
    (legacy / "evidence").mkdir(parents=True)
    (legacy / "evidence" / "note.md").write_text("legacy evidence")
    home = fake_home(tmp_path)
    dest = tmp_path / "usb"
    dest.mkdir()
    seen = {}

    def exporter(profile, out):
        out.write_bytes(b"profile-archive")

    def encryptor(age_bin, recipient, src, dst):
        seen["recipient"] = recipient
        with tarfile.open(src) as tf:
            seen["names"] = tf.getnames()
            tf.extractall(tmp_path / "check", filter="data")
        dst.write_bytes(b"age-encrypted:" + src.read_bytes()[:16])

    r = backup(dest, RECIPIENT, trust_home=trust_home, home=home, exporter=exporter, encryptor=encryptor,
               now=datetime(2026, 12, 15, 8, 0, tzinfo=timezone.utc))
    con.close()
    assert r["archive"].endswith("trustkit-workstation-20261215T080000Z.tar.age") and r["clients"] == ["acme", "old-format"]
    assert [p.name for p in dest.iterdir()] == ["trustkit-workstation-20261215T080000Z.tar.age"]   # nothing plain
    root = tmp_path / "check" / "trustkit-workstation-20261215T080000Z"
    assert (root / "clients" / "acme" / ".git").is_dir()
    assert (root / "clients" / "acme" / "datasets" / ".salt").read_text() == "s"
    assert (root / "clients" / "old-format" / "evidence" / "note.md").read_text() == "legacy evidence"
    copy = sqlite3.connect(root / "clients" / "acme" / "portal" / "app.db")
    assert copy.execute("SELECT x FROM t").fetchone() == (42,)          # WAL content captured
    copy.close()
    assert not list(root.rglob("*-wal"))
    assert (root / "hermes" / "grc-profile.tar.gz").read_bytes() == b"profile-archive"
    man = json.loads((root / "MANIFEST.json").read_text())
    assert man["clients"] == ["acme", "old-format"] and "hermes/skills-manifest.json" in man["sha256"]


def test_backup_refuses_bad_destination_before_reading_anything(trust_home, tmp_path):
    home = fake_home(tmp_path)
    gd = tmp_path / "My Drive"
    gd.mkdir()
    calls = []
    with pytest.raises(ValueError, match="cloud-synced"):
        backup(gd, RECIPIENT, trust_home=trust_home, home=home, exporter=lambda *a: calls.append(a),
               encryptor=lambda *a: calls.append(a))
    with pytest.raises(ValueError, match="PUBLIC key"):
        backup(tmp_path, "AGE-SECRET-KEY-1ABC", trust_home=trust_home, home=home,
               exporter=lambda *a: calls.append(a), encryptor=lambda *a: calls.append(a))
    assert calls == [] and list(gd.iterdir()) == []


def test_cli_check_dest(tmp_path, capsys, monkeypatch):
    monkeypatch.delenv("OneDrive", raising=False)
    assert main(["workstation", "check-dest", str(tmp_path)]) == 0
    gd = tmp_path / "Google Drive"
    gd.mkdir()
    assert main(["workstation", "check-dest", str(gd)]) == 1
    assert "cloud-synced" in capsys.readouterr().out

def test_find_age_falls_back_to_winget_package_folder(tmp_path, monkeypatch):
    from trustkit.commands.workstation import find_age
    monkeypatch.setattr("shutil.which", lambda name: None)
    exe = tmp_path / "Microsoft" / "WinGet" / "Packages" / "FiloSottile.age_Microsoft.Winget.Source_x" / "age" / "age.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"")
    assert find_age({"LOCALAPPDATA": str(tmp_path)}) == str(exe)
    assert find_age({"LOCALAPPDATA": str(tmp_path), "TRUST_AGE_BIN": "C:/x/age.exe"}) == "C:/x/age.exe"
    assert find_age({}) == "age"
