import json
import subprocess
from datetime import datetime, timedelta, timezone

from trustkit import datasets

POLICY = """---
id: acceptable-use
title: Acceptable use
version: "2"
owner_role: CEO
approved_at: 2026-01-05
approved_by: ceo@example.com
evidence_for: [POL-01.M1]
---
# Acceptable use
Use company devices responsibly.
"""
DRAFT = "---\nid: draft-pol\ntitle: Draft\nversion: 1\n---\nnot approved\n"


def ev(env):
    return env.portal.ctx().store.entries()


def read_ev(env, e):
    return (env.dir / "evidence" / e["path"]).read_text(encoding="utf-8")


# ------------------------------------------------------------------ 1. admin dashboard
def test_dashboard_shows_readiness_workload_and_trend(env):
    env.add("root@example.com", "admin")
    d = env.dir
    subprocess.run(["git", "init", "-q", str(d)], check=True)
    subprocess.run(["git", "-C", str(d), "config", "user.email", "t@example.com"], check=True)
    subprocess.run(["git", "-C", str(d), "config", "user.name", "t"], check=True)
    (d / "status").mkdir(exist_ok=True)
    for i, pct in enumerate((10.0, 25.5)):
        (d / "status" / "latest.json").write_text(json.dumps(
            {"generated_at": f"2026-01-0{i + 1}T00:00:00+00:00", "frameworks": {"soc2-2017": {"readiness": pct}}}))
        env.portal.commit(f"status {i}")
    c = env.login("root@example.com")
    r = c.get("/admin")
    assert r.status_code == 200
    assert "SOC 2" in r.text or "soc2" in r.text.lower()
    assert "Head of Engineering" in r.text                       # owner workload
    assert "no-evidence" in r.text                               # nothing collected yet
    assert "25.5%" in r.text and "10.0%" in r.text               # trend from git history of status/latest.json
    assert "<polyline" in r.text
    assert "compliant" not in r.text.lower().replace("not compliant", "")


def test_dashboard_without_history_has_no_trend(env):
    env.add("root@example.com", "admin")
    r = env.login("root@example.com").get("/admin")
    assert "No status history yet" in r.text


# ------------------------------------------------------------------ 2. owner inbox
def test_owner_sees_only_matching_controls_and_uploads_evidence(env):
    env.add("olivia@example.com", "owner", owner_roles=["People Lead"])
    c = env.login("olivia@example.com")
    page = c.get("/owner").text
    assert "HR-01" in page and "IAM-01" not in page
    token = env.csrf(c, "/owner")
    secret_line = "token=ghp_" + "a" * 36
    r = c.post("/owner/upload", data={"csrf": token, "spec": "HR-01.M1", "note": "q1"},
               files={"file": ("report.txt", f"completion report\n{secret_line}\n".encode())})
    assert r.status_code == 303
    e = [x for x in ev(env) if x.get("spec") == "HR-01.M1"][0]
    assert e["source"] == "portal" and e["note"] == "q1"
    body = read_ev(env, e)
    assert "ghp_" + "a" * 36 not in body and "REDACTED" in body              # redacted before storing
    assert env.portal.ctx().store.verify() == []
    # not their control -> 403
    r = c.post("/owner/upload", data={"csrf": env.csrf(c, "/owner"), "spec": "IAM-01.M1"},
               files={"file": ("x.txt", b"x")})
    assert r.status_code == 403
    assert env.portal.db.one("SELECT COUNT(*) FROM audit_log WHERE action='evidence.upload'")[0] == 1


def test_owner_upload_rejects_bad_type_and_size(env):
    env.add("olivia@example.com", "owner", owner_roles=["People Lead"])
    env.portal.cfg.upload_max_bytes = 100
    c = env.login("olivia@example.com")
    r = c.post("/owner/upload", data={"csrf": env.csrf(c, "/owner"), "spec": "HR-01.M1"}, files={"file": ("x.exe", b"MZ")})
    assert r.status_code == 303 and not ev(env)
    r = c.post("/owner/upload", data={"csrf": env.csrf(c, "/owner"), "spec": "HR-01.M1"}, files={"file": ("x.txt", b"a" * 500)})
    assert r.status_code in (403, 413) or not ev(env)
    assert not ev(env)


def test_employee_cannot_use_owner_inbox(env):
    env.add("alice@example.com", "employee")
    assert env.login("alice@example.com").get("/owner").status_code == 403


