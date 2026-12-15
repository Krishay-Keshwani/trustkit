"""Read-only view models: open/done tasks, headline, nav counts."""
import types
from datetime import date, datetime, timezone

from markupsafe import Markup


from trustkit import accessreview as ar
from trustkit import policies as kit_policies
from trustkit.models import Program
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


# ------------------------------------------------------------------ owner_rows (My controls)
def _ev(seq, day, **kw):
    return {"seq": seq, "id": f"EV-{seq:06d}", "collected_at": f"2026-12-{day:02d}T08:00:00+00:00", **kw}


DEVICES = {"dataset": "devices"}                     # makes the device checks applicable (they need that dataset)
A1, A2 = "sql.devices.unencrypted", "sql.devices.stale_checkin_14d"      # END-01.A1 / END-01.A2, Head of IT


def _fail(seq, day, check=A1, result="fail"):
    return _ev(seq, day, check=check, result=result, source="sql")


def _pass(seq, day, check=A1):
    return _fail(seq, day, check, "pass")


def _owner_rows(env, entries, roles=("Head of IT",), program=None):
    """owner_rows for a Head of IT owner over a hand-built evidence list (the store is replaced, nothing is written)."""
    _clock(env)
    p = env.portal
    owner = _user(env, "own@example.com", "owner", owner_roles=list(roles))
    c = p.ctx()
    prog = Program.model_validate({**c.program.model_dump(), **program}) if program else c.program
    ctx = types.SimpleNamespace(catalog=c.catalog, program=prog,
                                store=types.SimpleNamespace(entries=lambda: entries))
    st = compute(c.catalog, prog, entries, now=p.now())
    return views.owner_rows(p, Auth(owner, None), st, ctx), st


def _end01(rows):
    return next(r for r in rows if r["id"] == "END-01")


def test_owner_rows_first_failed_and_last_evidence(env):
    # pass, fail, fail -> failing since the FIRST of the two fails; last evidence is the newest entry
    rows, st = _owner_rows(env, [_ev(1, 1, **DEVICES), _pass(2, 2), _fail(3, 3), _fail(4, 4)])
    r = _end01(rows)
    assert st["controls"]["END-01"]["status"] == "fail"
    assert r["first_failed"] == "2026-12-03T08:00:00+00:00"
    assert r["last_evidence"] == {"id": "EV-000004", "collected_at": "2026-12-04T08:00:00+00:00"}
    assert {"id", "title", "statement", "status", "frequency", "owner_role", "specs"} <= set(r)   # existing keys kept
    assert [s["id"] for s in r["specs"]][:2] == ["END-01.A1", "END-01.A2"]

    # fail, pass -> passing again: no failing-since date
    rows, _ = _owner_rows(env, [_ev(1, 1, **DEVICES), _fail(2, 2), _pass(3, 3)])
    r = _end01(rows)
    assert r["first_failed"] is None and r["last_evidence"]["id"] == "EV-000003"


def test_owner_rows_failing_run_edge_cases(env):
    # an older failure that was fixed does not count; only the trailing run does
    rows, _ = _owner_rows(env, [_ev(1, 1, **DEVICES), _fail(2, 2), _pass(3, 3), _fail(4, 5), _fail(5, 6)])
    assert _end01(rows)["first_failed"] == "2026-12-05T08:00:00+00:00"
    # 'could not run' is not a pass either
    rows, _ = _owner_rows(env, [_ev(1, 1, **DEVICES), _pass(2, 2), _fail(3, 3, result="error"), _fail(4, 4)])
    assert _end01(rows)["first_failed"] == "2026-12-03T08:00:00+00:00"
    # two checks: another check's later pass does not restart the clock of the one that keeps failing
    rows, _ = _owner_rows(env, [_ev(1, 1, **DEVICES), _fail(2, 2), _pass(3, 3, A2), _fail(4, 4)])
    assert _end01(rows)["first_failed"] == "2026-12-02T08:00:00+00:00"
    # the earliest of the checks that are failing now
    rows, _ = _owner_rows(env, [_ev(1, 1, **DEVICES), _fail(2, 2), _fail(3, 3, A2), _fail(4, 4)])
    assert _end01(rows)["first_failed"] == "2026-12-02T08:00:00+00:00"
    # no automated evidence at all: nothing failing; a manual upload is still the last evidence
    rows, _ = _owner_rows(env, [_ev(1, 1, **DEVICES), _ev(2, 7, spec="END-01.M1", source="portal")])
    r = _end01(rows)
    assert r["first_failed"] is None and r["last_evidence"] == {"id": "EV-000002", "collected_at": "2026-12-07T08:00:00+00:00"}
    # a control with no evidence of any kind
    rows, _ = _owner_rows(env, [])
    assert all(r["last_evidence"] is None and r["first_failed"] is None for r in rows)
    # a manual upload between failures does not break the run
    rows, _ = _owner_rows(env, [_ev(1, 1, **DEVICES), _fail(2, 2), _ev(3, 3, spec="END-01.M1", source="portal"), _fail(4, 4)])
    assert _end01(rows)["first_failed"] == "2026-12-02T08:00:00+00:00"


