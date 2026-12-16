import json
import subprocess
from datetime import datetime, timedelta, timezone

from trustkit import datasets

from trustkit import content as tk_content
from trustportal import views as tk_views

PID = "POL-103"          # shipped template: Acceptable Use Policy (evidence_for POL-01.M1, POL-01.M2)


def _correct(mod, wrong: bool = False) -> dict:
    """Form answers for a platform training module: all correct (or all wrong)."""
    out = {}
    for i, q in enumerate(mod.questions):
        out[f"q{i}"] = str((q.answer + 1) % len(q.options) if wrong else q.answer)
    return out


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
    today = datetime.now(timezone.utc)
    # a reading 45 days old (outside the 30-day window) and two inside it
    for age, pct in ((45, 3.0), (20, 10.0), (10, 25.5)):
        (d / "status" / "latest.json").write_text(json.dumps(
            {"generated_at": (today - timedelta(days=age)).isoformat(), "frameworks": {"soc2-2017": {"readiness": pct}}}))
        env.portal.commit(f"status {age}")
    c = env.login("root@example.com")
    r = c.get("/admin")
    assert r.status_code == 200
    assert "SOC 2" in r.text or "soc2" in r.text.lower()
    assert "Head of Engineering" in r.text                       # owner workload
    assert "need evidence" in r.text                             # nothing collected yet
    # change vs the oldest reading inside 30 days (not the 45-day-old one), dated: from git history of status/latest.json
    since = tk_views.date_text(today - timedelta(days=20))
    assert f"Down 10 points</b> since {since}" in r.text
    assert "Readings (2)" in r.text and "Readings (3)" not in r.text                 # the 45-day-old reading is not listed
    assert f"since {tk_views.date_text(today - timedelta(days=45))}" not in r.text
    assert "compliant" not in r.text.lower().replace("not compliant", "")


def test_dashboard_without_history_has_no_trend(env):
    env.add("root@example.com", "admin")
    r = env.login("root@example.com").get("/admin")
    assert "No history yet" in r.text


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
def test_policy_ack_uses_trustkit_and_evidence_has_person_ids_not_emails(env):
    pol = env.approve_policy(PID)
    ver = pol.meta.version
    env.add("alice@example.com", "employee")
    env.add("root@example.com", "admin")
    c = env.login("alice@example.com")
    page = c.get("/policies").text
    assert "Acceptable Use Policy" in page and "Access Control Policy" not in page          # only approved policies
    assert c.get("/policies/POL-101").status_code == 404                                    # unapproved template
    assert "Acceptable Use Policy" in c.get(f"/policies/{PID}").text
    r = c.post(f"/policies/{PID}/ack", data={"csrf": env.csrf(c, f"/policies/{PID}"), "version": ver})
    assert r.status_code == 303
    assert env.portal.db.one("SELECT COUNT(*) FROM policy_acks")[0] == 1
    c.post(f"/policies/{PID}/ack", data={"csrf": env.csrf(c, f"/policies/{PID}"), "version": "0.0"})   # stale version refused
    assert env.portal.db.one("SELECT COUNT(*) FROM policy_acks")[0] == 1
    assert c.post("/admin/policies/record-acks", data={"csrf": env.csrf(c, f"/policies/{PID}")}).status_code == 403
    assert not (env.dir / "policies" / "acknowledgements.jsonl").exists()                   # manual mode: nothing yet
    a = env.login("root@example.com")
    assert env.post(a, "/admin/policies/record-acks", page="/admin/policies").status_code == 303
    e = [x for x in ev(env) if x.get("spec") == "POL-01.M2" and x["path"].endswith("policy-acknowledgements.csv")][0]
    body = read_ev(env, e)
    pid = datasets.person_id(env.portal.salt, "alice@example.com")
    assert f"{PID},{ver},{pid}," in body
    assert "example.com" not in body and "@" not in body
    log = (env.dir / "policies" / "acknowledgements.jsonl").read_text(encoding="utf-8")
    assert pid in log and "@" not in log
    assert env.post(a, "/admin/policies/record-set", page="/admin/policies").status_code == 303
    m1 = [x for x in ev(env) if x["path"].endswith("policy-set.json")][0]
    assert "@" not in read_ev(env, m1) and PID in read_ev(env, m1)


def test_policy_ack_each_mode_writes_evidence_automatically(env):
    from trustportal.config import PortalConfig
    env.rebuild(PortalConfig(policy_ack_evidence="each"))
    ver = env.approve_policy(PID).meta.version
    env.add("alice@example.com", "employee")
    c = env.login("alice@example.com")
    c.post(f"/policies/{PID}/ack", data={"csrf": env.csrf(c, f"/policies/{PID}"), "version": ver})
    assert [x for x in ev(env) if x.get("spec") == "POL-01.M2" and x["path"].endswith("policy-acknowledgements.csv")]