# ------------------------------------------------------------------ 3. policies
def test_policy_ack_and_evidence_has_person_ids_not_emails(env):
    (env.dir / "policies" / "acceptable-use.md").write_text(POLICY, encoding="utf-8")
    (env.dir / "policies" / "draft.md").write_text(DRAFT, encoding="utf-8")
    env.add("alice@example.com", "employee")
    env.add("root@example.com", "admin")
    c = env.login("alice@example.com")
    page = c.get("/policies").text
    assert "Acceptable use" in page and "Draft" not in page                 # only approved policies
    assert c.get("/policies/draft-pol").status_code == 404
    assert "Use company devices" in c.get("/policies/acceptable-use").text
    r = c.post("/policies/acceptable-use/ack", data={"csrf": env.csrf(c, "/policies/acceptable-use"), "version": "2"})
    assert r.status_code == 303
    assert env.portal.db.one("SELECT COUNT(*) FROM policy_acks")[0] == 1
    # stale version is refused
    c.post("/policies/acceptable-use/ack", data={"csrf": env.csrf(c, "/policies/acceptable-use"), "version": "1"})
    assert env.portal.db.one("SELECT COUNT(*) FROM policy_acks")[0] == 1
    assert c.post("/admin/policies/record-acks", data={"csrf": env.csrf(c, "/policies/acceptable-use")}).status_code == 403
    a = env.login("root@example.com")
    assert env.post(a, "/admin/policies/record-acks", page="/admin/policies").status_code == 303
    e = [x for x in ev(env) if x.get("spec") == "POL-01.M2"][0]
    body = read_ev(env, e)
    doc = json.loads(body)
    pid = datasets.person_id(env.portal.salt, "alice@example.com")
    assert doc["acknowledgements"][0]["person_id"] == pid and doc["acknowledgements"][0]["version"] == "2"
    assert doc["acknowledgements"][0]["policy_id"] == "acceptable-use"
    assert "example.com" not in body and "@" not in body
    assert env.post(a, "/admin/policies/record-set", page="/admin/policies").status_code == 303
    m1 = [x for x in ev(env) if x.get("spec") == "POL-01.M1"][0]
    assert "@" not in read_ev(env, m1) and "acceptable-use" in read_ev(env, m1)


def test_policy_ack_each_mode_writes_evidence_automatically(env):
    from trustportal.config import PortalConfig
    env.rebuild(PortalConfig(policy_ack_evidence="each"))
    (env.dir / "policies" / "acceptable-use.md").write_text(POLICY, encoding="utf-8")
    env.add("alice@example.com", "employee")
    c = env.login("alice@example.com")
    c.post("/policies/acceptable-use/ack", data={"csrf": env.csrf(c, "/policies/acceptable-use"), "version": "2"})
    assert [x for x in ev(env) if x.get("spec") == "POL-01.M2"]


# ------------------------------------------------------------------ 4. training
def test_training_fail_then_pass_writes_dataset_and_evidence(env):
    env.add("alice@example.com", "employee")
    env.add("bob@example.com", "employee")
    c = env.login("alice@example.com")
    page = c.get("/training/security-basics").text
    assert "Security basics" in page and "answer" not in page.lower().split("<form")[1]    # no answers leaked
    r = c.post("/training/security-basics", data={"csrf": env.csrf(c, "/training/security-basics"), "q0": "0", "q1": "0"})
    assert r.status_code == 303 and r.headers["location"] == "/training/security-basics"
    assert not [x for x in ev(env) if x.get("dataset") == "training"]
    c.post("/training/security-basics", data={"csrf": env.csrf(c, "/training/security-basics"), "q0": "1", "q1": "1"})
    snaps = [x for x in ev(env) if x.get("dataset") == "training"]
    assert len(snaps) == 1 and snaps[0]["source"] == "portal"
    rows = datasets.read_snapshot(env.dir / snaps[0]["snapshot"])
    pid = datasets.person_id(env.portal.salt, "alice@example.com")
    assert rows == [{"completed_at": rows[0]["completed_at"], "module": "security-basics", "person_id": pid,
                     "score": 100, "source": "portal"}] or rows[0]["person_id"] == pid
    assert "email" not in rows[0]
    b = env.login("bob@example.com")
    b.post("/training/data-handling", data={"csrf": env.csrf(b, "/training/data-handling"), "q0": "1"})
    last = [x for x in ev(env) if x.get("dataset") == "training"][-1]
    assert last["records"] == 2                                              # complete snapshot of ALL completions
    hr = [x for x in ev(env) if x.get("spec") == "HR-01.M1"]
    assert len(hr) == 2
    summary = json.loads(read_ev(env, hr[-1]))
    assert summary["eligible_people"] == 2 and {m["module"]: m["completed"] for m in summary["modules"]} == {
        "data-handling": 1, "security-basics": 1}
    assert "@" not in read_ev(env, hr[-1])


