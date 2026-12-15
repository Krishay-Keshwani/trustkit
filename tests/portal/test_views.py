"""Read-only view models: open/done tasks, headline, nav counts."""
import types
from datetime import date, datetime, timezone


from trustkit import accessreview as ar
from trustkit import policies as kit_policies
from trustkit.status import compute
from trustportal import content, views
from trustportal.config import Deadlines, PortalConfig
from trustportal.deadlines import Due
from trustportal.views import TaskItem, my_tasks, nav_counts, status_for, tasks_for, tasks_headline
from trustportal.web import Auth

TODAY = date(2026, 12, 15)
NOT_OK = ("fail", "error", "stale", "no-evidence")


def _clock(env, y=2026, m=12, d=15, h=9):
    env.portal._clock = lambda: datetime(y, m, d, h, 0, tzinfo=timezone.utc)


def _user(env, email="emp@example.com", role="employee", created="2026-01-01T00:00:00+00:00", **kw):
    u = env.add(email, role, **kw)
    env.portal.db.run("UPDATE users SET created_at=? WHERE id=?", (created, u["id"]))
    return env.portal.db.one("SELECT * FROM users WHERE id=?", (u["id"],))


def _ack(p, uid, pid, version, ts="2026-12-15T09:00:00+00:00"):
    p.db.run("INSERT INTO policy_acks(user_id, policy_id, version, ts) VALUES (?,?,?,?)", (uid, pid, version, ts))


def _complete(p, uid, mid, score=90, ts="2026-12-15T09:00:00+00:00"):
    p.db.run("INSERT INTO training_completions(user_id, module_id, score, completed_at) VALUES (?,?,?,?)",
             (uid, mid, score, ts))


def _setup(env):
    _clock(env)
    env.approve_policy("POL-103")
    return env.portal


def _pfile(env, pid):
    return env.dir / "policies" / content.policies(env.portal)[pid]["file"]


def _item(minutes, title="T", state="later", d=date(2027, 1, 1)):
    return TaskItem("policy", "x", title, "d", minutes, Due(d, state, 30), "lbl", "/x", "act")


def test_tasks_lists_unacked_approved_policies_and_untaken_training(env):
    p = _setup(env)
    u = _user(env)
    pols = content.policies(p)
    approved = {i for i, x in pols.items() if x["approved"]}
    assert approved == {"POL-103"} and len(pols) > 1  # unapproved ones exist
    mods = content.training_modules(p)
    assert mods
    tasks, done = my_tasks(p, u, TODAY)
    assert {t.id for t in tasks if t.kind == "policy"} == {"POL-103"}
    assert {t.id for t in tasks if t.kind == "training"} == set(mods)
    assert done == []
    pol = next(t for t in tasks if t.kind == "policy")
    assert pol.detail == f"Policy, version {pols['POL-103']['version']}"
    assert pol.href == "/policies/POL-103" and pol.action == "Read and acknowledge" and pol.minutes >= 2
    tr = next(t for t in tasks if t.kind == "training")
    assert tr.href == f"/training/{tr.id}" and tr.action == "Start the course"
    assert tr.detail == f"Training, {len(mods[tr.id].questions)} questions"
    assert tr.minutes == mods[tr.id].minutes

    mid = next(iter(mods))
    _ack(p, u["id"], "POL-103", pols["POL-103"]["version"], "2026-12-14T08:00:00+00:00")
    _complete(p, u["id"], mid, 85, "2026-12-15T08:00:00+00:00")
    tasks, done = my_tasks(p, u, TODAY)
    assert not [t for t in tasks if t.kind == "policy"]
    assert mid not in {t.id for t in tasks}
    assert [d["detail"] for d in done] == ["passed with 85%", f"version {pols['POL-103']['version']} acknowledged"]
    assert done[0]["title"] == mods[mid].title and done[1]["title"] == pols["POL-103"]["title"]
    assert done[0]["at"] == "2026-12-15T08:00:00+00:00"


def test_done_only_this_calendar_year(env):
    p = _setup(env)
    u = _user(env)
    v = content.policies(p)["POL-103"]["version"]
    _ack(p, u["id"], "POL-103", v, "2025-12-31T23:00:00+00:00")
    _, done = my_tasks(p, u, TODAY)
    assert done == []


def test_new_version_reappears_with_deadline_from_its_approval(env):
    p = _setup(env)
    u = _user(env)
    _ack(p, u["id"], "POL-103", content.policies(p)["POL-103"]["version"])
    tasks, _ = my_tasks(p, u, TODAY)
    assert "POL-103" not in {t.id for t in tasks}
    f = _pfile(env, "POL-103")
    f.write_text(kit_policies.set_front_matter(f.read_text(encoding="utf-8"),
                                               {"version": "1.1", "approved_at": "2026-12-10"}), encoding="utf-8")
    tasks, done = my_tasks(p, u, TODAY)
    t = next(t for t in tasks if t.id == "POL-103")
    assert t.due.date == date(2027, 1, 9)
    assert t.detail == "Policy, version 1.1"
    assert done == []  # done lists acknowledgements of the current version only; v1.0's ack no longer counts


