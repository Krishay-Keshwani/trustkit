"""Read-only view models: open/done tasks, headline, nav counts."""
import hashlib
import os
import re
import shutil
import types
from datetime import date, datetime, timedelta, timezone

from markupsafe import Markup


from trustkit import accessreview as ar
from trustkit import policies as kit_policies
from trustkit.evidence import EvidenceStore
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


def test_reading_body_drops_only_a_heading_that_repeats_the_title():
    rb = views.reading_body
    assert "<h2>Policy</h2>" in rb("# Policy\n\ntext", "Information Security Policy", "X")          # a one-word fragment stays
    assert "<h2>A</h2>" in rb("# A\n\ntext", "Information Security Policy", "X")
    assert "<h2>Information Security</h2>" not in rb("# Information Security\n\ntext", "Information Security Policy", "X")  # >= 2 words, the start of the title
    assert "Acceptable" not in rb("# Acceptable Use Policy\n\ntext", "Acceptable Use Policy (AUP) v2", "X")
    assert "Policy" not in rb("# policy\n\ntext", "POLICY", "X")                                   # equal: dropped
    assert "Security Policy" in rb("# Security Policy\n\ntext", "Information Security Policy", "X")   # not the start: stays
    assert "text" in rb("# Policy\n\ntext", "Information Security Policy", "X")


def test_reading_body_heading_prefix_is_whole_words_only():
    rb = views.reading_body
    # '# Access Control' is not a word-prefix of 'Access Controls Policy': the heading stays (demoted to h2)
    assert "<h2>Access Control</h2>" in rb("# Access Control\n\ntext", "Access Controls Policy", "X")
    assert "<h2>Information Sec</h2>" in rb("# Information Sec\n\ntext", "Information Security Policy", "X")
    assert "Access Control" not in rb("# Access\u00a0 Controls\n\ntext", "Access Controls Policy", "X")     # equal after folding
    assert "<h2>" not in rb("# Information Security\n\ntext", "Information Security Policy", "X")           # whole words: dropped


def test_reading_body_company_name_cannot_open_a_code_block_or_break_lines():
    for name in ("    code", "\t\tcode", "  \n    code", "a\n\n    code"):
        out = views.reading_body("{{COMPANY}} agrees.\n\nSecond.", "T", name)
        assert "<pre" not in out and "<code" not in out, (name, out)
    assert views._md_literal("   Acme \t  Corp  \n\n Ltd ") == "Acme Corp Ltd"
    assert "<p>Acme Corp agrees.</p>" in views.reading_body("{{COMPANY}} agrees.", "T", "  Acme   Corp ")


def test_reading_body_shows_a_hostile_company_name_as_literal_text():
    out = views.reading_body("{{COMPANY}} agrees.\n\nSecond.", "T", "[x](https://evil)\n# H")
    assert "<a " not in out and "<h1" not in out and "<h2" not in out and "<p>" in out
    assert "[x](https://evil) # H agrees." in out
    assert "&lt;b&gt;" in views.reading_body("{{COMPANY}}", "T", "<b>*x*_y_`z`") and "<b>" not in views.reading_body("{{COMPANY}}", "T", "<b>")
    assert "<em>" not in views.reading_body("{{COMPANY}}", "T", "*x*") and "<li>" not in views.reading_body("{{COMPANY}} x", "T", "- a")
    assert "Smith &amp; Sons, Inc." in views.reading_body("{{COMPANY}}", "T", "Smith & Sons, Inc.")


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


# ------------------------------------------------------------------ readiness brief (admin)

def _fe(seq, day, hh=8, **kw):
    """An evidence entry as the store writes it (id, seq, time and a hash), at `day` December 2026, `hh`:00 UTC."""
    e = {"seq": seq, "id": f"EV-{seq:06d}", "collected_at": f"2026-12-{day:02d}T{hh:02d}:00:00+00:00", **kw}
    e["entry_hash"] = hashlib.sha256(f"{seq}{kw}".encode()).hexdigest()
    return e


def _bfail(seq, day, check=A1, result="fail", **kw):
    return _fe(seq, day, check=check, result=result, source="sql", **kw)


def _brief(env, entries, program=None, trend=(), verify=None):
    """readiness_brief over a hand-built evidence list (the store is replaced; nothing is written)."""
    _clock(env)
    p = env.portal
    c = p.ctx()
    prog = Program.model_validate({**c.program.model_dump(), **program}) if program else c.program
    store = types.SimpleNamespace(entries=lambda: entries, verify=verify or (lambda: []))
    ctx = types.SimpleNamespace(catalog=c.catalog, program=prog, store=store)
    st = compute(c.catalog, prog, entries, now=p.now())
    return views.readiness_brief(p, st, ctx, list(trend)), st, ctx


def test_readiness_headline_fractions():
    h = views.readiness_headline
    third, quarter, half = "Demo Co is a third of the way to SOC 2.", "Demo Co is a quarter of the way to SOC 2.", "Demo Co is halfway to SOC 2."
    table = [(0, "Demo Co is 0% of the way to SOC 2."), (21, "Demo Co is 21% of the way to SOC 2."),
             (22, quarter), (25, quarter), (28, quarter), (29, "Demo Co is 29% of the way to SOC 2."),
             (29.5, third), (30, third), (33.3, third), (36, third), (36.4, third),
             (36.5, "Demo Co is 37% of the way to SOC 2."), (46, "Demo Co is 46% of the way to SOC 2."),
             (47, half), (50, half), (53, half), (54, "Demo Co is 54% of the way to SOC 2."),
             (62, "Demo Co is 62% of the way to SOC 2."), (63, "Demo Co is two thirds of the way to SOC 2."),
             (66.7, "Demo Co is two thirds of the way to SOC 2."), (70, "Demo Co is two thirds of the way to SOC 2."),
             (71, "Demo Co is 71% of the way to SOC 2."), (72, "Demo Co is three quarters of the way to SOC 2."),
             (75, "Demo Co is three quarters of the way to SOC 2."), (78, "Demo Co is three quarters of the way to SOC 2."),
             (79, "Demo Co is 79% of the way to SOC 2."), (94, "Demo Co is 94% of the way to SOC 2."),
             (95, "Demo Co is 95% of the way to SOC 2."),
             # never a claim of "every requirement" short of exactly 100%, and never a rounded-up 100%
             (99.6, "Demo Co is 99% of the way to SOC 2."),
             (100, "Demo Co has current, passing evidence for every SOC 2 requirement.")]
    for pct, want in table:
        assert h("Demo Co", "SOC 2", pct, pct >= 100) == want, pct
    assert h("Demo Co", "SOC 2", 100.0, True).count("every") == 1
    # the claim follows the counts, not the rounded percentage: a displayed 100.0 that is only rounded is "99%"
    assert h("Demo Co", "SOC 2", 100.0, False) == "Demo Co is 99% of the way to SOC 2."
    assert views.display_pct(100.0, False) == 99 and views.display_pct(100.0, True) == 100