def test_client_training_module_overrides_and_invalid_skipped(env):
    (env.dir / "training").mkdir()
    (env.dir / "training" / "custom.yaml").write_text(
        "id: custom\ntitle: Client module\nbody_md: hi\nquestions:\n  - {q: q, options: [a, b], answer: 0}\n", encoding="utf-8")
    (env.dir / "training" / "bad.yaml").write_text("id: bad\ntitle: x\nquestions: []\n", encoding="utf-8")
    env.add("alice@example.com", "employee")
    page = env.login("alice@example.com").get("/training").text
    assert "Client module" in page and "Security basics" in page and ">bad<" not in page


# ------------------------------------------------------------------ 5. access review
def _accounts(env):
    env.portal.write_dataset("accounts", "okta", [
        {"system": "okta", "email": "alice@example.com", "username": "alice@example.com", "status": "active", "is_admin": False},
        {"system": "okta", "email": "mallory@example.com", "username": "mallory", "status": "active", "is_admin": True},
        {"system": "okta", "email": "old@example.com", "username": "old", "status": "deprovisioned"},
        {"system": "github", "email": "x@example.com", "username": "xgh", "status": "active"}])


def test_access_review_campaign_end_to_end(env):
    _accounts(env)
    env.add("root@example.com", "admin")
    env.add("olivia@example.com", "owner", owner_roles=["Head of Engineering"])
    a = env.login("root@example.com")
    assert "okta" in a.get("/admin/campaigns").text
    env.post(a, "/admin/campaigns", {"system": "okta"}, page="/admin/campaigns")
    camp = env.portal.db.one("SELECT * FROM campaigns")
    assert camp["system"] == "okta"
    items = env.portal.db.q("SELECT * FROM campaign_items")
    assert len(items) == 2                                                    # deprovisioned and other systems excluded
    o = env.login("olivia@example.com")
    assert o.get(f"/reviews/{camp['id']}").status_code == 200
    # completing with undecided items is refused
    o.post(f"/reviews/{camp['id']}/complete", data={"csrf": env.csrf(o, f"/reviews/{camp['id']}")})
    assert not [x for x in ev(env) if x.get("spec") == "IAM-02.M1"]
    data = {"csrf": env.csrf(o, f"/reviews/{camp['id']}")}
    for i in items:
        data[f"d_{i['id']}"] = "revoke" if i["username"] == "mallory" else "keep"
        data[f"n_{i['id']}"] = "left the team, ask mallory@example.com" if i["username"] == "mallory" else ""
    assert o.post(f"/reviews/{camp['id']}/save", data=data).status_code == 303
    o.post(f"/reviews/{camp['id']}/complete", data={"csrf": env.csrf(o, f"/reviews/{camp['id']}")})
    e = [x for x in ev(env) if x.get("spec") == "IAM-02.M1"][0]
    doc = json.loads(read_ev(env, e))
    assert doc["campaign_id"] == camp["id"] and doc["system"] == "okta"
    assert [r["account"] for r in doc["revoke_list"]] == ["mallory"]
    assert doc["reviewer_user_ids"] == [env.portal.user_by_email("olivia@example.com")["id"]]
    assert {d["decision"] for d in doc["decisions"]} == {"keep", "revoke"}
    assert "mallory@example.com" not in read_ev(env, e) and "alice@example.com" not in read_ev(env, e)
    page = o.get(f"/reviews/{camp['id']}").text
    assert "Accounts the client must revoke" in page and "mallory" in page and "never changes any system" in page
    assert o.post(f"/reviews/{camp['id']}/save", data={"csrf": env.csrf(o, f"/reviews/{camp['id']}")}).status_code == 409


def test_reviewer_cannot_decide_their_own_account(env):
    env.portal.write_dataset("accounts", "okta", [{"system": "okta", "email": "olivia@example.com", "username": "olivia", "status": "active"}])
    env.add("root@example.com", "admin")
    env.add("olivia@example.com", "owner", owner_roles=["x"])
    a = env.login("root@example.com")
    env.post(a, "/admin/campaigns", {"system": "okta"}, page="/admin/campaigns")
    o = env.login("olivia@example.com")
    i = env.portal.db.one("SELECT id FROM campaign_items")["id"]
    o.post("/reviews/1/save", data={"csrf": env.csrf(o, "/reviews/1"), f"d_{i}": "keep"})
    assert env.portal.db.one("SELECT decision FROM campaign_items")["decision"] is None


def test_employee_cannot_see_reviews(env):
    env.add("alice@example.com", "employee")
    assert env.login("alice@example.com").get("/reviews").status_code == 403
