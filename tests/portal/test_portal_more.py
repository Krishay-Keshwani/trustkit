import hashlib
import hmac
import json
from datetime import datetime, timedelta, timezone

from trustkit import datasets


def ev(env):
    return env.portal.ctx().store.entries()


def read_ev(env, e):
    return (env.dir / "evidence" / e["path"]).read_text(encoding="utf-8")


# ------------------------------------------------------------------ 6. auditor workspace
def _auditor_setup(env):
    env.portal.add_manual_evidence(b"policy v1", name="policy.txt", spec="POL-01.M1", method="test")
    env.portal.write_dataset("people", "hris", [{"email": "alice@example.com", "status": "active"}])
    env.add("root@example.com", "admin")
    env.add("audrey@example.com", "auditor", expires_at="2099-01-01")
    return env.login("audrey@example.com")


def test_auditor_matrix_evidence_download_and_audit_log(env):
    c = _auditor_setup(env)
    page = c.get("/auditor").text
    assert "SOC 2" in page or "soc2" in page.lower()
    m = c.get("/auditor/framework/soc2-2017")
    assert m.status_code == 200 and "readiness" in m.text.lower() and 'class="rq"' in m.text      # structured requirement blocks
    assert c.get("/auditor/framework/not-in-scope").status_code == 404
    lst = c.get("/auditor/evidence").text
    assert "EV-000001" in lst and "POL-01.M1" in lst
    d = c.get("/auditor/evidence/EV-000001/download")
    assert d.status_code == 200 and d.content == b"policy v1"
    assert "attachment" in d.headers["content-disposition"]
    actions = [r["action"] for r in env.portal.db.q("SELECT action, object_id FROM audit_log")]
    for a in ("auditor.view_matrix", "auditor.view_evidence_list", "auditor.download"):
        assert a in actions
    row = env.portal.db.one("SELECT * FROM audit_log WHERE action='auditor.download'")
    assert row["object_id"] == "EV-000001" and row["actor_user_id"] == env.portal.user_by_email("audrey@example.com")["id"]


def test_auditor_cannot_reach_other_roles_pages(env):
    c = _auditor_setup(env)
    for path in ("/admin", "/owner", "/policies", "/training", "/reviews", "/vendor", "/admin/campaigns"):
        assert c.get(path).status_code == 403, path


def test_auditor_never_sees_identities_or_salt(env):
    c = _auditor_setup(env)
    salt = (env.dir / "datasets" / ".salt").read_text().strip()
    idfile = env.dir / "datasets" / "_identities.jsonl"
    assert idfile.exists() and "alice@example.com" in idfile.read_text()
    # even if someone stores those files as evidence, auditors cannot list or fetch them
    store = env.portal.ctx().store
    store.add_bytes(idfile.read_bytes(), name="_identities.jsonl", meta={"source": "manual", "spec": "POL-01.M1"})
    store.add_bytes(b"x" + salt.encode(), name="notes.salt", meta={"source": "manual"})
    store.add_bytes(idfile.read_bytes(), name="renamed.txt", meta={"source": "manual"})
    seen = [c.get("/auditor").text, c.get("/auditor/evidence").text, c.get("/auditor/framework/soc2-2017").text]
    hidden = {"EV-000003", "EV-000004", "EV-000005"}
    for e in ev(env):
        r = c.get(f"/auditor/evidence/{e['id']}/download")
        seen.append(r.text if r.status_code == 200 else "")
        if e["id"] in hidden:
            assert r.status_code == 404, e["id"]
    blob = "\n".join(seen)
    assert "alice@example.com" not in blob and salt not in blob and "_identities" not in blob
    for path in ("/auditor/evidence/../datasets/_identities.jsonl/download", "/datasets/_identities.jsonl",
                 "/auditor/evidence/..%2f..%2fdatasets%2f.salt/download", "/static/../datasets/.salt",
                 "/static/%2e%2e/datasets/.salt"):
        r = c.get(path)
        assert r.status_code in (404, 403, 400) and salt not in r.text, path