def test_first_failed_ignores_entries_that_status_does_not_judge(env):
    # an SQL check that is n/a (its dataset is absent) has failing entries but no failing spec: no date
    rows, st = _owner_rows(env, [_fail(1, 1), _fail(2, 2)])
    assert st["controls"]["END-01"]["specs"]["END-01.A1"]["status"] == "n/a"
    assert _end01(rows)["first_failed"] is None


AWS = {"systems": {"aws": {"profile": "p", "account_id": "1"}},
       "zones": [{"id": "eu", "name": "EU", "systems": {"aws": {"profile": "q", "account_id": "2"}}},
                 {"id": "gh", "name": "GH", "systems": {"github": {"org": "o", "token_env": "T"}}}]}
TRAIL = "aws.cloudtrail.multi_region"


def _aws(seq, day, zone, result="fail", check=TRAIL):
    return _ev(seq, day, check=check, result=result, zone=zone, source="cli")


def _log01(rows):
    return next(r for r in rows if r["id"] == "LOG-01")


def test_first_failed_ghost_and_inapplicable_zones_do_not_set_an_earlier_date(env):
    eng = ("Head of Engineering",)
    # 'ghost' is not a zone of the program; 'gh' has no AWS: status never looks at their entries
    rows, st = _owner_rows(env, [_aws(1, 1, "ghost"), _aws(2, 2, "gh"), _aws(3, 6, "main")], eng, AWS)
    assert st["controls"]["LOG-01"]["status"] == "fail"
    assert _log01(rows)["first_failed"] == "2026-12-06T08:00:00+00:00"


def test_first_failed_is_per_failing_zone(env):
    eng = ("Head of Engineering",)
    # main passes now (its old failure is over); eu has been failing since day 13
    rows, st = _owner_rows(env, [_aws(1, 8, "main"), _aws(2, 12, "main", "pass"), _aws(3, 13, "eu")], eng, AWS)
    assert st["controls"]["LOG-01"]["specs"]["LOG-01.A1"]["zones"] == {"main": "pass", "eu": "fail"}
    assert _log01(rows)["first_failed"] == "2026-12-13T08:00:00+00:00"
    # both zones failing: the earlier run wins; a later pass in the OTHER zone does not restart it
    rows, _ = _owner_rows(env, [_aws(1, 2, "main"), _aws(2, 3, "eu"), _aws(3, 5, "eu", "pass"), _aws(4, 6, "eu")], eng, AWS)
    assert _log01(rows)["first_failed"] == "2026-12-02T08:00:00+00:00"
    # a zone that only errors counts too
    rows, _ = _owner_rows(env, [_aws(1, 2, "main", "pass"), _aws(2, 3, "eu", "error"), _aws(3, 4, "eu")], eng, AWS)
    assert _log01(rows)["first_failed"] == "2026-12-03T08:00:00+00:00"


def test_owner_rows_scope_and_real_order(env):
    rows, st = _owner_rows(env, [_ev(1, 1, **DEVICES), _fail(2, 2)])
    assert any(r["id"] == "END-01" and r["status"] == "fail" for r in rows)
    assert rows[0]["id"] == "END-01"                                                   # the failing control leads
    assert [r["status"] for r in rows] == sorted((r["status"] for r in rows), key=lambda t: views.OWNER_RANK.get(t, 6))
    assert {r["owner_role"] for r in rows} == {"Head of IT"}
    rows, _ = _owner_rows(env, [], roles=("No Such Role",))
    assert rows == []


