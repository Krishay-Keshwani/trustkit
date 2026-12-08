"""Every catalog connector, run end-to-end against synthetic fixtures shaped like the vendor's documented responses.

Fixtures live in tests/connectors/fixtures/<connector-id>/:
  meta.json                    {"settings": {...}, "expect": {"<dataset>": {"<field>": [values that must all appear]}}}
  <dataset>.<n>.json           response body of the n-th page request for that dataset (in request order)
  <dataset>.<n>.headers.json   optional response headers of that page (e.g. Link for link_header pagination)
A dataset's pages are served in order; the fake fetch moves to the next dataset after its last page, so a connector
that stops paginating early (or loops) fails the request-count assertion.
"""
import base64
import json
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from trustkit.catalog import Catalog
from trustkit.datasets import read_snapshot, sync_connector
from trustkit.evidence import EvidenceStore
from trustkit.models import Integration, Program
from trustkit.readonly import assert_http_read_only

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = Path(__file__).parent / "fixtures"
CATALOG = Catalog(ROOT / "catalog")
IDS = sorted(CATALOG.connectors)
NOW = datetime(2026, 12, 8, tzinfo=timezone.utc)
TOKEN = "synthetic-token-Zq81xK0pLm4Rt7"          # fake; set only through the env var
PROGRAM = Program.model_validate({"slug": "acme", "name": "Acme", "frameworks": ["soc2-2017"]})

BOOLS = {"is_admin", "mfa", "encrypted", "screen_lock", "antimalware", "firewall", "auto_update", "protected", "is_ai"}
INTS = {"required_reviews", "approvals", "users"}
ISO = {"start_date", "end_date", "last_login", "last_seen", "merged_at", "opened_at", "closed_at", "detected_at",
       "resolved_at", "reported_to_regulator_at", "first_seen", "completed_at"}
VOCAB = {
    "people": {"status": {"active", "terminated", "leave"}},
    "accounts": {"status": {"active", "suspended", "deprovisioned"}},
    "devices": {"os": {"windows", "macos", "linux"}},
    "findings": {"severity": {"critical", "high", "medium", "low"}, "status": {"open", "closed"}},
    "bgv": {"result": {"clear", "consider", "pending"}},
    "repos": {},
}
REQUIRED = {  # fields that must be non-null in every record
    "people": ["person_id", "status"], "accounts": ["system", "status"], "devices": ["device_id"],
    "repos": ["system", "repo"], "changes": ["system", "change_id"],
    "findings": ["finding_id", "severity", "status"], "incidents": ["incident_id", "status"],
    "apps": ["app"], "training": ["person_id", "module"], "bgv": ["person_id", "result"],
    "vendors_discovered": ["vendor"],
}
STATUS_NULL_OK = {"microsoft-entra-mfa"}      # companion report rows carry only mfa/is_admin


def _meta(cid):
    return json.loads((FIXTURES / cid / "meta.json").read_text(encoding="utf-8"))


def _pages(cid, ds):
    out, n = [], 1
    while (FIXTURES / cid / f"{ds}.{n}.json").exists():
        body = json.loads((FIXTURES / cid / f"{ds}.{n}.json").read_text(encoding="utf-8"))
        hf = FIXTURES / cid / f"{ds}.{n}.headers.json"
        out.append((body, json.loads(hf.read_text(encoding="utf-8")) if hf.exists() else {}))
        n += 1
    return out


def _iso_ok(v):
    if v is None:
        return True
    if not isinstance(v, str):
        return False
    try:
        datetime.fromisoformat(v.replace("Z", "+00:00"))
        return True
    except ValueError:
        return False


class Fake:
    def __init__(self, conn):
        self.conn, self.calls, self.queue, self.starts = conn, [], [], []
        for d in conn.datasets:
            pages = _pages(conn.id, d.name)
            assert pages, f"{conn.id}: no fixture pages for dataset {d.name}"
            for i, p in enumerate(pages):
                self.queue.append((d.name, i == 0, p))

    def __call__(self, method, url, headers, params, json_body):
        assert len(self.calls) < len(self.queue), f"{self.conn.id}: more requests than fixture pages (looping pagination?)"
        ds, first, (body, resp_headers) = self.queue[len(self.calls)]
        self.calls.append({"dataset": ds, "first": first, "method": method, "url": url, "headers": headers,
                           "params": params, "body": json_body})
        return 200, {k.lower(): v for k, v in resp_headers.items()}, body


def _expected_auth(conn):
    if conn.auth.type == "basic":
        return "Authorization", "Basic " + base64.b64encode(TOKEN.encode()).decode()
    return conn.auth.header, conn.auth.prefix + TOKEN


@pytest.fixture
def run(tmp_path, monkeypatch):
    def go(cid):
        conn = CATALOG.connectors[cid]
        monkeypatch.setenv("TEST_CONNECTOR_TOKEN", TOKEN)
        integ = Integration(secret_env="TEST_CONNECTOR_TOKEN", settings=_meta(cid)["settings"])
        fake = Fake(conn)
        entries = sync_connector(conn, integ, tmp_path, EvidenceStore(tmp_path), PROGRAM, fetch=fake, now=NOW)
        return conn, fake, entries, tmp_path
    return go


