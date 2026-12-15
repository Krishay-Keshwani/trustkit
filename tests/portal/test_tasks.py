"""GET /tasks (Your tasks): landing, roles, ordering, empty state, record counts, read-only; shared cookie signature
check (non-ASCII safe). Synthetic users only (example.com)."""
import re
from datetime import datetime, timezone

from trustportal import content, sessions, views
from trustportal.views import my_record, my_tasks

NAME = "Priya Nair"


def _clock(env, y, m, d, h=9):
    env.portal._clock = lambda: datetime(y, m, d, h, 0, tzinfo=timezone.utc)


def _user(env, email="emp@example.com", role="employee", created="2026-10-20T00:00:00+00:00", **kw):
    u = env.add(email, role, **kw)
    env.portal.db.run("UPDATE users SET created_at=? WHERE id=?", (created, u["id"]))
    return env.portal.db.one("SELECT * FROM users WHERE id=?", (u["id"],))


def _mix(env):
    """Two approved policies (one approved long ago -> overdue, one approved recently -> later) plus all training
    (created 2026-10-20, so due 2026-12-19: soon). Clock ends at Tuesday 15 December 2026."""
    _clock(env, 2026, 10, 25)
    env.approve_policy("POL-103")
    _clock(env, 2026, 12, 10)
    env.approve_policy("POL-101")
    _clock(env, 2026, 12, 15)
    return _user(env)


def _everything_done(env, u):
    p = env.portal
    for pol in content.policies(p).values():
        if pol["approved"]:
            p.db.run("INSERT INTO policy_acks(user_id, policy_id, version, ts) VALUES (?,?,?,?)",
                     (u["id"], pol["id"], pol["version"], "2026-12-14T08:00:00+00:00"))
    for mid in content.training_modules(p):
        p.db.run("INSERT INTO training_completions(user_id, module_id, score, completed_at) VALUES (?,?,?,?)",
                 (u["id"], mid, 90, "2026-12-13T08:00:00+00:00"))


