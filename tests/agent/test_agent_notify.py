"""Owner digests, outbox and SMTP delivery (fake SMTP; no addresses in output)."""
import smtplib
from datetime import date, datetime, timezone

import pytest
import yaml

from trustkit import notifications, outbox
from trustkit.cli import main
from trustkit.client import client_dir
from trustkit.commands._util import ctx

ALICE, BOB = "alice@example.com", "bob@example.com"
STATUS = {"controls": {
    "IAM-01": {"status": "fail", "specs": {"IAM-01.A1": {"status": "fail"}, "IAM-01.M1": {"status": "pass"}}},
    "LOG-01": {"status": "stale", "specs": {"LOG-01.A1": {"status": "stale"}}},
    "IAM-03": {"status": "no-evidence", "specs": {"IAM-03.M1": {"status": "no-evidence"}}},
    "BCK-01": {"status": "pass", "specs": {"BCK-01.A1": {"status": "pass"}}},
    "GOV-01": {"status": "excluded", "specs": {}},
}}


def policy(d, name, owner, approved):
    fm = f"---\nid: {name}\ntitle: {name}\nowner_role: {owner}\n" + (f"approved_at: {approved}\n" if approved else "") + "---\nbody\n"
    (d / "policies" / f"{name}.md").write_text(fm, encoding="utf-8")


@pytest.fixture
def client(trust_home):
    main(["--no-git", "client", "init", "acme", "--name", "Acme", "--frameworks", "soc2-2017"])
    d = client_dir("acme")
    (d / "owners.yaml").write_text(yaml.safe_dump({"Head of Engineering": [ALICE, BOB], "People Lead": [BOB]}), encoding="utf-8")
    return d


class FakeSMTP:
    instances = []

    def __init__(self, host, port):
        self.host, self.port, self.sent, self.logged_in, self.closed = host, port, [], None, False
        self.fail_for = set()
        FakeSMTP.instances.append(self)

    def login(self, user, pw):
        self.logged_in = (user, pw)

    def send_message(self, msg, from_addr=None, to_addrs=None):
        if any(a in self.fail_for for a in to_addrs):
            raise smtplib.SMTPRecipientsRefused({})
        self.sent.append((from_addr, list(to_addrs), msg["Subject"], msg.get_content()))

    def quit(self):
        self.closed = True


@pytest.fixture(autouse=True)
def _reset():
    FakeSMTP.instances.clear()


def test_digests_group_by_owner_role(client):
    policy(client, "info-sec", "People Lead", None)
    policy(client, "access", "Head of Engineering", "2024-01-01")
    policy(client, "ok", "Head of Engineering", "2026-06-01")
    c = ctx("acme")
    ds = {d.role: d for d in notifications.build_digests(c, STATUS, date(2026, 12, 8))}
    eng, people = ds["Head of Engineering"], ds["People Lead"]
    assert eng.controls == 2 and "IAM-01" in eng.body and "LOG-01" in eng.body and "IAM-01.A1 fail" in eng.body
    assert eng.body.index("FAIL") < eng.body.index("STALE")                       # worst first
    assert "BCK-01" not in eng.body and "GOV-01" not in eng.body and "IAM-03" not in eng.body
    assert eng.policies == 1 and "OVERDUE" in eng.body and "access" in eng.body and "ok" not in eng.body.split("Policies due")[1].split("Next:")[0]
    assert people.controls == 1 and "IAM-03" in people.body and "UNAPPROVED" in people.body
    assert "not an audit opinion" in eng.body and "compliant" not in eng.body.lower()


def test_no_attention_no_digest(client):
    assert notifications.build_digests(ctx("acme"), {"controls": {}}, date(2026, 12, 8)) == []


def test_digest_command_writes_eml_without_printing_addresses(client, capsys):
    assert main(["--no-git", "notify", "digest", "acme"]) == 0
    out = capsys.readouterr().out
    files = outbox.list_outbox(client)
    assert files and f"{len(files)} digest(s) written" in out
    assert ALICE not in out and BOB not in out
    msgs = [outbox.read_message(f) for f in files]
    assert all(m["X-Trust-Kind"] == "digest" for m in msgs)
    eng = [m for m in msgs if m["X-Owner-Role"] == "Head of Engineering"]
    assert eng and ALICE in eng[0]["To"] and BOB in eng[0]["To"]


def test_owners_and_outbox_not_committed_to_git(trust_home):
    import subprocess
    main(["--no-git", "client", "init", "gitc", "--name", "GitC", "--frameworks", "soc2-2017"])
    d = client_dir("gitc")
    subprocess.run(["git", "init", "-q", str(d)], check=True)
    (d / "owners.yaml").write_text(yaml.safe_dump({"Head of Engineering": [ALICE]}), encoding="utf-8")
    assert main(["--no-git", "notify", "digest", "gitc"]) == 0
    subprocess.run(["git", "-C", str(d), "add", "-A"], check=True, capture_output=True)
    tracked = subprocess.run(["git", "-C", str(d), "ls-files"], capture_output=True, text=True).stdout
    assert outbox.list_outbox(d) and "owners.yaml" not in tracked and "outbox/" not in tracked