def test_admin_revokes_auditor_then_403(env):
    c = _auditor_setup(env)
    assert c.get("/auditor").status_code == 200
    a = env.login("root@example.com")
    uid = env.portal.user_by_email("audrey@example.com")["id"]
    env.post(a, f"/admin/users/{uid}/revoke", page="/admin/users")
    assert c.get("/auditor").status_code == 403
    assert c.get("/auditor/evidence/EV-000001/download").status_code == 403
    assert not env.portal.user_active(env.portal.user_by_email("audrey@example.com"))
    # and they cannot obtain a new code
    fresh = env.client()
    n = len(env.mailer.sent)
    fresh.post("/login/email", data={"email": "audrey@example.com", "csrf": env.csrf(fresh)})
    assert len(env.mailer.sent) == n


def test_auditor_access_expires(env):
    now = [datetime(2026, 3, 1, 9, 0, tzinfo=timezone.utc)]
    env.portal._clock = lambda: now[0]
    env.add("audrey@example.com", "auditor", expires_at="2026-03-01T09:30:00")
    c = env.login("audrey@example.com")
    assert c.get("/auditor").status_code == 200
    now[0] += timedelta(minutes=45)
    assert c.get("/auditor").status_code == 403


def test_auditor_invite_sends_email(env):
    env.add("root@example.com", "admin")
    a = env.login("root@example.com")
    env.post(a, "/admin/users", {"email": "aud2@example.com", "role": "auditor", "expires": "2030-01-01"}, page="/admin/users")
    assert env.mailer.sent[-1][0] == "aud2@example.com" and "auditor" in env.mailer.sent[-1][1].lower()
    assert env.portal.user_by_email("aud2@example.com")["expires_at"].startswith("2030-01-01")


# ------------------------------------------------------------------ 7. vendor questionnaires
QID = "vendor-security-lite"


def _valid_answers(q, skip_last: bool = False) -> dict:
    qs = q.all_questions()
    out = {}
    for x in qs[:-1] if skip_last else qs:
        out[f"a_{x.id}"] = ("yes" if x.type == "yesno" else x.options[0] if x.type == "choice"
                            else "Reviewed quarterly. Contact security@vendor.example.com")
    return out


def test_vendor_questionnaire_flow(env):
    from trustkit import content as tk_content
    q = tk_content.load_questionnaires()[QID]
    first = q.all_questions()[0]
    env.add("root@example.com", "admin")
    a = env.login("root@example.com")
    env.post(a, "/admin/vendors", {"vendor": "Acme Hosting", "email": "contact@vendor.example.com",
                                   "questionnaire": QID}, page="/admin/vendors")
    assert env.mailer.sent[-1][0] == "contact@vendor.example.com"
    v = env.login("contact@vendor.example.com")
    assert q.title in v.get("/vendor").text
    assert first.text in v.get("/vendor/1").text
    v.post("/vendor/1", data={"csrf": env.csrf(v, "/vendor/1"), "action": "save", f"a_{first.id}": "yes", "a_VSL-GOV-04": "Mars"})
    ans = {r["question_id"]: r["answer"] for r in env.portal.db.q("SELECT * FROM vendor_answers")}
    assert ans == {first.id: "yes"}                                        # invalid choice dropped
    v.post("/vendor/1", data={"csrf": env.csrf(v, "/vendor/1"), "action": "submit", **_valid_answers(q, skip_last=True)})
    assert not [e for e in ev(env) if e.get("spec") == "VEN-01.M1"]       # incomplete: no evidence
    v.post("/vendor/1", data={"csrf": env.csrf(v, "/vendor/1"), "action": "submit", **_valid_answers(q)})
    e = [x for x in ev(env) if x.get("spec") == "VEN-01.M1"][0]
    doc = json.loads(read_ev(env, e))
    assert doc["vendor"] == "Acme Hosting" and {x["id"]: x["answer"] for x in doc["answers"]}[first.id] == "yes"
    assert set(doc["controls"]) == {c for x in q.all_questions() for c in x.maps_to}
    assert "contact@vendor.example.com" not in read_ev(env, e) and "security@vendor" not in read_ev(env, e)
    assert v.post("/vendor/1", data={"csrf": env.csrf(v, "/vendor/1"), "action": "save", f"a_{first.id}": "no"}).status_code == 409
    assert "Acme Hosting" in a.get("/admin/vendors/1").text