def _text(html: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


def test_employee_lands_on_tasks(env):
    env.add("emp@example.com", "employee")
    c = env.client()
    tok = env.csrf(c)
    assert c.post("/login/email", data={"email": "emp@example.com", "csrf": tok}).status_code == 303
    code = re.search(r"code is (\d{6})", env.mailer.sent[-1][2]).group(1)
    r = c.post("/login/code", data={"code": code, "csrf": env.csrf(c, "/login/code")})
    assert r.status_code == 303 and r.headers["location"] == "/tasks"
    assert c.get("/tasks").status_code == 200


def test_tasks_requires_staff_role(env):
    extra = {"auditor": {"expires_at": "2099-12-31"}, "vendor": {"vendor_name": "Acme Hosting"}, "guest": {}}
    for role, kw in extra.items():
        env.add(f"{role}@example.com", role, **kw)
        assert env.login(f"{role}@example.com").get("/tasks").status_code == 403, role
    r = env.client().get("/tasks")
    assert r.status_code == 303 and r.headers["location"] == "/login"
    for role in ("owner", "admin"):
        env.add(f"{role}@example.com", role, **({"owner_roles": ["Head of IT"]} if role == "owner" else {}))
        assert env.login(f"{role}@example.com").get("/tasks").status_code == 200


def test_tasks_page_shows_overdue_first_and_counts(env):
    u = _mix(env)
    p = env.portal
    open_, _done = my_tasks(p, u, p.now().date())
    assert {t.due.state for t in open_} == {"overdue", "soon", "later"}
    c = env.login("emp@example.com")
    r = c.get("/tasks")
    assert r.status_code == 200
    html = r.text
    expected = ["Acceptable Use Policy",                                                  # overdue
                "Acceptable use of AI tools", "Data protection: DPDP Act and GDPR", "Incident reporting",   # soon (same
                "Phishing and social engineering", "Remote work and device security", "Secure coding basics",  # day: by
                "Security awareness essentials",                                          # title)
                "Information Security Policy"]                                            # later
    assert re.findall(r"<h3>(.*?)</h3>", html) == expected
    assert "Overdue since 24 Nov" in html and "Due in 4 days" in html and "Due 9 Jan" in html
    assert "Your tasks, Tuesday 15 December 2026" in html
    assert views.tasks_headline(open_) in html
    assert "One is overdue." in html and "kept as evidence for Demo Portal Co" in html
    assert html.count('class="btn btn-primary"') == 1                      # only the first task is the primary action
    first = open_[0]
    assert f'class="btn btn-primary" href="{first.href}">{first.action}</a>' in html
    assert 'class="task over"' in html and html.count('class="task over"') == 1
    assert "style=" not in html                                              # CSP forbids inline styles
    assert re.search(r'class="meter" role="img" aria-label="0 of 2 policies acknowledged"><i class="w0">', html)
    # the masthead badge uses the same per-request list
    assert re.search(rf'href="/tasks"[^>]*>Your tasks <span class="n">{len(open_)}<', html)


def test_tasks_empty_state(env):
    u = _mix(env)
    _everything_done(env, u)
    c = env.login("emp@example.com")
    html = c.get("/tasks").text
    assert "Nothing to do. You&#39;re up to date." in html or "Nothing to do. You're up to date." in html
    assert 'class="empty"' in html and "overdue" not in _text(html).lower().replace("overdue first", "")
    assert 'class="task' not in html and 'class="done"' in html
    p = env.portal
    _, done = my_tasks(p, u, p.now().date())
    assert done and all(d["title"] in html for d in done)
    assert "13 Dec" in html and "14 Dec" in html
    assert re.search(r'aria-label="2 of 2 policies acknowledged"><i class="w100">', html)


def test_no_overdue_sentence_when_nothing_is_overdue(env):
    _clock(env, 2026, 12, 10)
    env.approve_policy("POL-103")
    env.approve_policy("POL-101")
    _clock(env, 2026, 12, 15)
    _user(env, created="2026-12-01T00:00:00+00:00")
    html = env.login("emp@example.com").get("/tasks").text
    assert 'class="task' in html and 'class="task over"' not in html
    assert "overdue" not in _text(html).lower().replace("overdue first, then by due date", "")


def test_tasks_and_record_show_only_own_data(env):
    a = _mix(env)
    p = env.portal
    b = _user(env, "other@example.com")
    pols = [x for x in content.policies(p).values() if x["approved"]]
    mods = list(content.training_modules(p))
    n_pol, n_mod = len(pols), len(mods)
    assert n_pol == 2 and n_mod > 1
    _everything_done(env, b)                                   # B acknowledged every policy (current version) and passed every module
    zeros = {"policies_done": 0, "policies_total": n_pol, "training_done": 0, "training_total": n_mod}
    assert my_record(p, a) == zeros
    assert my_record(p, b) == {"policies_done": n_pol, "policies_total": n_pol, "training_done": n_mod,
                               "training_total": n_mod}

    html = env.login("emp@example.com").get("/tasks").text
    todo = html.split('id="todo"', 1)[1].split('id="done"', 1)[0]
    for t in [x["title"] for x in pols] + [content.training_modules(p)[m].title for m in mods]:
        assert f"<h3>{t}</h3>" in todo, t
    assert len(re.findall(r"<h3>", todo)) == n_pol + n_mod
    assert f'aria-label="0 of {n_pol} policies acknowledged"' in html
    assert f'aria-label="0 of {n_mod} courses completed"' in html
    assert 'class="empty"' not in todo and "Nothing finished yet this year" in html

    html = env.login("other@example.com").get("/tasks").text
    todo = html.split('id="todo"', 1)[1].split('id="done"', 1)[0]
    assert 'class="empty"' in todo and "<h3>" not in todo
    assert "Nothing to do." in html
    assert f'aria-label="{n_pol} of {n_pol} policies acknowledged"' in html
    assert f'aria-label="{n_mod} of {n_mod} courses completed"' in html
    assert 'class="done"' in html


def test_empty_todo_does_not_repeat_the_headline(env):
    u = _mix(env)
    _everything_done(env, u)
    html = env.login("emp@example.com").get("/tasks").text
    todo = html.split('id="todo"', 1)[1].split('id="done"', 1)[0]
    assert "New policies and courses will appear here when they&#39;re assigned to you." in todo \
        or "New policies and courses will appear here when they're assigned to you." in todo
    assert 'href="/policies">See your policies</a>' in todo and 'class="t"' not in todo
    assert "caught up" not in todo and "Nothing to do" not in todo


def test_record_counts(env):
    u = _mix(env)
    p = env.portal
    n_mods = len(content.training_modules(p))
    assert my_record(p, u) == {"policies_done": 0, "policies_total": 2, "training_done": 0, "training_total": n_mods}
    pols = content.policies(p)
    p.db.run("INSERT INTO policy_acks(user_id, policy_id, version, ts) VALUES (?,?,?,?)",
             (u["id"], "POL-103", pols["POL-103"]["version"], "2026-12-14T08:00:00+00:00"))
    p.db.run("INSERT INTO policy_acks(user_id, policy_id, version, ts) VALUES (?,?,?,?)",     # an old version: not counted
             (u["id"], "POL-101", "0.0", "2026-12-14T08:00:00+00:00"))
    mid = next(iter(content.training_modules(p)))
    p.db.run("INSERT INTO training_completions(user_id, module_id, score, completed_at) VALUES (?,?,?,?)",
             (u["id"], mid, 90, "2026-12-14T08:00:00+00:00"))
    p.db.run("INSERT INTO training_completions(user_id, module_id, score, completed_at) VALUES (?,?,?,?)",   # removed module
             (u["id"], "no-such-module", 90, "2026-12-14T08:00:00+00:00"))
    assert my_record(p, u) == {"policies_done": 1, "policies_total": 2, "training_done": 1, "training_total": n_mods}
    assert views.meter_width(1, 2) == "w50" and views.meter_width(0, 0) == "w0" and views.meter_width(2, 2) == "w100"
    assert views.meter_width(1, 3) == "w35" and views.meter_width(2, 3) == "w65" and views.meter_width(1, 7) == "w15"


def test_meter_width_minimum_when_started():
    assert views.meter_width(1, 60) == "w5" and views.meter_width(0, 60) == "w0" and views.meter_width(60, 60) == "w100"
    assert views.meter_width(59, 60) == "w100" and views.meter_width(-3, 60) == "w0" and views.meter_width(99, 60) == "w100"


def test_overdue_sentence():
    assert views.overdue_sentence(0) == ""
    assert views.overdue_sentence(1) == "One is overdue."
    assert views.overdue_sentence(2) == "Two are overdue."
    assert views.overdue_sentence(9) == "Nine are overdue."
    assert views.overdue_sentence(12) == "12 are overdue."


def test_policy_purpose_is_first_paragraph_or_nothing():
    body = "# T\n\n> note\n\n## 1. Purpose\n\nDefine how {{COMPANY}} devices are used.\nSecond line.\n\n## 2. Scope\n\nAll."
    assert views.policy_purpose(body, "Acme") == "Define how Acme devices are used. Second line."
    assert views.policy_purpose("## Purpose\n\nUse {{OWNER}} here.\n", "Acme") == ""       # unfilled placeholder: omitted
    assert views.policy_purpose("## Purpose\n\nSee [the wiki](http://x).\n", "Acme") == ""
    assert views.policy_purpose("# T\n\n## Scope\n\nAll.", "Acme") == ""
    assert views.policy_purpose("## Purpose\n## Scope\n\nAll.", "Acme") == ""


def test_tasks_page_is_read_only(env):
    _mix(env)
    c = env.login("emp@example.com")
    p = env.portal
    before = p.db.one("SELECT COUNT(*) AS n FROM audit_log")["n"]
    other = {t: p.db.one(f"SELECT COUNT(*) AS n FROM {t}")["n"] for t in ("policy_acks", "training_completions", "users")}
    assert c.get("/tasks").status_code == 200
    assert c.get("/tasks").status_code == 200
    assert p.db.one("SELECT COUNT(*) AS n FROM audit_log")["n"] == before
    assert {t: p.db.one(f"SELECT COUNT(*) AS n FROM {t}")["n"] for t in other} == other


def test_tasks_escapes_client_text(env):
    import yaml
    f = env.dir / "program.yaml"
    data = yaml.safe_load(f.read_text(encoding="utf-8"))
    data["name"] = "Demo <script>alert(1)</script> Co"
    f.write_text(yaml.safe_dump(data), encoding="utf-8")
    _mix(env)
    html = env.login("emp@example.com").get("/tasks").text
    assert "<script>alert(1)</script>" not in html and "&lt;script&gt;" in html


# ------------------------------------------------------------------ cookie signature check (non-ASCII safe)
def test_non_ascii_cookie_value_is_not_a_500(env):
    env.add("emp@example.com", "employee")
    name = sessions.cookie_name(env.portal)
    for path, want in (("/login", 200), ("/policies", 303), ("/tasks", 303)):
        c = env.client()
        r = c.get(path, headers={"Cookie": f"{name}=x.éé".encode("utf-8")})
        assert r.status_code == want, (path, r.status_code)
        if want == 303:
            assert r.headers["location"] == "/login"
    # and a lone surrogate-free latin-1 form (how servers decode raw header bytes)
    r = env.client().get("/login", headers={"Cookie": f"{name}=ÿ.ÿÿ".encode("latin-1")})
    assert r.status_code == 200


def test_signed_sid_accepts_only_this_portals_signature(env):
    p = env.portal
    value, _sess = sessions.create(p)
    sid = value.rpartition(".")[0]
    assert sessions._signed_sid(p, value) == sid
    assert sessions._signed_sid(p, None) is None and sessions._signed_sid(p, "") is None
    assert sessions._signed_sid(p, "nodot") is None
    assert sessions._signed_sid(p, sid + ".0" * 16) is None
    assert sessions._signed_sid(p, "x.éé") is None
    assert sessions._signed_sid(p, "x.\ud800") is None and sessions._signed_sid(p, "x.a\udcffb") is None   # lone surrogates: no exception
    assert sessions.issued_here(p, "x.\ud800") is False
    assert sessions.issued_here(p, value) is True and sessions.issued_here(p, "x.éé") is False
    assert sessions.load(p, value) is not None and sessions.load(p, "x.éé") is None