def test_readiness_brief_headline_stand_and_framework_rows(env):
    entries = [_fe(1, 1, dataset="devices"), _bfail(2, 3), _bfail(3, 5, A2, "pass")]
    b, st, ctx = _brief(env, entries)
    soc, iso = b["frameworks"]
    assert [f["id"] for f in b["frameworks"]] == list(ctx.program.frameworks)
    pct = st["frameworks"][soc["id"]]["readiness"]
    assert b["headline"] == views.readiness_headline("Demo Portal Co", soc["name"], pct)
    reqs = st["frameworks"][soc["id"]]["requirements"]
    applicable = [r for r in reqs.values() if r["status"] != "excluded"]
    passing = sum(r["status"] == "pass" for r in applicable)
    assert b["stand"][0] == f"{passing} of {len(applicable)} {soc['name']} requirements have current, passing evidence."
    # the bar and the counts add up to the applicable requirements; every flex class is a real class f1..f100
    assert sum(c["n"] for c in soc["counts"]) == len(applicable) and all(c["n"] > 0 for c in soc["counts"])
    assert [s["cls"] for s in soc["bar"]] and all(re.fullmatch(r"f(100|[1-9]\d?)", s["flex"]) for s in soc["bar"])
    assert soc["label"].startswith(f"{soc['name']}: ") and soc["scope"] == f"{len(applicable)} requirements"
    # the other framework is named with its readiness, as a sentence of the stand; no projection is invented
    assert f"{iso['name']} is at {iso['readiness']}%." in " ".join(b["stand"])
    assert "lift" not in " ".join(b["stand"]) and "would" not in " ".join(b["stand"])
    assert soc["trend"] == "No history yet"



def test_brief_failing_sentence_counts_failing_controls():
    assert views.failing_sentence(0) == "None are failing."
    assert views.failing_sentence(1) == "One control is failing."
    assert views.failing_sentence(5) == "Five controls are failing."
    assert views.failing_sentence(12) == "12 controls are failing."


def _bawsf(seq, day, zone="main", result="fail", **kw):
    return _fe(seq, day, check=TRAIL, result=result, zone=zone, source="cli", **kw)


def test_findings_order_and_footnotes(env):
    entries = [
        _fe(1, 1, dataset="devices"),
        _bawsf(2, 2), _bawsf(3, 4),                 # LOG-01 (AWS, program override): failing since 2 Dec, latest failure 4 Dec
        _bfail(4, 6),                               # END-01: a single failure on 6 Dec
        _fe(5, 7, check=A2, result="pass", source="sql", method="device check"),
    ]
    b, st, ctx = _brief(env, entries, program=AWS)
    assert [(f["id"], f["no"]) for f in b["findings"]] == [("LOG-01", 1), ("END-01", 2)]      # oldest failure first
    log01, end01 = b["findings"]
    assert (log01["since"], end01["since"]) == ("2 Dec", "6 Dec")
    assert log01["owner_role"] == "Head of Engineering" and end01["owner_role"] == "Head of IT"
    cat = ctx.catalog.controls
    assert log01["title"] == cat["LOG-01"].title and log01["statement"] == cat["LOG-01"].statement
    assert end01["title"] == cat["END-01"].title

    # footnotes: the latest failing entry is cited first, then the first failing one, numbered by first citation
    ids = {e["id"] for e in entries}
    notes = {n["n"]: n for n in b["notes"]}
    assert [n["n"] for n in b["notes"]] == [1, 2, 3]
    assert log01["notes"] == [1, 2] and end01["notes"] == [3]
    assert (notes[1]["entry_id"], notes[2]["entry_id"], notes[3]["entry_id"]) == ("EV-000003", "EV-000002", "EV-000004")
    for f in b["findings"]:
        assert all(n in notes for n in f["notes"])                  # every footnote points at an existing note
    for n in b["notes"]:
        assert n["entry_id"] in ids and n["entry_id"] in {e["id"] for e in ctx.store.entries()}
        assert re.fullmatch(r"[0-9a-f]{8}", n["hash"])
        assert n["result"] in ("fail", "error")
    assert notes[1]["when"] == "4 Dec, 08:00" and notes[1]["hash"] == entries[2]["entry_hash"][:8]
    assert notes[2]["when"] == "2 Dec, 08:00"
    assert notes[1]["what"] == ctx.catalog.checks[TRAIL].title      # the catalog's check title, not the entry's own text


def test_notes_share_a_footnote_and_name_entries_from_the_catalog(env):
    # one entry cited by two findings is one note; 'what' is the catalog title of the check or spec, never the entry's
    # own method/note free text; a missing hash is not invented
    shared = _bawsf(2, 2, method="aws cloudtrail describe-trails", note="n")
    del shared["entry_hash"]
    only_fail = _fe(3, 3, check=A1, result="error", source="sql", note="could not reach bob@example.com's list")
    b, _st, ctx = _brief(env, [_fe(1, 1, dataset="devices"), shared, only_fail], program=AWS)
    by_id = {n["entry_id"]: n for n in b["notes"]}
    assert by_id["EV-000002"]["what"] == ctx.catalog.checks[TRAIL].title and by_id["EV-000002"]["hash"] == ""
    assert by_id["EV-000003"]["what"] == ctx.catalog.sqlchecks[A1].title and by_id["EV-000003"]["result"] == "error"
    assert [f["notes"] for f in b["findings"]] == [[1], [2]]
    assert "example.com" not in repr(b["notes"]) and "describe-trails" not in repr(b["notes"])