def test_vendor_cannot_see_other_vendors_invite(env):
    env.add("root@example.com", "admin")
    a = env.login("root@example.com")
    env.post(a, "/admin/vendors", {"vendor": "One", "email": "one@vendor.example.com", "questionnaire": QID}, page="/admin/vendors")
    env.post(a, "/admin/vendors", {"vendor": "Two", "email": "two@vendor.example.com", "questionnaire": QID}, page="/admin/vendors")
    v = env.login("two@vendor.example.com")
    assert v.get("/vendor/1").status_code == 404 and v.get("/vendor/2").status_code == 200
    assert v.get("/admin/vendors").status_code == 403


# ------------------------------------------------------------------ 8. public trust center
def _docs(env):
    d = env.dir / "trustcenter" / "docs"
    d.mkdir(parents=True)
    (d / "security-whitepaper.pdf").write_bytes(b"%PDF-1.4 whitepaper")
    (d / "pen-test-summary.txt").write_bytes(b"secret pen test content")
    (d / "index.yaml").write_text("- {file: security-whitepaper.pdf, title: Security whitepaper, gated: false}\n", encoding="utf-8")
    (env.dir / "trustcenter" / "nda.md").write_text("# NDA\nKeep it confidential. SENTINEL-NDA-TEXT", encoding="utf-8")


def _did(name: str) -> str:
    return hashlib.sha256(name.encode()).hexdigest()[:12]


def test_public_trust_center_leaks_nothing(env):
    _docs(env)
    env.portal.add_manual_evidence(b"policy", name="p.txt", spec="POL-01.M1", method="t")
    env.portal.write_dataset("accounts", "okta", [{"system": "okta-prod", "email": "alice@example.com", "username": "alice-secret-user"}])
    from trustportal.config import PortalConfig, TrustCenterConfig
    env.rebuild(PortalConfig(trustcenter=TrustCenterConfig(report_available=["soc2-2017"])))
    r = env.client().get("/")
    assert r.status_code == 200
    t = r.text
    assert "Demo Portal Co" in t and "report available on request" in t and "program in progress" in t
    assert "Security whitepaper" in t and "Pen Test Summary" in t
    assert "%" not in t and "EV-0" not in t
    for secret in ("okta", "alice", "pen-test-summary.txt", "secret pen test"):
        assert secret.lower() not in t.lower(), secret
    assert "compliant" not in t.lower() and "certified" not in t.lower()


def test_public_doc_direct_and_gated_requires_request(env):
    _docs(env)
    c = env.client()
    r = c.get(f"/docs/{_did('security-whitepaper.pdf')}")
    assert r.status_code == 200 and r.content.startswith(b"%PDF")
    gated = _did("pen-test-summary.txt")
    r = c.get(f"/docs/{gated}")
    assert r.status_code == 303 and "request-access" in r.headers["location"]
    assert c.get(f"/trust/download/{gated}").status_code == 303         # needs login
    assert c.get("/docs/..%2f..%2fprogram.yaml").status_code == 404