def test_superseded_version_acks_reach_client_log_with_real_times(env):
    from trustkit import policies
    ver = env.approve_policy(PID).meta.version
    env.add("alice@example.com", "employee")
    env.add("bob@example.com", "employee")
    env.add("root@example.com", "admin")
    c = env.login("alice@example.com")
    c.post(f"/policies/{PID}/ack", data={"csrf": env.csrf(c, f"/policies/{PID}"), "version": ver})
    alice_ts = env.portal.db.one("SELECT ts FROM policy_acks")[0]
    pol = policies.find_policy(env.dir, PID)                                    # policy revised after Alice acked
    pol.path.write_text(policies.set_front_matter(pol.text, {"version": "1.1"}), encoding="utf-8", newline="")
    b = env.login("bob@example.com")
    b.post(f"/policies/{PID}/ack", data={"csrf": env.csrf(b, f"/policies/{PID}"), "version": "1.1"})
    a = env.login("root@example.com")
    assert env.post(a, "/admin/policies/record-acks", page="/admin/policies").status_code == 303
    log = [json.loads(l) for l in (env.dir / "policies" / "acknowledgements.jsonl").read_text(encoding="utf-8").splitlines()]
    alice = datasets.person_id(env.portal.salt, "alice@example.com")
    bob = datasets.person_id(env.portal.salt, "bob@example.com")
    got = {(r["person_id"], r["version"], r["acknowledged_at"]) for r in log}
    assert (alice, ver, alice_ts) in got and any(p == bob and v == "1.1" for p, v, _ in got)
    assert "@" not in (env.dir / "policies" / "acknowledgements.jsonl").read_text(encoding="utf-8")


def test_stale_ack_row_skips_that_policy_instead_of_failing(env, caplog):
    """A policy rolled back after acknowledgements (its acks name a version newer than the current one) used to make
    'Record acknowledgements' raise ValueError -> 500 on every press. Now that policy is skipped and named; the other
    policies' evidence is still recorded."""
    from trustkit import policies
    ver = env.approve_policy(PID).meta.version
    env.approve_policy("POL-102")
    env.add("alice@example.com", "employee")
    env.add("root@example.com", "admin")
    c = env.login("alice@example.com")
    for pid in (PID, "POL-102"):
        v = policies.find_policy(env.dir, pid).meta.version
        assert c.post(f"/policies/{pid}/ack", data={"csrf": env.csrf(c, f"/policies/{pid}"), "version": v}).status_code == 303
    pol = policies.find_policy(env.dir, PID)                                     # rolled back below the acked version
    pol.path.write_text(policies.set_front_matter(pol.text, {"version": "0.9"}), encoding="utf-8", newline="")
    a = env.login("root@example.com")
    with caplog.at_level("WARNING", logger="trustportal.policies"):
        r = env.post(a, "/admin/policies/record-acks", page="/admin/policies")
    assert r.status_code == 303
    page = a.get("/admin/policies").text
    assert "recorded for POL-01.M2" in page and f"Skipped {PID}" in page
    log = (env.dir / "policies" / "acknowledgements.jsonl").read_text(encoding="utf-8")
    assert '"POL-102"' in log or "POL-102" in log                                # the healthy policy was recorded
    assert any(PID in rec.getMessage() for rec in caplog.records)
    assert "@" not in caplog.text                                               # no emails in the log
    assert ver != "0.9"


def test_stale_ack_row_in_each_mode_does_not_break_acknowledging(env):
    """policy_ack_evidence: each records evidence on every acknowledgement: a stale row must not turn the employee's own
    acknowledgement into a 500 (the acknowledgement itself is stored)."""
    from trustkit import policies
    from trustportal.config import PortalConfig
    env.rebuild(PortalConfig(policy_ack_evidence="each"))
    env.approve_policy(PID)
    env.add("alice@example.com", "employee")
    env.add("bob@example.com", "employee")
    c = env.login("alice@example.com")
    v = policies.find_policy(env.dir, PID).meta.version
    c.post(f"/policies/{PID}/ack", data={"csrf": env.csrf(c, f"/policies/{PID}"), "version": v})
    pol = policies.find_policy(env.dir, PID)
    pol.path.write_text(policies.set_front_matter(pol.text, {"version": "0.9"}), encoding="utf-8", newline="")
    b = env.login("bob@example.com")
    r = b.post(f"/policies/{PID}/ack", data={"csrf": env.csrf(b, f"/policies/{PID}"), "version": "0.9"})
    assert r.status_code == 303
    assert env.portal.db.one("SELECT COUNT(*) FROM policy_acks")[0] == 2