def test_every_connector_has_fixtures():
    assert len(IDS) >= 25
    for cid in IDS:
        assert (FIXTURES / cid / "meta.json").exists(), f"{cid}: tests/connectors/fixtures/{cid}/meta.json missing"
        for d in CATALOG.connectors[cid].datasets:
            assert (FIXTURES / cid / f"{d.name}.1.json").exists(), f"{cid}/{d.name}: fixture page missing"
    assert {p.name for p in FIXTURES.iterdir() if p.is_dir()} == set(IDS), "fixture dir without a connector"


def test_verified_md_is_header_only():
    lines = [l for l in (ROOT / "catalog" / "connectors" / "VERIFIED.md").read_text(encoding="utf-8").splitlines() if l.strip()]
    assert lines[0].replace(" ", "") == "|id|date|tenanttype|by|"
    assert all(set(l.replace(" ", "")) <= set("|-:") for l in lines[1:]), "VERIFIED.md rows are added only after a live run"


@pytest.mark.parametrize("cid", IDS)
def test_sync_normalises_fixture(cid, run):
    conn, fake, entries, root = run(cid)
    # one snapshot per dataset, every page consumed, every dataset starts at its own path
    assert [e["dataset"] for e in entries] == [d.name for d in conn.datasets]
    assert len(fake.calls) == len(fake.queue), f"{cid}: stopped paginating early"
    for d in conn.datasets:
        first = next(c for c in fake.calls if c["dataset"] == d.name and c["first"])
        ns = SimpleNamespace(**_meta(cid)["settings"])
        want = conn.base_url.format(settings=ns).rstrip("/") + d.request.path.format(settings=ns)
        assert first["url"] == want
        assert first["method"] == d.request.method
    meta = _meta(cid)
    for d in conn.datasets:
        rows = read_snapshot(root / "datasets" / d.name / cid / "2026-12-08.jsonl")
        assert len(rows) >= 1, f"{cid}/{d.name}: no records"
        for r in rows:
            assert r["source"] == cid
            for f in REQUIRED[d.name]:
                if f == "status" and cid in STATUS_NULL_OK:
                    continue
                assert r.get(f) is not None, f"{cid}/{d.name}: {f} is null in {r}"
            assert r["person_id"] is None or (isinstance(r["person_id"], str) and len(r["person_id"]) == 16)
            assert "email" not in r and "manager_email" not in r
            for f, v in r.items():
                if f in BOOLS:
                    assert v is None or isinstance(v, bool), f"{cid}/{d.name}.{f}={v!r} not bool"
                if f in INTS:
                    assert v is None or (isinstance(v, int) and not isinstance(v, bool)), f"{cid}/{d.name}.{f}={v!r} not int"
                if f in ISO:
                    assert _iso_ok(v), f"{cid}/{d.name}.{f}={v!r} not ISO"
                if f == "approvers":
                    assert v is None or (isinstance(v, list) and all(isinstance(x, str) for x in v))
                if f == "score":
                    assert v is None or 0 <= v <= 100
            for f, allowed in VOCAB.get(d.name, {}).items():
                if f == "status" and r.get(f) is None and cid in STATUS_NULL_OK:
                    continue
                assert r[f] is None or r[f] in allowed, f"{cid}/{d.name}.{f}={r[f]!r} outside contract vocabulary"
        if "email" in d.fields:
            assert any(r["person_id"] for r in rows), f"{cid}/{d.name}: email mapped but no record was pseudonymised"
        for f, wanted in meta.get("expect", {}).get(d.name, {}).items():
            got = {json.dumps(r.get(f)) for r in rows}
            assert {json.dumps(w) for w in wanted} <= got, f"{cid}/{d.name}.{f}: expected {wanted}, got {sorted(got)}"


@pytest.mark.parametrize("cid", IDS)
def test_privacy_auth_and_host_guard(cid, run):
    conn, fake, entries, root = run(cid)
    header, value = _expected_auth(conn)
    for c in fake.calls:
        assert c["headers"][header] == value, f"{cid}: auth header not set as declared"
        assert TOKEN not in c["url"] and TOKEN not in json.dumps(c["params"]) and TOKEN not in json.dumps(c["body"])
        gql = (c["body"] or {}).get("query") if isinstance(c["body"], dict) else None
        assert_http_read_only(conn.allowed_host_suffix, c["method"], c["url"], gql)       # host guard re-checked
        assert c["method"] == "GET" or gql, "non-GET request without a GraphQL query"
    b64 = base64.b64encode(TOKEN.encode()).decode()
    for f in root.rglob("*"):
        if not f.is_file() or f.name in (".salt", "_identities.jsonl"):
            continue
        text = f.read_text(encoding="utf-8", errors="ignore")
        assert TOKEN not in text and b64 not in text, f"{cid}: token leaked into {f.name}"
        if f.suffix == ".jsonl":
            assert "@" not in text, f"{cid}: raw email/at-sign in snapshot {f.name}"
    for e in entries:                                          # evidence copies of the snapshots, too
        blob = (root / "evidence" / e["path"]).read_text(encoding="utf-8")
        assert "@" not in blob and TOKEN not in blob
    assert "example.com" not in "".join(p.read_text(encoding="utf-8") for p in (root / "datasets").rglob("*.jsonl")
                                        if p.name != "_identities.jsonl")


def test_catalog_validates_clean():
    assert CATALOG.validate() == []