def test_gated_document_access_request_approval_and_timed_download(env):
    _docs(env)
    now = [datetime(2026, 5, 1, 10, 0, tzinfo=timezone.utc)]
    env.portal._clock = lambda: now[0]
    gated = _did("pen-test-summary.txt")
    env.add("root@example.com", "admin")
    c = env.client()
    form = c.get(f"/request-access?doc={gated}")
    assert "SENTINEL-NDA-TEXT" in form.text
    tok = env.csrf(c, f"/request-access?doc={gated}")
    base = {"csrf": tok, "doc": gated, "name": "Pat Prospect", "company": "Prospect Inc", "email": "pat@prospect.example.com"}
    assert c.post("/request-access", data=base).status_code == 400                                # NDA click-through required
    assert c.post("/request-access", data={**base, "accept": "on", "email": "nope"}).status_code == 400
    assert c.post("/request-access", data={**base, "accept": "on"}).status_code == 200
    row = env.portal.db.one("SELECT * FROM access_requests")
    assert row["status"] == "pending" and len(row["nda_sha256"]) == 64
    assert env.portal.user_by_email("pat@prospect.example.com") is None                           # no access before approval
    a = env.login("root@example.com")
    assert "Pat Prospect" in a.get("/admin/requests").text
    env.post(a, f"/admin/requests/{row['id']}/approve", {"days": "3"}, page="/admin/requests")
    assert "approved" in env.mailer.sent[-1][1].lower() and env.mailer.sent[-1][0] == "pat@prospect.example.com"
    g = env.login("pat@prospect.example.com")
    assert "Pen Test Summary" in g.get("/trust/downloads").text
    d = g.get(f"/trust/download/{gated}")
    assert d.status_code == 200 and d.content == b"secret pen test content" and "?" not in str(d.url)
    assert g.get(f"/trust/download/{_did('security-whitepaper.pdf')}").status_code == 403         # only the approved doc
    assert g.get("/admin").status_code == 403 and g.get("/owner").status_code == 403
    assert env.portal.db.one("SELECT COUNT(*) FROM audit_log WHERE action='trust.download'")[0] == 1
    # time-limited: the grant itself expires even while the session is alive
    env.portal.db.run("UPDATE access_requests SET expires_at=?", (env.portal.iso(now[0] - timedelta(minutes=1)),))
    assert g.get(f"/trust/download/{gated}").status_code == 403
    # and after the window the guest account can no longer obtain a sign-in code
    env.portal.db.run("UPDATE access_requests SET expires_at=?", (env.portal.iso(now[0] + timedelta(days=3)),))
    now[0] += timedelta(days=3, hours=1)
    n = len(env.mailer.sent)
    fresh = env.client()
    fresh.post("/login/email", data={"email": "pat@prospect.example.com", "csrf": env.csrf(fresh)})
    assert len(env.mailer.sent) == n


def test_denied_request_has_no_access(env):
    _docs(env)
    gated = _did("pen-test-summary.txt")
    env.add("root@example.com", "admin")
    c = env.client()
    tok = env.csrf(c, f"/request-access?doc={gated}")
    c.post("/request-access", data={"csrf": tok, "doc": gated, "name": "N", "company": "C",
                                    "email": "x@prospect.example.com", "accept": "on"})
    a = env.login("root@example.com")
    env.post(a, "/admin/requests/1/deny", page="/admin/requests")
    assert env.portal.user_by_email("x@prospect.example.com") is None


# ------------------------------------------------------------------ 9. ingest API
KEY = "unit-test-ingest-key"


def _ingest_env(env, monkeypatch):
    from trustportal.config import PortalConfig
    monkeypatch.setenv("TEST_INGEST_KEY", KEY)
    env.rebuild(PortalConfig(ingest_secret_env="TEST_INGEST_KEY"))
    return env.client()


def _sign(body: bytes, key: str = KEY) -> dict:
    return {"X-Trust-Signature": "sha256=" + hmac.new(key.encode(), body, hashlib.sha256).hexdigest()}