def test_note_title_falls_back_from_check_to_spec_to_id(env):
    _b, _st, ctx = _brief(env, [])
    what = lambda **kw: views._note(1, _fe(7, 3, result="fail", **kw), ctx.catalog)["what"]       # noqa: E731
    assert what(check=A1) == ctx.catalog.sqlchecks[A1].title
    assert what(spec="HR-01.M1") == ctx.catalog.evidence_spec("HR-01.M1").description               # a manual upload
    assert what(check="sql.not.in.catalog", note="free text") == "sql.not.in.catalog"
    assert what(spec="NOPE-01.M1", method="free text") == "NOPE-01.M1"
    assert what(dataset="devices", note="free text") == "EV-000007"
    assert len(what(check=A1)) <= 160


def test_findings_exclude_passing_stale_and_missing_evidence(env):
    b, st, _ = _brief(env, [_fe(1, 1, dataset="devices"), _bfail(2, 2, result="pass")])
    assert b["findings"] == [] and b["notes"] == []
    assert "None are failing." in " ".join(b["stand"])
    assert not any(st["controls"][c]["status"] in ("fail", "error") for c in st["controls"])


def test_fresh_client_brief_empty_state(env):
    b, st, _ = _brief(env, [])
    assert b["empty"] is True
    assert b["headline"] == "No evidence has been collected for Demo Portal Co yet."
    assert b["stand"] == [] and b["findings"] == [] and b["notes"] == []
    assert b["steps"] and all({"href", "label", "text"} <= set(s) for s in b["steps"])
    assert b["chain"]["ok"] is True and b["chain"]["entries"] == 0
    assert [f["id"] for f in b["frameworks"]]                      # the scope of each framework is still shown
    assert b["sections"] == ["summary", "fw"]                      # no findings or evidence section, no policies yet


def test_chain_status_reported(env):
    entries = [_fe(1, 1, dataset="devices"), _bfail(2, 2)]
    ok, *_ = _brief(env, entries)
    assert ok["chain"]["ok"] is True and ok["chain"]["entries"] == 2 and ok["chain"]["problems"] == 0
    assert ok["chain"]["head"] == entries[-1]["entry_hash"][:8]
    assert ok["chain"]["sentence"].startswith("The evidence chain is intact: 2 entries, each sealed to the one before it, verified at ")
    assert "UTC" in ok["chain"]["sentence"]

    bad, *_ = _brief(env, entries, verify=lambda: ["EV-000002: entry modified", "EV-000003: chain broken"])
    c = bad["chain"]
    assert c["ok"] is False and c["problems"] == 2 and c["entries"] == 2
    assert "intact" not in c["sentence"] and "2 problems" in c["sentence"] and "EV-000002: entry modified" in c["sentence"]
    one, *_ = _brief(env, entries, verify=lambda: ["EV-000002: entry modified"])
    assert "1 problem found" in one["chain"]["sentence"] and "1 problems" not in one["chain"]["sentence"]


def test_trend_change_30_days():
    now = datetime(2026, 12, 15, 9, 0, tzinfo=timezone.utc)

    def pt(at, v):
        return {"at": at, "readiness": {"soc2-2017": v}}
    tc = views.trend_change
    assert tc([], "soc2-2017", 40.0, now) == "No history yet"
    assert tc([pt("2026-12-15T09:00:00+00:00", 40.0)], "soc2-2017", 40.0, now) == "No history yet"      # only the present
    pts = [pt("2026-11-10T02:00:00+00:00", 5.0), pt("2026-11-16T02:00:00+00:00", 34.0), pt("2026-12-10T02:00:00+00:00", 38.0)]
    assert tc(pts, "soc2-2017", 40.0, now) == "Up 6 points since 16 Nov"                # the oldest point inside 30 days
    assert tc(pts, "soc2-2017", 34.0, now) == "No change since 16 Nov"
    assert tc(pts, "soc2-2017", 30.0, now) == "Down 4 points since 16 Nov"
    assert tc([pt("2026-12-10T02:00:00+00:00", 39.0)], "soc2-2017", 40.0, now) == "Up 1 point since 10 Dec"
    assert tc(pts[:1], "soc2-2017", 40.0, now) == "No reading in the last 30 days"      # history exists, but older
    assert tc(pts, "iso27001-2022", 40.0, now) == "No reading in the last 30 days"      # this framework has no points
    assert tc([{"at": "not a date", "readiness": {"soc2-2017": 1.0}}], "soc2-2017", 40.0, now) == "No history yet"


def test_brief_trend_goes_into_the_framework_row(env):
    pts = [{"at": "2026-11-20T02:00:00+00:00", "readiness": {"soc2-2017": 12.0, "iso27001-2022": 0.0}}]
    b, *_ = _brief(env, [], trend=pts)
    assert b["frameworks"][0]["trend"] == "Down 12 points since 20 Nov"
    assert b["frameworks"][1]["trend"] == "No change since 20 Nov"


def test_dateline_is_honest_about_time_and_zone(env):
    b, *_ = _brief(env, [])
    assert b["dateline"] == "Readiness brief, Tuesday 15 December 2026, computed at 09:00 UTC"
    assert b["generated"] == "09:00 UTC on 15 Dec 2026"