def _row(id, status, first_failed=None):
    return {"id": id, "status": status, "first_failed": first_failed}


def test_owner_order_failing_first_longest_failing_on_top_then_by_status():
    rows = [_row("Z-09", "excluded"), _row("A-01", "pass"), _row("B-02", "manual"), _row("C-03", "no-evidence"),
            _row("D-04", "stale"), _row("E-05", "error", "2026-12-09T08:00:00+00:00"),
            _row("F-06", "fail", "2026-12-10T08:00:00+00:00"), _row("G-07", "fail", "2026-12-02T08:00:00+00:00"),
            _row("H-08", "fail", None), _row("I-09", "fail", "2026-12-02T08:00:00+00:00"), _row("J-10", "n/a"),
            _row("K-11", "error", "2026-12-01T08:00:00+00:00")]
    out = views.sort_owner_rows(rows)
    # fail: oldest first_failed first (ties by id), no date last; then error likewise; then stale, no-evidence, manual,
    # pass; unknown statuses (excluded, n/a) last, by id
    assert [r["id"] for r in out] == ["G-07", "I-09", "F-06", "H-08", "K-11", "E-05", "D-04", "C-03", "B-02", "A-01",
                                      "J-10", "Z-09"]
    assert out is rows or sorted(r["id"] for r in out) == sorted(r["id"] for r in rows)


def test_owner_page_builds_display_data_and_counts_add_up(env):
    _clock(env)
    p = env.portal
    owner = _user(env, "own@example.com", "owner", owner_roles=["Head of IT"])
    c = p.ctx()
    prog = Program.model_validate({**c.program.model_dump(),
                                   "exclusions": [{"control": "DAT-12", "reason": "No laptops are used here."}]})
    entries = [_ev(1, 1, **DEVICES), _fail(2, 2)]
    ctx = types.SimpleNamespace(catalog=c.catalog, program=prog, store=types.SimpleNamespace(entries=lambda: entries))
    st = compute(c.catalog, prog, entries, now=p.now())
    page = views.owner_page(p, Auth(owner, None), st, ctx)
    assert {"rows", "status_counts", "headline", "roles", "accept", "accepted", "max_size", "as_of"} <= set(page)
    assert sum(x["n"] for x in page["status_counts"]) == len(page["rows"])            # excluded is counted too
    assert any(x["token"] == "excluded" for x in page["status_counts"])
    assert page["rows"][0]["failing_since"] == "2 Dec" and page["rows"][0]["last_text"] == "2 Dec"
    assert page["max_size"].endswith(("MB", "KB")) and ".pdf" in page["accepted"] and ".pdf" in page["accept"].split(",")
    assert page["as_of"] == "15 Dec 2026"


def test_owner_rows_does_not_write(env):
    _clock(env)
    p = env.portal
    owner = _user(env, "own@example.com", "owner", owner_roles=["Head of IT"])
    c = p.ctx()
    entries = [_ev(1, 1, **DEVICES), _fail(2, 2)]
    ctx = types.SimpleNamespace(catalog=c.catalog, program=c.program, store=types.SimpleNamespace(entries=lambda: entries))
    st = compute(c.catalog, c.program, entries, now=p.now())

    def snapshot():
        return (p.ctx().store.entries(), p.db.one("SELECT COUNT(*) FROM audit_log")[0],
                p.db.one("SELECT COUNT(*) FROM policy_acks")[0], p.db.one("SELECT COUNT(*) FROM users")[0])
    before = snapshot()
    views.owner_rows(p, Auth(owner, None), st, ctx)
    assert snapshot() == before


def test_list_headline_rules():
    assert views.list_headline(4, 6, "policy", "policies", "acknowledged") == "You have acknowledged 4 of 6 policies."
    assert views.list_headline(6, 6, "policy", "policies", "acknowledged") == "All 6 policies acknowledged."
    assert views.list_headline(0, 1, "policy", "policies", "acknowledged") == "You have acknowledged 0 of 1 policy."
    assert views.list_headline(1, 1, "policy", "policies", "acknowledged") == "The policy is acknowledged."
    assert views.list_headline(0, 0, "policy", "policies", "acknowledged") == "No policies to acknowledge yet."
    assert views.list_headline(1, 3, "course", "courses", "completed") == "You have completed 1 of 3 courses."
    assert views.list_headline(3, 3, "course", "courses", "completed") == "All 3 courses completed."
    assert views.list_headline(0, 0, "course", "courses", "completed") == "No courses to complete yet."