def test_new_joiner_gets_full_window(env):
    p = _setup(env)
    f = _pfile(env, "POL-103")
    f.write_text(kit_policies.set_front_matter(f.read_text(encoding="utf-8"), {"approved_at": "2026-01-01"}),
                 encoding="utf-8")
    u = _user(env, created="2026-12-14T10:00:00+00:00")
    tasks, _ = my_tasks(p, u, TODAY)
    t = next(t for t in tasks if t.id == "POL-103")
    assert t.label == "Due 13 Jan"


def test_order_overdue_first_then_date(env):
    p = _setup(env)
    for pid in ("POL-101", "POL-102"):
        env.approve_policy(pid)
    u = _user(env, created="2026-11-01T00:00:00+00:00")
    # spread the approval dates so policies land in different states
    dates = {"POL-101": "2026-10-01", "POL-102": "2026-11-20", "POL-103": "2026-12-14"}
    for pid, ad in dates.items():
        f = _pfile(env, pid)
        f.write_text(kit_policies.set_front_matter(f.read_text(encoding="utf-8"), {"approved_at": ad}),
                     encoding="utf-8")
    tasks, _ = my_tasks(p, u, TODAY)
    assert len(tasks) >= 4
    rank = {"overdue": 0, "soon": 1, "later": 2}
    states = [rank[t.due.state] for t in tasks]
    assert states == sorted(states)
    # POL-101 overdue, POL-102 approved 25 days ago -> due in 5 days ("soon"), the rest later
    assert [t.due.state for t in tasks] == ["overdue", "soon"] + ["later"] * (len(tasks) - 2)
    assert [t.id for t in tasks[:2]] == ["POL-101", "POL-102"]
    for s in rank:
        ds = [(t.due.date, t.title) for t in tasks if t.due.state == s]
        assert ds == sorted(ds)


def test_headline_rules():
    assert tasks_headline([]) == "Nothing to do. You're up to date."
    assert tasks_headline([_item(7)]) == "One thing to do, about 7 minutes."
    assert tasks_headline([_item(0)]) == "One thing to do, about 1 minute."
    assert tasks_headline([_item(4)] * 3) == "Three things to do, about 10 minutes in all."   # 12 -> 10
    assert tasks_headline([_item(5)] * 2) == "Two things to do, about 10 minutes in all."    # 10 stays 10
    assert tasks_headline([_item(3), _item(3), _item(3), _item(4)]) == "Four things to do, about 15 minutes in all."  # 13 -> 15
    assert tasks_headline([_item(2), _item(2)]) == "Two things to do, about 4 minutes in all."
    assert tasks_headline([_item(1)] * 9).startswith("Nine things")
    h = tasks_headline([_item(1)] * 12)
    assert h.startswith("12 things to do") and h == "12 things to do, about 10 minutes in all."


def test_per_client_deadline_setting_changes_due_date(env):
    p = _setup(env)
    u = _user(env, created="2026-01-01T00:00:00+00:00")
    t30 = next(t for t in my_tasks(p, u, TODAY)[0] if t.id == "POL-103")
    env.rebuild(PortalConfig(deadlines=Deadlines(policy_days=14)))
    p2 = env.portal
    p2._clock = lambda: datetime(2026, 12, 15, 9, 0, tzinfo=timezone.utc)
    u2 = p2.db.one("SELECT * FROM users WHERE id=?", (u["id"],))
    t14 = next(t for t in my_tasks(p2, u2, TODAY)[0] if t.id == "POL-103")
    assert (t30.due.date - t14.due.date).days == 16


def _fake_request(p, user):
    return types.SimpleNamespace(app=types.SimpleNamespace(state=types.SimpleNamespace(portal=p)),
                                 state=types.SimpleNamespace(auth=Auth(user, None)))


def test_views_do_not_write(env):
    p = _setup(env)
    u = _user(env)
    o = _user(env, "own@example.com", "owner", owner_roles=["CEO"])
    before = (p.db.one("SELECT COUNT(*) FROM audit_log")[0], p.ctx().store.head(),
              p.db.one("SELECT COUNT(*) FROM policy_acks")[0])
    my_tasks(p, u, TODAY)
    nav_counts(_fake_request(p, u))
    nav_counts(_fake_request(p, o))
    after = (p.db.one("SELECT COUNT(*) FROM audit_log")[0], p.ctx().store.head(),
             p.db.one("SELECT COUNT(*) FROM policy_acks")[0])
    assert before == after


def test_status_for_caches_per_request(env, monkeypatch):
    p = _setup(env)
    u = _user(env, "adm@example.com", "admin")
    calls = []
    real = views.compute
    monkeypatch.setattr(views, "compute", lambda *a, **k: calls.append(1) or real(*a, **k))
    req = _fake_request(p, u)
    assert status_for(req) is status_for(req)
    assert len(calls) == 1