def test_tally_counts(env):
    p = _setup(env)                                                  # POL-103 approved; clock fixed
    a = _user(env, "ack@example.com", "employee")
    b_ = _user(env, "not@example.com", "employee")
    c_ = _user(env, "own@example.com", "owner", owner_roles=["Head of IT"])
    d_ = _user(env, "old@example.com", "employee")                 # acknowledged an older version only
    adm = _user(env, "adm@example.com", "admin")
    gone = _user(env, "gone@example.com", "employee")
    env.portal.revoke_user("gone@example.com")                       # revoked: not staff
    _user(env, "aud@example.com", "auditor", expires_at="2099-01-01")  # auditors are not staff
    version = content.policies(p)["POL-103"]["version"]
    _ack(p, a["id"], "POL-103", version)
    _ack(p, c_["id"], "POL-103", version)
    _ack(p, d_["id"], "POL-103", "0.0-old")
    _ack(p, gone["id"], "POL-103", version)
    b, *_ = _brief(env, [])
    t = b["people"]
    assert (t["staff"], t["acknowledged"], t["pending"]) == (5, 2, 3)                # a, c done; b_, d_, adm not
    assert t["marks"] == [True, True, False, False, False]
    assert t["label"] == "2 of 5 staff have acknowledged every current policy"
    assert "Three still have at least one to read." in t["note"] and t["note"].startswith("2 of 5 staff")


def test_tally_everyone_done_and_no_policies(env):
    p = _setup(env)
    u = _user(env, "ack@example.com", "employee")
    _ack(p, u["id"], "POL-103", content.policies(p)["POL-103"]["version"])
    b, *_ = _brief(env, [])
    assert b["people"]["marks"] == [True] and "Everyone on staff has acknowledged" in b["people"]["note"]
    assert b["people"]["pending"] == 0

    # no approved policy: no tally, a short note instead
    (env.dir / "policies" / content.policies(p)["POL-103"]["file"]).unlink()
    b, *_ = _brief(env, [])
    assert b["people"] is None and "No policy has been approved" in b["people_note"]


def test_tally_marks_are_capped_but_counts_stay_exact(env):
    p = _setup(env)
    version = content.policies(p)["POL-103"]["version"]
    for i in range(130):
        u = _user(env, f"e{i}@example.com", "employee")
        if i < 65:
            _ack(p, u["id"], "POL-103", version)
    b, *_ = _brief(env, [])
    t = b["people"]
    assert (t["staff"], t["acknowledged"]) == (130, 65) and len(t["marks"]) == 100 and sum(t["marks"]) == 50
    assert t["label"].startswith("65 of 130 staff")


def test_readiness_brief_does_not_write(env):
    p = _setup(env)
    def state():
        return (p.db.q("SELECT COUNT(*) FROM audit_log")[0][0], p.ctx().store.head(), len(p.ctx().store.entries()))
    before = state()
    _brief(env, [_fe(1, 1, dataset="devices"), _bfail(2, 2)])
    c = p.ctx()
    b = views.readiness_brief(p, compute(c.catalog, c.program, c.store.entries(), now=p.now()), c, [])   # the real store
    assert state() == before and b["entries"] == before[2] and b["chain"]["ok"] is True   # approving a policy sealed evidence


# ------------------------------------------------------------------ readiness brief: exact claims, legend, readings
def _flat_brief(env, statuses):
    """readiness_brief over a hand-built compute() result: one framework whose requirements have these statuses."""
    _clock(env)
    p = env.portal
    reqs = {f"R{i}": {"title": "t", "controls": ["X"], "status": s} for i, s in enumerate(statuses)}
    applicable = [s for s in statuses if s != "excluded"]
    readiness = round(100 * applicable.count("pass") / len(applicable), 1) if applicable else 0.0
    st = {"generated_at": p.now().isoformat(timespec="seconds"), "controls": {},
          "frameworks": {"fw": {"readiness": readiness, "requirements": reqs}}}
    catalog = types.SimpleNamespace(frameworks={"fw": types.SimpleNamespace(name="SOC 2")}, checks={}, sqlchecks={}, controls={})
    store = types.SimpleNamespace(entries=lambda: [_fe(1, 1, dataset="devices")], verify=lambda: [])
    ctx = types.SimpleNamespace(catalog=catalog, program=types.SimpleNamespace(name="Demo Co", frameworks=["fw"]), store=store)
    return views.readiness_brief(p, st, ctx, []), st


def test_every_requirement_claim_needs_every_requirement_passing(env):
    # 1999 of 2000 pass: the stored readiness rounds to 100.0, but one requirement is failing
    b, st = _flat_brief(env, ["pass"] * 1999 + ["fail"])
    assert st["frameworks"]["fw"]["readiness"] == 100.0                        # the rounding this test guards against
    assert "every" not in b["headline"] and b["headline"] == "Demo Co is 99% of the way to SOC 2."
    row = b["frameworks"][0]
    assert row["readiness"] == 99 and (row["passing"], row["total"]) == (1999, 2000)
    assert b["stand"][0] == "1999 of 2000 SOC 2 requirements have current, passing evidence."
    # all of them pass: the claim and 100 are made
    b, _ = _flat_brief(env, ["pass"] * 2000)
    assert b["headline"] == "Demo Co has current, passing evidence for every SOC 2 requirement."
    assert b["frameworks"][0]["readiness"] == 100
    # excluded requirements are not counted; nothing applicable is not 'every'
    b, _ = _flat_brief(env, ["pass"] * 3 + ["excluded"])
    assert "every" in b["headline"] and b["frameworks"][0]["total"] == 3
    b, _ = _flat_brief(env, ["excluded"] * 2)
    assert "every" not in b["headline"] and b["frameworks"][0]["readiness"] == 0


def test_other_framework_stand_and_trend_do_not_round_up_to_100(env):
    pts = [{"at": "2026-12-01T02:00:00+00:00", "readiness": {"fw": 98.0}}]
    now = datetime(2026, 12, 15, 9, 0, tzinfo=timezone.utc)
    assert views.trend_change(pts, "fw", 100.0, now, False) == "Up 1 point since 1 Dec"       # 99, not 100
    assert views.trend_change(pts, "fw", 100.0, now, True) == "Up 2 points since 1 Dec"