def test_reading_body_keeps_one_h1_and_fills_company():
    body = "# Acceptable Use\n\nFor {{COMPANY}} staff.\n\n# Part two\n\n```\n# not a heading\n```\n\n## Scope\n"
    out = views.reading_body(body, "acceptable use policy", "Demo Co")
    assert isinstance(out, Markup)
    assert "<h1" not in out and "Acceptable Use" not in out                  # the leading heading (contained in the title) goes
    assert out.startswith("<p>For Demo Co staff.</p>") and "<h2>Part two</h2>" in out and "<h2>Scope</h2>" in out
    assert "# not a heading" in out and "<h2>not a heading" not in out        # inside a fence it stays text
    # a title that differs is kept, as a section heading
    assert "<h2>Other title</h2>" in views.reading_body("# Other title\n\ntext", "Real title", "X")
    assert views.reading_body("no heading", "T", "X") == "<p>no heading</p>\n"
    # equal after case and whitespace folding; a setext heading counts as well
    assert "Real" not in views.reading_body("#   REAL   title \n\ntext", "Real title", "X")
    assert "Real" not in views.reading_body("Real title\n=====\n\ntext", " real  TITLE", "X")
    # a leading heading that is not the title is kept
    assert "<h2>Overview</h2>" in views.reading_body("# Overview\n\ntext", "Real title", "X")


def test_reading_body_leaves_no_h1_however_the_heading_is_written():
    for src in ("para\n\n  # x\n", "para\n\nx\n===\n", "para\n\n> # x\n", "para\n\n- # x\n", "para\n\n1. # x\n",
                "# x\n", "  # x\n", "x\n===\n", "> # x\n", "- # x\n", "para\n\n# *x*\n", "para\n\n# x #\n"):
        out = views.reading_body(src, "Real title", "Co")
        assert "<h1" not in out and "</h1>" not in out, (src, out)
        assert "<h2>" in out and "x" in out, (src, out)


def test_reading_body_introduces_no_raw_html():
    out = views.reading_body("para {{COMPANY}}\n\n# <script>alert(1)</script>\n\n<script>alert(2)</script> <b>b</b>\n\n"
                             "- <img src=x onerror=alert(3)>\n", "T", "<i>Co</i>")
    assert "<script" not in out and "<b>" not in out and "<img" not in out and "<i>" not in out
    assert "&lt;script&gt;" in out and "&lt;i&gt;Co&lt;/i&gt;" in out
    assert "<h2>&lt;script&gt;alert(1)&lt;/script&gt;</h2>" in out


def test_date_text():
    assert views.date_text("2026-12-15T09:00:00+00:00") == "15 Dec"
    assert views.date_text("2026-12-05", True) == "5 Dec 2026"
    assert views.date_text(date(2027, 1, 3), True) == "3 Jan 2027"
    assert views.date_text("") == "" and views.date_text(None) == "" and views.date_text("not a date") == ""


def test_owner_headline_rules():
    assert views.owner_headline([], "owner") == "No controls are assigned to you."
    ok = [{"status": "pass"}] * 3
    assert views.owner_headline(ok, "owner") == "All 3 of your controls are passing."
    assert views.owner_headline(ok + [{"status": "fail"}], "owner") == "One of your 4 controls needs attention."
    assert views.owner_headline(ok + [{"status": "fail"}, {"status": "stale"}], "owner") == "Two of your 5 controls need attention."
    assert views.owner_headline(ok + [{"status": "fail"}], "admin") == "One of the 4 controls needs attention."
    assert views.owner_headline([{"status": "pass"}], "owner") == "Your one control is passing."
    assert views.owner_headline([{"status": "fail"}], "owner") == "Your one control needs attention."
    assert views.owner_headline([{"status": "fail"}, {"status": "no-evidence"}], "owner") == "All 2 of your controls need attention."
    assert views.owner_headline([{"status": "no-evidence"}] * 12, "admin") == "All 12 controls need attention."
    assert views.owner_headline([{"status": "pass"}, {"status": "excluded"}], "owner") == "None of your 2 controls needs attention."