# ------------------------------------------------------------------ 4. training
def test_training_fail_then_pass_writes_dataset_and_evidence(env):
    mods = tk_content.load_training()
    m1, m2 = mods["security-awareness"], mods["incident-reporting"]
    env.add("alice@example.com", "employee")
    env.add("bob@example.com", "employee")
    c = env.login("alice@example.com")
    page = c.get("/training/security-awareness").text
    assert m1.title in page and "answer" not in page.lower().split("<form")[1]               # no answers leaked
    r = c.post("/training/security-awareness", data={"csrf": env.csrf(c, "/training/security-awareness"), **_correct(m1, wrong=True)})
    assert r.status_code == 303 and r.headers["location"] == "/training/security-awareness"
    assert not [x for x in ev(env) if x.get("dataset") == "training"]
    c.post("/training/security-awareness", data={"csrf": env.csrf(c, "/training/security-awareness"), **_correct(m1)})
    snaps = [x for x in ev(env) if x.get("dataset") == "training"]
    assert len(snaps) == 1 and snaps[0]["source"] == "portal"
    rows = datasets.read_snapshot(env.dir / snaps[0]["snapshot"])
    pid = datasets.person_id(env.portal.salt, "alice@example.com")
    assert len(rows) == 1 and rows[0]["person_id"] == pid and rows[0]["module"] == "security-awareness" and rows[0]["score"] == 100
    assert "email" not in rows[0]
    b = env.login("bob@example.com")
    b.post("/training/incident-reporting", data={"csrf": env.csrf(b, "/training/incident-reporting"), **_correct(m2)})
    last = [x for x in ev(env) if x.get("dataset") == "training"][-1]
    assert last["records"] == 2                                                              # complete snapshot of ALL completions
    hr = [x for x in ev(env) if x.get("spec") == "HR-01.M1" and x["path"].endswith("training-completion-report.json")]
    assert len(hr) == 2
    summary = json.loads(read_ev(env, hr[-1]))
    done = {m["module"]: m["completed"] for m in summary["modules"]}
    assert summary["eligible_people"] == 2 and done["security-awareness"] == 1 and done["incident-reporting"] == 1
    assert "@" not in read_ev(env, hr[-1])


def test_training_pass_score_threshold_from_module(env):
    m = tk_content.load_training()["security-awareness"]
    need = m.pass_score
    env.add("alice@example.com", "employee")
    c = env.login("alice@example.com")
    n = len(m.questions)
    right = next(r for r in range(n + 1) if round(100 * r / n) >= need)      # fewest correct answers that pass
    ans = _correct(m)
    for i in range(right, len(m.questions)):                          # make the rest wrong
        ans[f"q{i}"] = str((m.questions[i].answer + 1) % len(m.questions[i].options))
    c.post("/training/security-awareness", data={"csrf": env.csrf(c, "/training/security-awareness"), **ans})
    assert env.portal.db.one("SELECT COUNT(*) FROM training_completions")[0] == 1
    if right > 0:                                                     # one fewer correct answer must fail
        c2 = env.login("alice@example.com")
        env.portal.db.run("DELETE FROM training_completions")
        ans[f"q{right - 1}"] = str((m.questions[right - 1].answer + 1) % len(m.questions[right - 1].options))
        c2.post("/training/security-awareness", data={"csrf": env.csrf(c2, "/training/security-awareness"), **ans})
        assert env.portal.db.one("SELECT COUNT(*) FROM training_completions")[0] == 0


def test_client_training_module_overrides_and_invalid_skipped(env):
    import yaml
    base = tk_content.load_training()["security-awareness"].model_dump()
    (env.dir / "training").mkdir()
    (env.dir / "training" / "custom.yaml").write_text(yaml.safe_dump({**base, "id": "custom", "title": "Client module"}), encoding="utf-8")
    (env.dir / "training" / "bad.yaml").write_text("id: bad\ntitle: x\nquestions: []\n", encoding="utf-8")
    env.add("alice@example.com", "employee")
    page = env.login("alice@example.com").get("/training").text
    assert "Client module" in page and base["title"] in page and ">bad<" not in page


# ------------------------------------------------------------------ 5. access review
def _accounts(env):
    env.portal.write_dataset("accounts", "okta", [
        {"system": "okta", "email": "alice@example.com", "username": "alice@example.com", "status": "active", "is_admin": False},
        {"system": "okta", "email": "mallory@example.com", "username": "mallory", "status": "active", "is_admin": True},
        {"system": "okta", "email": "old@example.com", "username": "old", "status": "deprovisioned"},
        {"system": "github", "email": "x@example.com", "username": "xgh", "status": "active"}])