def test_unmapped_requirements_have_their_own_legend_mark_and_words(env):
    from trustportal import web
    b, _ = _flat_brief(env, ["pass", "unmapped", "unmapped", "stale"])
    counts = {c["token"]: c for c in b["frameworks"][0]["counts"]}
    assert counts["unmapped"]["n"] == 2 and counts["unmapped"]["word"] == "not mapped"
    assert [s["cls"] for s in b["frameworks"][0]["bar"]] == ["pass", "stale", "unmapped"]        # the grey bar segment
    out = web.templates.env.from_string(
        '{% from "macros.html" import mark, status %}{{ mark("unmapped") }}|{{ status("unmapped") }}|{{ mark("stale") }}'
    ).render()
    mark, status, stale = out.split("|")
    assert 'class="mk unmapped"' in mark and "stale" not in mark
    assert "Not mapped" in status and 'class="status unmapped"' in status and 'class="mk unmapped"' in status
    assert 'class="mk stale"' in stale


def test_readings_in_the_trend_window_are_listed_with_labelled_ends(env):
    def pt(at, v, w=0.0):
        return {"at": at, "readiness": {"soc2-2017": v, "iso27001-2022": w}}
    pts = [pt("2026-10-30T02:00:00+00:00", 5.0),            # 46 days before the clock: outside the window
           pt("2026-11-16T02:00:00+00:00", 34.0), pt("2026-12-01T10:00:00+00:00", 36.4), pt("2026-12-10T02:00:00+00:00", 38.0),
           pt("2026-12-15T09:00:00+00:00", 40.0),           # the present, not a past reading
           {"at": "garbage", "readiness": {"soc2-2017": 1.0}}]
    b, *_ = _brief(env, [], trend=pts)
    soc = b["frameworks"][0]
    assert [(r["when"], r["pct"], r["label"]) for r in soc["readings"]] == [
        ("16 Nov, 02:00", 34, "Oldest"), ("1 Dec, 10:00", 36, ""), ("10 Dec, 02:00", 38, "Newest")]
    assert all(r["iso"].startswith("2026-") for r in soc["readings"])
    assert soc["trend"].endswith("since 16 Nov")                                    # the line and the table agree on the start
    assert len(b["frameworks"][1]["readings"]) == 3
    one, *_ = _brief(env, [], trend=[pt("2026-12-10T02:00:00+00:00", 38.0)])
    assert [r["label"] for r in one["frameworks"][0]["readings"]] == ["Oldest and newest"]
    old, *_ = _brief(env, [], trend=pts[:1])                                         # only older history: no readings
    assert old["frameworks"][0]["readings"] == [] and old["frameworks"][0]["trend"] == "No reading in the last 30 days"
    none, *_ = _brief(env, [])
    assert none["frameworks"][0]["readings"] == []


# ------------------------------------------------------------------ chain verification is cached per evidence store
def _real_brief(env):
    p = env.portal
    c = p.ctx()
    return views.readiness_brief(p, compute(c.catalog, c.program, c.store.entries(), now=p.now()), c, [])


def _clock_at(env, h, m=0):
    env.portal._clock = lambda: datetime(2026, 12, 15, h, m, tzinfo=timezone.utc)


def _count_verify(monkeypatch, result=None):
    calls, real = [], EvidenceStore.verify

    def counting(self):
        calls.append(1)
        return real(self) if result is None else list(result)
    monkeypatch.setattr(EvidenceStore, "verify", counting)
    return calls


def _bump(path, ns=1_000_000):
    s = path.stat()
    os.utime(path, ns=(s.st_atime_ns, s.st_mtime_ns + ns))


def _add(env, name="d.json"):
    return env.portal.ctx().store.add_bytes(b"{}", name=name, meta={"source": "portal", "dataset": "devices"},
                                            now=datetime(2026, 12, 14, 8, 0, tzinfo=timezone.utc))


def test_chain_verify_runs_once_until_the_store_changes(env, monkeypatch):
    _add(env)
    store = env.portal.ctx().store
    calls = _count_verify(monkeypatch)
    _clock_at(env, 9, 0)
    first = _real_brief(env)["chain"]
    assert len(calls) == 1 and first["ok"] and "verified at 09:00 UTC." in first["sentence"]
    _clock_at(env, 9, 20)
    again = _real_brief(env)["chain"]
    assert len(calls) == 1                                                  # unchanged store: no second verify
    assert again == first and "verified at 09:00 UTC." in again["sentence"]  # the sentence keeps the time of the real check
    _add(env, "e.json")                                                     # an appended entry invalidates
    third = _real_brief(env)["chain"]
    assert len(calls) == 2 and third["entries"] == 2 and "verified at 09:20 UTC." in third["sentence"]
    _real_brief(env)
    assert len(calls) == 2
    _bump(store.manifest)                                                   # any change to the manifest invalidates
    _real_brief(env)
    assert len(calls) == 3
    _bump(store.root / "files")                                             # a file added to or removed from files/
    _real_brief(env)
    assert len(calls) == 4
    _real_brief(env)
    assert len(calls) == 4


def test_a_failed_verify_is_cached_too_and_invalidated_by_change(env, monkeypatch):
    _add(env)
    store = env.portal.ctx().store
    calls = _count_verify(monkeypatch, ["EV-000001: entry modified"])
    _clock_at(env, 9, 0)
    bad = _real_brief(env)["chain"]
    _clock_at(env, 9, 30)
    again = _real_brief(env)["chain"]
    assert len(calls) == 1 and again == bad
    assert not bad["ok"] and "did not verify" in bad["sentence"] and "1 problem found at 09:00 UTC" in bad["sentence"]
    _bump(store.manifest)
    _real_brief(env)
    assert len(calls) == 2


def test_a_tampered_manifest_is_found_not_hidden_by_the_cache(env):
    _add(env)
    store = env.portal.ctx().store
    assert _real_brief(env)["chain"]["ok"] is True
    store.manifest.write_text(store.manifest.read_text(encoding="utf-8").replace("devices", "devicez", 1), encoding="utf-8", newline="\n")
    _bump(store.manifest)                                                   # same size, new mtime
    assert _real_brief(env)["chain"]["ok"] is False


