import json
from datetime import datetime, timezone

import pytest

from trustkit.datasets import import_csv, latest_snapshots, read_snapshot, sync_connector
from trustkit.evidence import EvidenceStore
from trustkit.models import ConnectorSpec, Integration, Program

NOW = datetime(2026, 12, 1, tzinfo=timezone.utc)
TOKEN = "okta-test-token-1234567890"
PROGRAM = Program.model_validate({"slug": "acme", "name": "Acme", "frameworks": ["soc2-2017"]})
OKTA = ConnectorSpec.model_validate({
    "id": "okta", "title": "Okta", "category": "identity",
    "base_url": "https://{settings.domain}", "allowed_host_suffix": ".okta.com",
    "auth": {"type": "header", "header": "Authorization", "prefix": "SSWS "},
    "settings_required": ["domain"],
    "datasets": [{
        "name": "accounts",
        "request": {"path": "/api/v1/users", "params": {"limit": "2"}},
        "paginate": {"type": "link_header"},
        "records": "@",
        "fields": {"email": "profile.email", "username": "profile.login", "status": "status",
                   "last_login": "lastLogin"},
        "constants": {"system": "okta", "mfa": None},
    }],
})


def fake_fetch(pages):
    calls = []

    def fetch(method, url, headers, params, json_body):
        calls.append({"method": method, "url": url, "headers": headers, "params": params})
        body, link = pages[len(calls) - 1]
        hdrs = {"link": f'<{link}>; rel="next"'} if link else {}
        return 200, hdrs, body

    fetch.calls = calls
    return fetch


PAGE1 = [{"status": "ACTIVE", "lastLogin": "2026-11-30T00:00:00Z",
          "profile": {"email": "Alice@Example.com", "login": "alice"}},
         {"status": "SUSPENDED", "lastLogin": None, "profile": {"email": "bob@example.com", "login": "bob"}}]
PAGE2 = [{"status": "ACTIVE", "lastLogin": None, "profile": {"email": "carol@example.com", "login": "carol"}}]


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("ACME_OKTA_TOKEN", TOKEN)


def integ():
    return Integration(secret_env="ACME_OKTA_TOKEN", settings={"domain": "acme.okta.com"})


def test_link_header_pagination_and_normalisation(tmp_path, env):
    fetch = fake_fetch([(PAGE1, "https://acme.okta.com/api/v1/users?after=2"), (PAGE2, None)])
    entries = sync_connector(OKTA, integ(), tmp_path, EvidenceStore(tmp_path), PROGRAM, fetch=fetch, now=NOW)
    assert len(fetch.calls) == 2 and entries[0]["dataset"] == "accounts" and entries[0]["records"] == 3
    rows = read_snapshot(latest_snapshots(tmp_path, "accounts")[0])
    assert {r["status"] for r in rows} == {"active", "suspended"}          # lower-cased
    assert all(r["system"] == "okta" and r["source"] == "okta" for r in rows)


def test_email_pseudonymised_and_identity_map_private(tmp_path, env):
    fetch = fake_fetch([(PAGE1, None)])
    sync_connector(OKTA, integ(), tmp_path, EvidenceStore(tmp_path), PROGRAM, fetch=fetch, now=NOW)
    rows = read_snapshot(latest_snapshots(tmp_path, "accounts")[0])
    assert "email" not in rows[0] and len(rows[0]["person_id"]) == 16
    snapshot_text = latest_snapshots(tmp_path, "accounts")[0].read_text(encoding="utf-8")
    assert "example.com" not in snapshot_text.lower()
    ignore = (tmp_path / "datasets" / ".gitignore").read_text(encoding="utf-8")
    assert ".salt" in ignore and "_identities.jsonl" in ignore
    # same email (any case) -> same person_id
    ids = (tmp_path / "datasets" / "_identities.jsonl").read_text(encoding="utf-8")
    assert "alice@example.com" in ids


def test_token_only_in_header(tmp_path, env):
    fetch = fake_fetch([(PAGE1, None)])
    sync_connector(OKTA, integ(), tmp_path, EvidenceStore(tmp_path), PROGRAM, fetch=fetch, now=NOW)
    assert fetch.calls[0]["headers"]["Authorization"] == f"SSWS {TOKEN}"
    assert TOKEN not in fetch.calls[0]["url"]
    for f in tmp_path.rglob("*"):
        if f.is_file() and f.name != ".salt":
            assert TOKEN not in f.read_text(encoding="utf-8", errors="ignore")


def test_guard_runs_before_fetch(tmp_path, env):
    bad = OKTA.model_copy(update={"allowed_host_suffix": ".example.org"})
    fetch = fake_fetch([(PAGE1, None)])
    with pytest.raises(Exception):
        sync_connector(bad, integ(), tmp_path, EvidenceStore(tmp_path), PROGRAM, fetch=fetch, now=NOW)
    assert fetch.calls == []


def test_next_link_to_other_host_refused(tmp_path, env):
    fetch = fake_fetch([(PAGE1, "https://evil.com/steal"), (PAGE2, None)])
    with pytest.raises(Exception):
        sync_connector(OKTA, integ(), tmp_path, EvidenceStore(tmp_path), PROGRAM, fetch=fetch, now=NOW)
    assert len(fetch.calls) == 1


def test_missing_secret(tmp_path, monkeypatch):
    monkeypatch.delenv("ACME_OKTA_TOKEN", raising=False)
    with pytest.raises(ValueError, match="ACME_OKTA_TOKEN"):
        sync_connector(OKTA, integ(), tmp_path, EvidenceStore(tmp_path), PROGRAM, fetch=fake_fetch([]), now=NOW)


def test_csv_import_matches_api_shape(tmp_path):
    f = tmp_path / "hr.csv"
    f.write_text("Work Email,Employment Status,Termination Date\nalice@example.com,Terminated,2026-11-01\n"
                 "dave@example.com,Active,\n", encoding="utf-8")
    e = import_csv(tmp_path, EvidenceStore(tmp_path), PROGRAM, "people", f,
                   {"email": "Work Email", "status": "Employment Status", "end_date": "Termination Date"},
                   source="hr-csv", now=NOW)
    rows = read_snapshot(latest_snapshots(tmp_path, "people")[0])
    assert e["dataset"] == "people" and e["records"] == 2
    assert {r["status"] for r in rows} == {"terminated", "active"} and all("person_id" in r for r in rows)


def test_csv_missing_column(tmp_path):
    f = tmp_path / "hr.csv"
    f.write_text("Email\nalice@example.com\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Employment Status"):
        import_csv(tmp_path, EvidenceStore(tmp_path), PROGRAM, "people", f,
                   {"email": "Email", "status": "Employment Status"}, source="hr-csv", now=NOW)


def test_csv_import_coerces_contract_types(tmp_path):
    f = tmp_path / "apps.csv"
    f.write_text("App,Users,AI\nChatThing,42,yes\nNotes,7,no\n", encoding="utf-8")
    import_csv(tmp_path, EvidenceStore(tmp_path), PROGRAM, "apps", f,
               {"app": "App", "users": "Users", "is_ai": "AI"}, source="sso-csv", now=NOW)
    rows = read_snapshot(latest_snapshots(tmp_path, "apps")[0])
    assert rows[0]["users"] == 42 and rows[0]["is_ai"] is True and rows[1]["is_ai"] is False