def test_ingest_valid_devices_snapshot(env, monkeypatch):
    c = _ingest_env(env, monkeypatch)
    body = json.dumps([{"device_id": "dev-0001", "email": "alice@example.com", "os": "MacOS", "encrypted": True,
                        "last_seen": "2026-05-01T10:00:00Z"}, {"device_id": "dev-0002", "os": "windows", "encrypted": False}]).encode()
    r = c.post("/api/ingest/endpoint-agent/devices", content=body, headers=_sign(body))
    assert r.status_code == 200 and r.json()["records"] == 2
    e = [x for x in ev(env) if x.get("dataset") == "devices"][0]
    assert e["source"] == "endpoint-agent"
    rows = datasets.read_snapshot(env.dir / e["snapshot"])
    assert rows[0]["os"] == "macos" and rows[0]["person_id"] == datasets.person_id(env.portal.salt, "alice@example.com")
    assert "email" not in rows[0] and rows[0]["source"] == "endpoint-agent"
    assert env.portal.ctx().store.verify() == []


def test_ingest_endpoint_agent_merges_with_previous_snapshot(env, monkeypatch):
    c = _ingest_env(env, monkeypatch)
    one = json.dumps([{"device_id": "dev-0001", "os": "linux", "encrypted": True, "last_seen": "2026-05-02T10:00:00Z"}]).encode()
    two = json.dumps([{"device_id": "dev-0002", "os": "windows", "encrypted": False}]).encode()
    stale = json.dumps([{"device_id": "dev-0001", "os": "linux", "encrypted": False, "last_seen": "2026-05-01T10:00:00Z"}]).encode()
    for b in (one, two, stale):
        assert c.post("/api/ingest/endpoint-agent/devices", content=b, headers=_sign(b)).status_code == 200
    snap = [x for x in ev(env) if x.get("dataset") == "devices"][-1]
    rows = {r["device_id"]: r for r in datasets.read_snapshot(env.dir / snap["snapshot"])}
    assert set(rows) == {"dev-0001", "dev-0002"}                    # complete snapshot, nothing dropped
    assert rows["dev-0001"]["encrypted"] is True                    # an older report never overwrites a newer one


def test_ingest_rejections(env, monkeypatch):
    c = _ingest_env(env, monkeypatch)
    good = json.dumps([{"device_id": "dev-0001", "os": "linux"}]).encode()
    assert c.post("/api/ingest/a/devices", content=good).status_code == 401                       # no signature
    assert c.post("/api/ingest/a/devices", content=good, headers=_sign(good, "wrong")).status_code == 401
    assert c.post("/api/ingest/a/devices", content=good, headers={"X-Trust-Signature": "sha256=" + "0" * 64}).status_code == 401
    assert c.post("/api/ingest/a/devices", content=good + b" ", headers=_sign(good)).status_code == 401   # tampered body
    assert c.post("/api/ingest/a/nonsense", content=good, headers=_sign(good)).status_code == 422          # unknown dataset
    for bad in ({"not": "list"}, [{"device_id": "dev-0009", "os": "beos"}], [{"device_id": "dev-0009", "os": "linux", "bogus": 1}], [{"os": "linux"}],
                [{"device_id": "dev-0009", "os": "linux", "encrypted": "yes"}], [{"device_id": "d", "os": "linux"}], ["str"]):
        b = json.dumps(bad).encode()
        assert c.post("/api/ingest/endpoint-agent/devices", content=b, headers=_sign(b)).status_code == 422, bad
    b = b"{not json"
    assert c.post("/api/ingest/a/devices", content=b, headers=_sign(b)).status_code == 422
    assert c.post("/api/ingest/BAD SOURCE/devices", content=good, headers=_sign(good)).status_code in (404, 422)
    assert not [x for x in ev(env) if x.get("dataset")]


def test_ingest_body_limit_413(env, monkeypatch):
    c = _ingest_env(env, monkeypatch)
    big = json.dumps([{"device_id": "x" * 100, "os": "linux"} for _ in range(25000)]).encode()
    assert len(big) > 2 * 1024 * 1024
    assert c.post("/api/ingest/a/devices", content=big, headers=_sign(big)).status_code == 413

    def gen():                                                       # streamed: no declared length
        for i in range(0, len(big), 65536):
            yield big[i:i + 65536]
    assert c.post("/api/ingest/a/devices", content=gen(), headers=_sign(big)).status_code == 413