def test_chain_cache_is_per_store_bounded_and_expires(env, monkeypatch, tmp_path):
    _add(env)
    calls = _count_verify(monkeypatch)
    _real_brief(env)
    other = tmp_path / "other"
    shutil.copytree(env.dir, other)
    now = datetime(2026, 12, 15, 9, 0, tzinfo=timezone.utc)
    views._chain(types.SimpleNamespace(store=EvidenceStore(other)), [], now)
    assert len(calls) == 2                                                  # a second store is verified on its own
    views._chain(types.SimpleNamespace(store=EvidenceStore(other)), [], now)
    assert len(calls) == 2
    # the cache stays small
    for i in range(views._CHAIN_CACHE_MAX + 10):
        d = tmp_path / f"s{i}"
        (d / "files").mkdir(parents=True)
        (d / "manifest.jsonl").write_text("", encoding="utf-8")
        views._chain(types.SimpleNamespace(store=types.SimpleNamespace(
            manifest=d / "manifest.jsonl", root=d, verify=lambda: [], entries=lambda: [])), [], now)
    assert len(views._CHAIN_CACHE) <= views._CHAIN_CACHE_MAX
    # an old result is not trusted forever: files edited in place do not move the directory's mtime
    views._CHAIN_CACHE.clear()
    clock = [1000.0]
    monkeypatch.setattr(views, "_mono", lambda: clock[0])
    _real_brief(env)
    n = len(calls)
    clock[0] += views.CHAIN_CACHE_SECONDS - 1
    _real_brief(env)
    assert len(calls) == n
    clock[0] += 2
    _real_brief(env)
    assert len(calls) == n + 1


def test_a_file_edited_in_place_is_not_reported_intact(env):
    entry = _add(env)
    store = env.portal.ctx().store
    assert _real_brief(env)["chain"]["ok"] is True
    files = store.root / "files"
    before = files.stat().st_mtime_ns
    with (store.root / entry["path"]).open("ab") as h:
        h.write(b" ")                                                       # one byte appended in place
    os.utime(files, ns=(files.stat().st_atime_ns, before))                  # the directory looks untouched
    assert files.stat().st_mtime_ns == before
    chain = _real_brief(env)["chain"]
    assert chain["ok"] is False and chain["word"] == "did not verify" and "intact" not in chain["sentence"]


def test_a_file_edited_in_place_in_a_nested_directory_is_seen_too(env, tmp_path):
    root = tmp_path / "ev"
    (root / "files" / "2026" / "12").mkdir(parents=True)
    (root / "manifest.jsonl").write_text("", encoding="utf-8")
    deep = root / "files" / "2026" / "12" / "a.json"
    deep.write_bytes(b"{}")
    store = types.SimpleNamespace(manifest=root / "manifest.jsonl", root=root, verify=lambda: [])
    first = views._fingerprint(store)
    assert first == views._fingerprint(store)
    deep.write_bytes(b"{} ")
    assert views._fingerprint(store) != first