def _campaign(p, cid, role, status="open", decided=1, total=3):
    items = [ar.Item(n=i + 1, decision="keep" if i < decided else None) for i in range(total)]
    ar.save_campaign(p.ctx(), ar.Campaign(id=cid, system="okta", reviewer_role=role, status=status,
                                          created_at="2026-12-01T00:00:00+00:00", items=items))


def test_nav_counts_by_role(env, monkeypatch):
    p = _setup(env)
    c = p.ctx()
    roles = sorted({x.owner_role for x in c.catalog.controls_for(c.program.frameworks)})
    mine, other = roles[0], roles[-1]
    assert mine != other
    emp = _user(env, "emp@example.com", "employee")
    own = _user(env, "own@example.com", "owner", owner_roles=[mine])
    adm = _user(env, "adm@example.com", "admin")
    _campaign(p, "c-mine", mine, decided=1, total=3)            # 2 undecided, owner may review
    _campaign(p, "c-other", other, decided=0, total=4)          # 4 undecided, owner may not
    _campaign(p, "c-done", mine, status="completed", decided=0, total=5)  # completed: ignored

    def boom(*a, **k):
        raise AssertionError("compute must not run for employees")
    real = views.compute
    monkeypatch.setattr(views, "compute", boom)
    n = nav_counts(_fake_request(p, emp))
    assert set(n) == {"tasks"} and n["tasks"] == len(my_tasks(p, emp, p.now().date())[0]) > 0

    monkeypatch.setattr(views, "compute", real)
    st = compute(c.catalog, c.program, c.store.entries(), now=p.now())
    n = nav_counts(_fake_request(p, own))
    mine_ctls = [x for x in c.catalog.controls_for(c.program.frameworks) if x.owner_role.lower() == mine.lower()]
    assert set(n) == {"tasks", "controls", "reviews"}
    assert n["controls"] == sum(1 for x in mine_ctls if st["controls"][x.id]["status"] in NOT_OK)
    assert n["reviews"] == 2
    n = nav_counts(_fake_request(p, adm))
    all_ctls = c.catalog.controls_for(c.program.frameworks)
    assert n["controls"] == sum(1 for x in all_ctls if st["controls"][x.id]["status"] in NOT_OK)
    assert n["reviews"] == 6


def test_nav_counts_roles_without_staff_keys(env):
    p = _setup(env)
    aud = _user(env, "aud@example.com", "auditor")
    assert nav_counts(_fake_request(p, aud)) == {}


def test_nav_counts_without_auth_is_empty(env):
    p = _setup(env)
    req = _fake_request(p, None)
    del req.state.auth
    assert nav_counts(req) == {}
    req.state.auth = None
    assert nav_counts(req) == {}


def test_tasks_for_cached_and_shared_with_nav_counts(env, monkeypatch):
    p = _setup(env)
    u = _user(env)
    calls = []
    real = views.my_tasks
    monkeypatch.setattr(views, "my_tasks", lambda *a, **k: calls.append(a[2]) or real(*a, **k))
    req = _fake_request(p, u)
    n = nav_counts(req)
    t = tasks_for(req)
    assert tasks_for(req) is t
    assert len(calls) == 1 and calls[0] == p.now().date()
    assert n["tasks"] == len(t[0]) > 0


def test_compute_runs_once_per_request_for_owner(env, monkeypatch):
    p = _setup(env)
    c = p.ctx()
    role = sorted({x.owner_role for x in c.catalog.controls_for(c.program.frameworks)})[0]
    own = _user(env, "own@example.com", "owner", owner_roles=[role])
    calls = []
    real = views.compute
    monkeypatch.setattr(views, "compute", lambda *a, **k: calls.append(1) or real(*a, **k))
    req = _fake_request(p, own)
    status_for(req)
    nav_counts(req)
    status_for(req)
    assert len(calls) == 1
    assert views.ctx_for(req) is views.ctx_for(req)


def test_bad_user_date_skips_items_and_logs_ids_only(env, caplog):
    p = _setup(env)
    u = _user(env, "secret.person@example.com", created="garbage")
    with caplog.at_level("WARNING", logger="trustportal.views"):
        tasks, done = my_tasks(p, u, TODAY)
    assert tasks == [] and done == []
    msgs = " ".join(r.getMessage() for r in caplog.records)
    assert "POL-103" in msgs and "secret.person" not in msgs and "example.com" not in msgs
    assert nav_counts(_fake_request(p, u)) == {"tasks": 0}


def test_nav_counts_cached_on_request(env):
    p = _setup(env)
    u = _user(env)
    req = _fake_request(p, u)
    assert nav_counts(req) is nav_counts(req)


def test_non_string_user_date_is_skipped_not_fatal(env):
    p = _setup(env)
    u = _user(env, "typed@example.com")
    tasks, done = my_tasks(p, {**u, "created_at": None}, TODAY)           # TypeError, not ValueError
    assert tasks == [] and done == []