def test_send_is_dry_run_by_default(client, capsys, monkeypatch):
    outbox.write_message(client, "Head of Engineering", "S", "B", kind="alert")
    outbox.write_message(client, "Unknown Role", "S2", "B2", kind="alert")
    monkeypatch.setattr(smtplib, "SMTP", lambda *a, **k: pytest.fail("must not connect in dry run"))
    assert main(["notify", "send", "acme"]) == 0
    out = capsys.readouterr().out
    assert "dry run: 2 message(s) in outbox, 2 recipient(s), 1 without recipients" in out
    assert ALICE not in out
    assert len(outbox.list_outbox(client)) == 2


def test_send_delivers_with_env_named_settings(client, monkeypatch):
    (client / "notify.yaml").write_text(yaml.safe_dump({
        "host_env": "ACME_SMTP_HOST", "port": 587, "user_env": "ACME_SMTP_USER",
        "password_env": "ACME_SMTP_PASS", "from": "grc@agentyo.example"}), encoding="utf-8")
    outbox.write_message(client, "Head of Engineering", "S1", "B1", kind="alert")
    outbox.write_message(client, "People Lead", "S2", "B2", kind="alert")
    outbox.write_message(client, "Nobody", "S3", "B3", kind="alert")
    env = {"ACME_SMTP_HOST": "smtp.example.test", "ACME_SMTP_USER": "u", "ACME_SMTP_PASS": "p"}
    r = notifications.send_outbox(ctx("acme"), send=True, env=env, smtp_factory=FakeSMTP)
    smtp = FakeSMTP.instances[0]
    assert (smtp.host, smtp.port, smtp.logged_in, smtp.closed) == ("smtp.example.test", 587, ("u", "p"), True)
    assert (r.sent, r.skipped_no_recipient, r.failed, r.recipients) == (2, 1, 0, 2)
    assert {s[2] for s in smtp.sent} == {"S1", "S2"} and all(s[0] == "grc@agentyo.example" for s in smtp.sent)
    assert sorted(smtp.sent[0][1] + smtp.sent[1][1]) == sorted([ALICE, BOB, BOB])
    assert len(outbox.list_outbox(client)) == 1                                  # unsent stays
    assert len(list((client / "outbox" / "sent").glob("*.eml"))) == 2
    r2 = notifications.send_outbox(ctx("acme"), send=True, env=env, smtp_factory=FakeSMTP)
    assert r2.sent == 0                                                           # sent mail is not resent


def test_send_failure_counted_and_kept(client):
    (client / "notify.yaml").write_text(yaml.safe_dump({"host_env": "H", "from": "g@agentyo.example"}), encoding="utf-8")
    outbox.write_message(client, "People Lead", "S", "B", kind="alert")
    class Failing(FakeSMTP):
        def __init__(self, h, p):
            super().__init__(h, p)
            self.fail_for = {BOB}
    r = notifications.send_outbox(ctx("acme"), send=True, env={"H": "x"}, smtp_factory=Failing)
    assert (r.sent, r.failed) == (0, 1) and len(outbox.list_outbox(client)) == 1


def test_send_requires_config_and_env(client):
    outbox.write_message(client, "People Lead", "S", "B", kind="alert")
    with pytest.raises(ValueError, match="notify.yaml is required"):
        notifications.send_outbox(ctx("acme"), send=True, env={}, smtp_factory=FakeSMTP)
    (client / "notify.yaml").write_text(yaml.safe_dump({"host_env": "NOPE_HOST", "from": "g@agentyo.example"}), encoding="utf-8")
    with pytest.raises(ValueError, match="NOPE_HOST"):
        notifications.send_outbox(ctx("acme"), send=True, env={}, smtp_factory=FakeSMTP)


def test_notify_config_rejects_secret_values(client):
    (client / "notify.yaml").write_text(yaml.safe_dump({"host_env": "H", "from": "g@x.test", "password": "hunter2"}), encoding="utf-8")
    with pytest.raises(ValueError) as e:
        outbox.load_notify_config(client)
    assert "hunter2" not in str(e.value)


def test_owners_validation_never_echoes_addresses(client):
    (client / "owners.yaml").write_text(yaml.safe_dump({"R": ["not-an-address"]}), encoding="utf-8")
    with pytest.raises(ValueError) as e:
        outbox.load_owners(client)
    assert "not-an-address" not in str(e.value)