def test_ingest_unconfigured_is_503_and_failures_rate_limited(env, monkeypatch):
    assert env.client().post("/api/ingest/a/devices", content=b"[]").status_code == 503
    c = _ingest_env(env, monkeypatch)
    env.portal.cfg.limits.api_failures_per_ip = 3
    codes = [c.post("/api/ingest/a/devices", content=b"[]").status_code for _ in range(5)]
    assert codes == [401, 401, 401, 429, 429]


# ------------------------------------------------------------------ 10. read-only REST status
def test_api_status_bearer(env):
    from trustportal.config import ApiConfig, PortalConfig
    tok = "synthetic-bearer-token-123"
    env.rebuild(PortalConfig(api=ApiConfig(token_sha256=hashlib.sha256(tok.encode()).hexdigest())))
    env.portal.add_manual_evidence(b"p", name="p.txt", spec="POL-01.M1", method="t")
    c = env.client()
    assert c.get("/api/v1/status").status_code == 401
    assert c.get("/api/v1/status", headers={"Authorization": "Bearer nope"}).status_code == 401
    r = c.get("/api/v1/status", headers={"Authorization": f"Bearer {tok}"})
    assert r.status_code == 200
    j = r.json()
    assert j["client"] == "demo-portal" and "soc2-2017" in j["frameworks"]
    assert j["controls"]["POL-01"]["specs"]["POL-01.M1"]["status"] == "pass"
    assert "@" not in r.text
    assert c.post("/api/v1/status", headers={"Authorization": f"Bearer {tok}"}).status_code == 405       # read-only


def test_api_status_token_from_env_name_and_unconfigured(env, monkeypatch):
    from trustportal.config import ApiConfig, PortalConfig
    assert env.client().get("/api/v1/status", headers={"Authorization": "Bearer x"}).status_code == 503
    monkeypatch.setenv("TEST_API_TOKEN", "from-env-token")
    env.rebuild(PortalConfig(api=ApiConfig(token_env="TEST_API_TOKEN")))
    c = env.client()
    assert c.get("/api/v1/status", headers={"Authorization": "Bearer from-env-token"}).status_code == 200
    assert c.get("/api/v1/status", headers={"Authorization": "Bearer other"}).status_code == 401


# ------------------------------------------------------------------ 6b. auditor: PBC requests + evidence pack (trustkit.audits / export)
def test_auditor_sees_pbc_requests_and_downloads_evidence_pack_without_identities(env):
    import io
    import zipfile
    from datetime import date
    from trustkit import audits
    c = _auditor_setup(env)
    ctx = env.portal.ctx()
    audits.create_audit(ctx, "SOC2-2026", "soc2-2017", "soc2-type1", "Example Audit LLP")
    audits.add_request(ctx, "SOC2-2026", "Provide the approved policy set", date(2099, 1, 1), ["POL-01"])
    page = c.get("/auditor/audits").text
    assert "SOC2-2026" in page and "Provide the approved policy set" in page and "PBC-001" in page
    assert "Audit requests" in c.get("/auditor").text
    r = c.get("/auditor/framework/soc2-2017/export")
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
    z = zipfile.ZipFile(io.BytesIO(r.content))
    names = z.namelist()
    blob = b"\n".join(z.read(n) for n in names).decode("utf-8", errors="replace")
    salt = (env.dir / "datasets" / ".salt").read_text().strip()
    assert "README.md" in names and any(n.startswith("matrix-soc2-2017") for n in names)
    assert not [n for n in names if "_identities" in n or n.endswith(".salt")]
    assert "alice@example.com" not in blob and salt not in blob
    assert c.get("/auditor/framework/not-in-scope/export").status_code == 404
    actions = [x["action"] for x in env.portal.audit_rows()]
    assert "auditor.view_audits" in actions and "auditor.export" in actions
    emp = env.login("root@example.com")
    assert emp.get("/auditor/audits").status_code == 403 and emp.get("/auditor/framework/soc2-2017/export").status_code == 403