def test_access_review_campaign_uses_trustkit_accessreview_end_to_end(env):
    from trustkit import accessreview as ar
    _accounts(env)
    env.add("root@example.com", "admin")
    env.add("olivia@example.com", "owner", owner_roles=["Head of Engineering"])
    env.add("other@example.com", "owner", owner_roles=["Finance Lead"])
    a = env.login("root@example.com")
    assert "okta" in a.get("/admin/campaigns").text
    env.post(a, "/admin/campaigns", {"system": "okta"}, page="/admin/campaigns")
    camps = ar.list_campaigns(env.portal.ctx())
    assert len(camps) == 1 and camps[0].system == "okta" and camps[0].reviewer_role == "Head of Engineering"
    cid = camps[0].id
    assert len(camps[0].items) == 2                                           # deprovisioned and other systems excluded
    assert all("@" not in (i.username or "") or i.username.startswith("a***") for i in camps[0].items)
    assert env.login("other@example.com").get(f"/reviews/{cid}").status_code == 403        # wrong reviewer role
    o = env.login("olivia@example.com")
    assert o.get(f"/reviews/{cid}").status_code == 200
    # completing with undecided items is refused
    o.post(f"/reviews/{cid}/complete", data={"csrf": env.csrf(o, f"/reviews/{cid}")})
    assert not [x for x in ev(env) if x.get("spec") == "IAM-02.M1"]
    data = {"csrf": env.csrf(o, f"/reviews/{cid}")}
    for i in ar.load_campaign(env.portal.ctx(), cid).items:
        data[f"d_{i.n}"] = "revoke" if i.username == "mallory" else "keep"
        data[f"n_{i.n}"] = "left the team, ask mallory@example.com" if i.username == "mallory" else ""
    assert o.post(f"/reviews/{cid}/save", data=data).status_code == 303
    o.post(f"/reviews/{cid}/complete", data={"csrf": env.csrf(o, f"/reviews/{cid}")})
    e = [x for x in ev(env) if x.get("spec") == "IAM-02.M1"][0]
    doc = json.loads(read_ev(env, e))
    assert doc["campaign"] == cid and doc["system"] == "okta" and doc["accounts_reviewed"] == 2
    assert [r["username"] for r in doc["revoke_list"]] == ["mallory"]
    assert {d["decision"] for d in doc["decisions"]} == {"keep", "revoke"}
    assert "mallory@example.com" not in read_ev(env, e) and "alice@example.com" not in read_ev(env, e)
    done = ar.load_campaign(env.portal.ctx(), cid)
    assert done.status == "completed" and done.evidence_id == e["id"]
    page = o.get(f"/reviews/{cid}").text
    assert "Accounts the client must revoke" in page and "mallory" in page and "never changes any system" in page
    assert o.post(f"/reviews/{cid}/save", data={"csrf": env.csrf(o, f"/reviews/{cid}")}).status_code == 409
    actions = [r["action"] for r in env.portal.audit_rows()]
    assert {"access_review.create", "access_review.decide", "access_review.complete"} <= set(actions)
    assert env.dir.joinpath("campaigns", f"{cid}.yaml").exists()


def test_reviewer_cannot_decide_their_own_account(env):
    from trustkit import accessreview as ar
    env.portal.write_dataset("accounts", "okta", [{"system": "okta", "email": "olivia@example.com", "username": "olivia", "status": "active"}])
    env.add("root@example.com", "admin")
    env.add("olivia@example.com", "owner", owner_roles=["Head of Engineering"])
    a = env.login("root@example.com")
    env.post(a, "/admin/campaigns", {"system": "okta"}, page="/admin/campaigns")
    cid = ar.list_campaigns(env.portal.ctx())[0].id
    o = env.login("olivia@example.com")
    assert "your own access" in o.get(f"/reviews/{cid}").text
    o.post(f"/reviews/{cid}/save", data={"csrf": env.csrf(o, f"/reviews/{cid}"), "d_1": "keep"})
    assert ar.load_campaign(env.portal.ctx(), cid).items[0].decision is None


def test_campaign_requires_accounts_dataset_and_unknown_campaign_404(env):
    env.add("root@example.com", "admin")
    a = env.login("root@example.com")
    r = env.post(a, "/admin/campaigns", {"system": "okta"}, page="/admin/campaigns")
    assert r.status_code == 303
    assert a.get("/reviews/AR-nope").status_code == 404 and a.get("/reviews/..%2f..%2fprogram").status_code == 404


def test_employee_cannot_see_reviews(env):
    env.add("alice@example.com", "employee")
    assert env.login("alice@example.com").get("/reviews").status_code == 403
