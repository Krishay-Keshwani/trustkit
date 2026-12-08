import json
from datetime import datetime, timezone
from pathlib import Path

import pytest
import yaml

from trustkit.cli import main
from trustkit.discovery import AiEntry, KnowledgeBase, SaasEntry, suggest_tier

ROOT = Path(__file__).resolve().parents[2]
NOW = datetime(2026, 12, 1, tzinfo=timezone.utc)


def test_curated_lists_meet_minimum_and_validate():
    ai = yaml.safe_load((ROOT / "catalog/discovery/ai-vendors.yaml").read_text(encoding="utf-8"))
    saas = yaml.safe_load((ROOT / "catalog/discovery/saas-vendors.yaml").read_text(encoding="utf-8"))
    assert len(ai) >= 80 and len(saas) >= 150
    for e in ai:
        AiEntry.model_validate(e)
    for e in saas:
        SaasEntry.model_validate(e)
    names = [e["name"].lower() for e in ai + saas]
    assert len(names) == len(set(names)), "duplicate product names across lists"
    domains = [d for e in ai + saas for d in e["domains"]]
    assert len(domains) == len(set(domains)), "a domain maps to two products"
    assert all(e["domains"] for e in ai + saas)
    assert all(e["trust_url"].startswith("https://") for e in saas if e["trust_url"])


def test_classify_by_name_alias_and_domain():
    kb = KnowledgeBase()
    assert kb.classify("ChatGPT").is_ai
    assert kb.classify("chat gpt").name == "ChatGPT"
    assert kb.classify("Slack Technologies", "https://acme.slack.com/signin").name == "Slack"
    assert kb.classify("acme.my.salesforce.com").name == "Salesforce"      # longest-suffix wins
    assert kb.classify("bigquery.googleapis.com").name == "BigQuery"
    assert kb.classify("Totally Unknown Tool", "nowhere.example") is None


@pytest.mark.parametrize("sens,users,known,tier", [
    ("high", 3, True, 1), ("medium", 3, True, 2), ("low", 3, True, 3),
    ("medium", 25, True, 1), ("low", 100, True, 2), ("high", 500, True, 1),
    ("medium", None, False, 2), ("low", 24, True, 3),
])
def test_tier_rule(sens, users, known, tier):
    assert suggest_tier(sens, users, known)[0] == tier


def _client(trust_home):
    assert main(["--no-git", "client", "init", "acme", "--name", "Acme", "--frameworks", "soc2-2017"]) == 0
    return trust_home / "clients" / "acme"


def _write_snapshot(c, dataset, source, rows):
    d = c / "datasets" / dataset / source
    d.mkdir(parents=True)
    (d / "2026-12-01.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")


def test_discover_writes_proposals_only(trust_home, capsys):
    c = _client(trust_home)
    _write_snapshot(c, "apps", "okta", [
        {"app": "ChatGPT", "vendor": "OpenAI", "users": 40, "is_ai": True, "source": "okta"},
        {"app": "Notion", "users": 5, "source": "okta"},
        {"app": "Acme Internal Wiki", "users": 2, "source": "okta"}])
    _write_snapshot(c, "vendors_discovered", "manual", [
        {"vendor": "Figma", "app": "Figma", "evidence": "expense", "users": None, "source": "manual"}])
    _write_snapshot(c, "accounts", "okta", [
        {"system": "github", "person_id": "p1", "status": "active", "source": "okta"},
        {"system": "github", "person_id": "p2", "status": "deprovisioned", "source": "okta"}])
    (c / "vendors" / "register.yaml").write_text("vendors:\n  - {vendor: Figma}\n", encoding="utf-8")
    assert main(["--no-git", "discover", "acme"]) == 0
    proposed = yaml.safe_load((c / "vendors" / "proposed.yaml").read_text(encoding="utf-8"))
    assert "PROPOSALS ONLY" in proposed["status"] and "tier" in proposed["tier_rule"].lower()
    by = {p["app"]: p for p in proposed["proposals"]}
    assert by["ChatGPT"]["is_ai"] and by["ChatGPT"]["suggested_tier"] == 1 and by["ChatGPT"]["known"]
    assert by["Notion"]["suggested_tier"] == 1                      # high sensitivity
    assert by["Acme Internal Wiki"]["known"] is False and by["Acme Internal Wiki"]["suggested_tier"] == 2
    assert "Figma" not in by                                        # already in the register
    assert by["GitHub"]["users"] == 1 and by["GitHub"]["evidence"] == ["account"]
    ai = yaml.safe_load((c / "ai-systems" / "proposed.yaml").read_text(encoding="utf-8"))
    assert [p["id"] for p in ai["proposals"]] == ["chatgpt"]
    assert ai["proposals"][0]["purpose"] == "" and "risk_tier" in ai["proposals"][0]["needs"]
    assert not (c / "ai-systems" / "register.yaml").exists()        # never auto-added


def test_discover_csv_import_aggregates_without_storing_users(trust_home, capsys):
    c = _client(trust_home)
    f = trust_home / "oauth.csv"
    f.write_text("App name,User,Publisher,Granted\n"
                 "Otter.ai,alice@example.com,Otter,2026-01-05\n"
                 "Otter.ai,bob@example.com,Otter,2026-02-01\n"
                 "Otter.ai,ALICE@example.com,Otter,2026-03-01\n"
                 "Mystery Plugin,carol@example.com,,2026-04-01\n", encoding="utf-8")
    assert main(["--no-git", "discover", "acme", "--csv", str(f), "--kind", "oauth",
                 "--map", 'app="App name"', "--map", 'user="User"']) == 0
    snap = (c / "datasets" / "vendors_discovered" / "discovery-oauth").glob("*.jsonl")
    text = next(iter(snap)).read_text(encoding="utf-8")
    assert "example.com" not in text and "oauth-grant" in text
    proposed = yaml.safe_load((c / "vendors" / "proposed.yaml").read_text(encoding="utf-8"))
    otter = next(p for p in proposed["proposals"] if p["app"] == "Otter.ai")
    assert otter["users"] == 2 and otter["is_ai"] and otter["evidence"] == ["oauth-grant"]
    assert otter["first_seen"] == "2026-01-05"


def test_discover_csv_errors(trust_home):
    _client(trust_home)
    f = trust_home / "x.csv"
    f.write_text("Foo,Bar\n1,2\n", encoding="utf-8")
    assert main(["--no-git", "discover", "acme", "--csv", str(f), "--kind", "sso"]) == 2        # no app column
    assert main(["--no-git", "discover", "acme", "--csv", str(f)]) == 2                          # missing --kind
    assert main(["--no-git", "discover", "acme", "--kind", "sso"]) == 2                          # kind without csv
    assert main(["--no-git", "discover", "acme", "--csv", str(f), "--kind", "sso", "--map", "app=Nope"]) == 2