def test_the_chain_and_trend_caches_are_guarded_and_survive_concurrent_use(env, tmp_path):
    import threading
    from trustportal import admin
    assert hasattr(views._CHAIN_LOCK, "acquire") and hasattr(admin._TREND_LOCK, "acquire")
    stores = []
    for i in range(views._CHAIN_CACHE_MAX * 3):
        d = tmp_path / f"t{i}"
        (d / "files").mkdir(parents=True)
        (d / "manifest.jsonl").write_text("", encoding="utf-8")
        stores.append(types.SimpleNamespace(manifest=d / "manifest.jsonl", root=d, verify=lambda: []))
    errors = []
    now = datetime(2026, 12, 15, 9, 0, tzinfo=timezone.utc)

    def work(k):
        try:
            for j in range(150):
                views._verified(stores[(k * 7 + j) % len(stores)], now)
        except BaseException as exc:                                         # StopIteration, RuntimeError, KeyError
            errors.append(exc)
    threads = [threading.Thread(target=work, args=(k,)) for k in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors and len(views._CHAIN_CACHE) <= views._CHAIN_CACHE_MAX


def test_a_store_without_files_to_stat_is_verified_every_time(env, monkeypatch):
    n = []
    store = types.SimpleNamespace(entries=lambda: [], verify=lambda: n.append(1) or [])      # no manifest path to fingerprint
    ctx = types.SimpleNamespace(store=store)
    now = datetime(2026, 12, 15, 9, 0, tzinfo=timezone.utc)
    views._chain(ctx, [], now)
    views._chain(ctx, [], now)
    assert len(n) == 2 and not views._CHAIN_CACHE


def test_verified_at_names_the_day_when_it_is_not_today(env, monkeypatch):
    _add(env)
    _count_verify(monkeypatch)
    _clock_at(env, 9, 0)
    _real_brief(env)
    env.portal._clock = lambda: datetime(2026, 12, 16, 7, 5, tzinfo=timezone.utc)
    assert "verified at 09:00 UTC on 15 Dec." in _real_brief(env)["chain"]["sentence"]


def test_readiness_brief_uses_the_entries_it_is_given(env):
    _clock(env)
    p = env.portal
    entries = [_fe(1, 1, dataset="devices"), _bfail(2, 2)]
    c = p.ctx()
    st = compute(c.catalog, c.program, entries, now=p.now())
    def boom():
        raise AssertionError("the manifest was parsed again")
    ctx = types.SimpleNamespace(catalog=c.catalog, program=c.program, store=types.SimpleNamespace(entries=boom, verify=lambda: []))
    b = views.readiness_brief(p, st, ctx, [], entries)
    assert b["entries"] == 2 and b["chain"]["entries"] == 2 and len(b["findings"]) == 1


# ------------------------------------------------------------------ a damaged manifest line
def test_damaged_manifest_line_is_found_by_number(env):
    _add(env)
    _add(env, "e.json")
    m = env.portal.ctx().store.manifest
    lines = m.read_text(encoding="utf-8").splitlines()
    m.write_text("\n".join([lines[0], "", "{not json", lines[1]]) + "\n", encoding="utf-8", newline="\n")
    assert views.damaged_manifest_line(env.portal.ctx().store) == 3          # counted in the file, blank lines included
    m.write_text(lines[0] + "\n[1, 2]\n", encoding="utf-8", newline="\n")
    assert views.damaged_manifest_line(env.portal.ctx().store) == 2          # valid JSON, but not an entry
    for bad in ("5", "null", "{}", '{"id": "EV-000009", "seq": 9}'):
        m.write_text(lines[0] + "\n" + bad + "\n", encoding="utf-8", newline="\n")
        assert views.damaged_manifest_line(env.portal.ctx().store) == 2, bad  # an object without the keys of an entry
    m.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    assert views.damaged_manifest_line(env.portal.ctx().store) is None
    m.unlink()
    assert views.damaged_manifest_line(env.portal.ctx().store) is None


def test_unreadable_store_brief_says_so_and_fails_the_stamp(env):
    _clock(env)
    b = views.unreadable_brief(env.portal, env.portal.ctx(), 3)
    assert b["headline"] == "The evidence store for Demo Portal Co could not be read."
    c = b["chain"]
    assert c["ok"] is False and c["unreadable"] is True and c["sentence"] == "The evidence store could not be read: line 3 is damaged."
    assert b["frameworks"] == [] and b["findings"] == [] and b["notes"] == [] and "evidence" in b["sections"]


# ------------------------------------------------------------------ auditor: the framework matrix as structured rows
def _matrix_setup(env):
    _clock(env)
    p = env.portal
    p.add_manual_evidence(b"policy v1", name="policy.txt", spec="POL-01.M1", method="free text method alice@example.com",
                          note="free text note bob@example.com")
    store = p.ctx().store
    for day in (10, 12):
        store.add_bytes(b'{"exception_count": 1}', name="sql.devices.unencrypted.json",
                        now=datetime(2026, 12, day, 8, 0, tzinfo=timezone.utc),
                        meta={"source": "sql", "check": "sql.devices.unencrypted", "result": "fail",
                              "method": "collector typed this carol@example.com"})
    c = p.ctx()
    return p, c, compute(c.catalog, c.program, c.store.entries(), now=p.now())


def test_matrix_rows_match_export(env):
    """Same requirement ids, order and statuses as the evidence pack's matrix for the same client and clock."""
    import csv
    import io
    import zipfile
    from trustkit.export import build_export
    p, c, st = _matrix_setup(env)
    for fw in c.program.frameworks:
        rows = views.matrix_rows(p, fw, st, ctx=c)
        res = build_export(c, fw, reidentify=False, now=p.now())
        with zipfile.ZipFile(res["path"]) as z:
            exported = list(csv.DictReader(io.StringIO(z.read(f"matrix-{fw}.csv").decode("utf-8"))))
        assert [r["id"] for r in rows] == [e["requirement"] for e in exported]
        assert [r["status"] for r in rows] == [e["status"] for e in exported]
        assert [[x["id"] for x in r["controls"]] for r in rows] == [e["controls"].split() for e in exported]
        assert [r["title"] for r in rows] == [e["title"] for e in exported]


def test_matrix_rows_controls_and_evidence_threads(env):
    p, c, st = _matrix_setup(env)
    rows = views.matrix_rows(p, "soc2-2017", st, ctx=c)
    by_id = {r["id"]: r for r in rows}
    cc11 = by_id["CC1.1"]
    pol = next(x for x in cc11["controls"] if x["id"] == "POL-01")
    assert pol["title"] == c.catalog.controls["POL-01"].title and pol["status"] == st["controls"]["POL-01"]["status"]
    assert [e["id"] for e in pol["thread"]] == ["EV-000001"] and pol["entries"] == 1
    e = pol["thread"][0]
    assert e["date"] == "15 Dec 2026" and e["result"] == "uploaded"
    assert e["what"] == c.catalog.evidence_spec("POL-01.M1").description          # the catalog's words
    end = next(x for r in rows for x in r["controls"] if x["id"] == "END-01")
    assert [x["id"] for x in end["thread"]] == ["EV-000003", "EV-000002"]           # newest first
    assert [x["result"] for x in end["thread"]] == ["fail", "fail"] and end["status"] == st["controls"]["END-01"]["status"]
    assert end["thread"][0]["what"] == c.catalog.sqlchecks["sql.devices.unencrypted"].title
    # each spec as in the old Markdown matrix: id, the catalog's description, status, the entry the status rests on
    assert pol["specs"] == [{"id": s.id, "description": s.description, "status": st["controls"]["POL-01"]["specs"][s.id]["status"],
                             "evidence": st["controls"]["POL-01"]["specs"][s.id]["evidence"], "hidden": False}
                            for s in c.catalog.controls["POL-01"].evidence]
    assert pol["specs"][0]["evidence"] == "EV-000001" and pol["specs"][1]["evidence"] is None and pol["reason"] is None
    assert pol["thread"][0]["rests"] is True                                         # POL-01.M1's status rests on it
    assert [x["rests"] for x in end["thread"]] == [False, False]                     # no devices dataset: the check is n/a
    assert all(s["evidence"] is None for s in end["specs"])
    blob = repr(rows)
    for secret in ("alice@example.com", "bob@example.com", "carol@example.com", "free text", "collector typed"):
        assert secret not in blob                                                   # never the free-text method or note
    # the same control dict under every requirement it maps to: one thread per control
    assert all(x["status"] == st["controls"][x["id"]]["status"] for r in rows for x in r["controls"])
    unmapped = [r for r in rows if r["status"] == "unmapped"]
    assert all(r["controls"] == [] for r in unmapped)


def test_matrix_thread_is_capped_and_uses_the_entries_given(env):
    p, c, st = _matrix_setup(env)
    store = c.store
    for day in range(1, 6):
        store.add_bytes(b"{}", name="sql.devices.unencrypted.json", now=datetime(2026, 12, day, 9, 0, tzinfo=timezone.utc),
                        meta={"source": "sql", "check": "sql.devices.unencrypted", "result": "pass"})
    entries = store.entries()
    rows = views.matrix_rows(p, "soc2-2017", st, ctx=c, entries=entries)
    end = next(x for r in rows for x in r["controls"] if x["id"] == "END-01")
    assert len(end["thread"]) == views.THREAD_SHOWN and end["entries"] == 7
    hidden = [e for e in entries if e["id"] != "EV-000001"]                        # e.g. what auditor.visible_entries leaves
    rows = views.matrix_rows(p, "soc2-2017", st, ctx=c, entries=hidden)
    pol = next(x for x in rows[0]["controls"] if x["id"] == "POL-01")
    assert pol["thread"] == [] and pol["entries"] == 0
    assert pol["specs"][0]["evidence"] is None and pol["specs"][0]["hidden"] is True      # the entry is not named
    assert pol["none_open"] is True and "EV-000001" not in repr(pol)
    assert end["none_open"] is False


def test_matrix_thread_keeps_the_entry_a_status_rests_on(env):
    """A spec's status can rest on an entry older than the newest THREAD_SHOWN of its control (another spec of the same
    control collected more since): that entry is still in the thread, after the newest ones, so the dagger has a target."""
    p, c, _ = _matrix_setup(env)
    for day in (13, 14, 15):                       # three newer POL-01.M2 entries push POL-01.M1's EV-000001 out of the newest 3
        p.add_manual_evidence(b"acks", name=f"acks-{day}.txt", spec="POL-01.M2", method="t")
    c = p.ctx()
    st = compute(c.catalog, c.program, c.store.entries(), now=p.now())
    rows = views.matrix_rows(p, "soc2-2017", st, ctx=c)
    pol = next(x for r in rows for x in r["controls"] if x["id"] == "POL-01")
    basis = {s["evidence"] for s in pol["specs"] if s["evidence"]}
    assert "EV-000001" in basis and pol["entries"] == 4
    ids = [e["id"] for e in pol["thread"]]
    assert len(ids) == views.THREAD_SHOWN + 1 and ids[-1] == "EV-000001"     # the newest three, then the older basis entry
    assert ids[:views.THREAD_SHOWN] == sorted(ids[:views.THREAD_SHOWN], reverse=True)
    assert pol["newest"] == views.THREAD_SHOWN and pol["thread"][-1]["rests"] is True and pol["thread"][-1]["older"] is True
    assert basis <= set(ids)                                                    # every dagger has its entry
    assert not any(e["older"] for e in pol["thread"][:views.THREAD_SHOWN])
    # a control whose basis is among the newest: nothing extra, `newest` is the thread length
    end = next(x for r in rows for x in r["controls"] if x["id"] == "END-01")
    assert end["newest"] == len(end["thread"]) and not any(e["older"] for e in end["thread"])


def test_requirement_groups_follow_the_clause_or_section():
    g = views.requirement_group
    assert [g(x) for x in ("CC1.1", "CC6.8", "A1.2", "PI1.1")] == ["CC1", "CC6", "A1", "PI1"]
    assert [g(x) for x in ("A.5.1", "A.8.34", "4.1")] == ["A.5", "A.8", "4"]
    assert [g(x) for x in ("AC-2", "GV.OC-01", "Art.5", "1.2")] == ["AC", "GV.OC", "Art", "1"]
    assert [g(x) for x in ("164.308(a)(1)(i)", "S.6(1)", "Preamble")] == ["164.308", "S.6", "Preamble"]


def test_matrix_page_groups_headline_and_counts(env):
    p, c, st = _matrix_setup(env)
    m = views.matrix_page(p, "soc2-2017", st, ctx=c)
    rows = [r for gr in m["groups"] for r in gr["rows"]]
    assert sorted(r["id"] for r in rows) == sorted(st["frameworks"]["soc2-2017"]["requirements"])
    assert [gr["label"] for gr in m["groups"]][:2] == ["CC1", "CC2"]
    assert all(gr["id"].startswith("g-") and " " not in gr["id"] for gr in m["groups"])
    reqs = st["frameworks"]["soc2-2017"]["requirements"].values()
    total = sum(1 for r in reqs if r["status"] != "excluded")
    passing = sum(1 for r in reqs if r["status"] == "pass")
    name = c.catalog.frameworks["soc2-2017"].name
    assert m["headline"] == f"{name}: {passing} of {total} requirements have current, passing evidence."
    assert sum(x["n"] for x in m["counts"]) == total
    assert m["generated"].endswith("UTC on 15 Dec 2026") and m["head"] == c.store.head()        # the full chain head
    assert m["readiness"] == st["frameworks"]["soc2-2017"]["readiness"]


def test_framework_sentence_wording():
    s = views.framework_sentence
    assert s("SOC 2", 41, 61) == "SOC 2: 41 of 61 requirements have current, passing evidence."
    assert s("SOC 2", 0, 1) == "SOC 2: 0 of 1 requirement has current, passing evidence."
    assert s("SOC 2", 61, 61) == "SOC 2: all 61 requirements have current, passing evidence."
    assert s("SOC 2", 1, 1) == "SOC 2: the one requirement has current, passing evidence."
    assert s("SOC 2", 0, 0) == "SOC 2: no requirements apply."


def test_access_sentence():
    now = datetime(2026, 12, 16, 9, 0, tzinfo=timezone.utc)
    a = views.access_sentence
    assert a("2027-01-31T23:59:59+00:00", now) == "Your access ends on 31 Jan 2027."
    assert a("2026-12-31T23:59:59+00:00", now) == "Your access ends on 31 Dec."
    assert a("2026-12-20T09:30:00+00:00", now) == "Your access ends on 20 Dec at 09:30 UTC."
    assert a(None, now) == "Your access has no end date."


def test_auditor_views_do_not_write(env):
    p, c, st = _matrix_setup(env)
    before = (p.db.q("SELECT COUNT(*) AS n FROM audit_log")[0]["n"], c.store.manifest.read_bytes())
    views.matrix_page(p, "soc2-2017", st, ctx=c)
    views.evidence_page(p, c.store.entries(), c)
    views.auditor_overview(p, st, c, {"expires_at": None})
    assert (p.db.q("SELECT COUNT(*) AS n FROM audit_log")[0]["n"], c.store.manifest.read_bytes()) == before
