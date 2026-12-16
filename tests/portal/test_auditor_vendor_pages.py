"""Auditor workspace and vendor questionnaires in the Dossier style: data-derived headlines, the framework matrix as
structured requirement blocks, the evidence list, audit requests, the print header, designed empty, expired and locked
states, vendor isolation and escaping of hostile content."""
import html as htmllib
import re
from datetime import date, datetime, timedelta, timezone

from trustkit import audits
from trustkit import content as tk_content

QID = "vendor-security-lite"
EMAIL = re.compile(r"[\w.+-]{2,}@[\w-]+(?:\.[\w-]+)+")
HOSTILE = "<b>x</b><script>alert(1)</script>"
ESCAPED = "&lt;b&gt;x&lt;/b&gt;&lt;script&gt;alert(1)&lt;/script&gt;"


def h1(page: str) -> str:
    m = re.search(r"<h1>(.*?)</h1>", page, re.S)
    assert m, "no h1"
    return " ".join(htmllib.unescape(re.sub(r"<[^>]+>", "", m.group(1))).split())


def text(page: str) -> str:
    return " ".join(htmllib.unescape(re.sub(r"<[^>]+>", " ", page)).split())


def assert_escaped(page: str):
    assert "<b>x</b>" not in page and "<script>alert" not in page, "raw hostile markup on the page"
    assert ESCAPED in page


def no_emails(page: str):
    """No address anywhere in the page body (the masthead shows a name, never an address)."""
    assert not EMAIL.findall(text(page)), EMAIL.findall(text(page))


def _clock(env, y=2026, m=12, d=16, h=9):
    env.portal._clock = lambda: datetime(y, m, d, h, 0, tzinfo=timezone.utc)


def _auditor(env, expires="2027-01-31"):
    env.add("audrey@example.com", "auditor", name="Audrey Auditor", expires_at=expires)
    return env.login("audrey@example.com")


def _evidence(env):
    p = env.portal
    p.add_manual_evidence(b"policy v1", name="policy.txt", spec="POL-01.M1", method="typed by dave@example.com",
                          note="free note erin@example.com")
    p.ctx().store.add_bytes(b'{"exception_count": 1}', name="sql.devices.unencrypted.json",
                            now=datetime(2026, 12, 15, 8, 0, tzinfo=timezone.utc),
                            meta={"source": "sql", "check": "sql.devices.unencrypted", "result": "fail"})


# ------------------------------------------------------------------ auditor: overview
def test_auditor_home_headline_frameworks_expiry_and_engagement(env):
    _clock(env)
    _evidence(env)
    ctx = env.portal.ctx()
    audits.create_audit(ctx, "SOC2-2027", "soc2-2017", "soc2-type2", "Example Audit LLP",
                        period_start=date(2026, 10, 1), period_end=date(2027, 3, 31))
    c = _auditor(env)
    page = c.get("/auditor").text
    names = [ctx.catalog.frameworks[f].name for f in ctx.program.frameworks]
    assert len(names) == 2 and h1(page) == "Two frameworks are in scope for Demo Portal Co."
    body = text(page)
    for fw, name in zip(ctx.program.frameworks, names):
        assert f'href="/auditor/framework/{fw}"' in page and name in body
        assert f'href="/auditor/framework/{fw}/export"' in page
        assert re.search(re.escape(name) + r": \d+ of \d+ requirements have current, passing evidence\.", body), name
    assert "Your access ends on 31 Jan 2027." in body
    assert "SOC2-2027" in body and "1 Oct 2026 to 31 Mar 2027" in body and "Example Audit LLP" in body
    assert 'href="/auditor/evidence"' in page and 'href="/auditor/audits"' in page and "Audit requests" in page
    assert "not an audit opinion" in body
    assert page.count("<h1>") == 1
    no_emails(page)


def test_auditor_home_one_framework_headline_and_no_engagement(env):
    _clock(env)
    prog = env.dir / "program.yaml"
    prog.write_text(re.sub(r"frameworks:\s*\n(\s*- [^\n]+\n)+", "frameworks:\n- soc2-2017\n", prog.read_text(encoding="utf-8")),
                    encoding="utf-8")
    assert env.portal.ctx().program.frameworks == ["soc2-2017"]
    c = _auditor(env, expires=None)
    page = c.get("/auditor").text
    assert re.fullmatch(r"SOC 2 Trust Services Criteria: \d+ of 61 requirements have current, passing evidence\.", h1(page))
    assert "Your access has no end date." in text(page)
    assert "No audit engagement is recorded yet." in text(page)


def test_expired_auditor_sees_access_ended_page(env):
    now = [datetime(2026, 3, 1, 9, 0, tzinfo=timezone.utc)]
    env.portal._clock = lambda: now[0]
    env.add("audrey@example.com", "auditor", expires_at="2026-03-01T09:30:00")
    c = env.login("audrey@example.com")
    assert c.get("/auditor").status_code == 200
    now[0] += timedelta(minutes=45)
    for path in ("/auditor", "/auditor/evidence", "/auditor/framework/soc2-2017"):
        r = c.get(path)
        assert r.status_code == 403, path
        assert h1(r.text) == "Your access to this portal has ended.", path
        assert "This page is not part of your role." not in r.text
        assert 'action="/logout"' in r.text and 'name="csrf"' in r.text                    # a way out: sign out
        assert 'href="/"' in r.text
        assert "Reason given" not in r.text
    # a role mismatch still gets the role wording
    env.add("emp@example.com", "employee")
    assert "This page is not part of your role." in env.login("emp@example.com").get("/auditor").text


# ------------------------------------------------------------------ auditor: framework matrix
def test_matrix_page_is_structured_requirement_blocks(env):
    _clock(env)
    _evidence(env)
    c = _auditor(env)
    r = c.get("/auditor/framework/soc2-2017")
    assert r.status_code == 200
    page = r.text
    assert "<table>" not in page and page.count('class="rq') == 61
    assert re.fullmatch(r"SOC 2 Trust Services Criteria: \d+ of 61 requirements have current, passing evidence\.", h1(page))
    assert '<nav class="index" aria-label="On this page">' in page
    assert '<a href="#g-CC1">' in page and 'id="g-CC1"' in page
    assert 'id="r-CC1.1"' in page and 'class="status fail"' in page and "Failing" in page
    assert "EV-000001" in page and "EV-000002" in page
    assert 'href="/auditor/framework/soc2-2017/export"' in page
    assert 'class="printhead"' in page and "Readiness information, not an audit opinion." in page
    body = text(page)
    assert "readiness" in body.lower()
    for secret in ("dave@example.com", "erin@example.com", "free note", "typed by"):
        assert secret not in body
    no_emails(page)
    assert c.get("/auditor/framework/not-in-scope").status_code == 404
    acts = [x["action"] for x in env.portal.audit_rows()]
    assert acts.count("auditor.view_matrix") == 1


def test_matrix_hides_entries_auditors_may_not_see(env):
    _clock(env)
    c = _auditor(env)
    env.portal.write_dataset("people", "hris", [{"email": "alice@example.com", "status": "active"}])
    idfile = env.dir / "datasets" / "_identities.jsonl"
    env.portal.ctx().store.add_bytes(idfile.read_bytes(), name="_identities.jsonl", meta={"source": "manual", "spec": "POL-01.M1"})
    hidden = env.portal.ctx().store.entries()[-1]["id"]
    page = c.get("/auditor/framework/soc2-2017").text
    assert hidden not in page and "_identities" not in page


def test_matrix_hostile_titles_are_escaped(env, monkeypatch):
    _clock(env)
    cat = env.portal.catalog
    monkeypatch.setitem(cat.frameworks["soc2-2017"].requirements, "CC1.1", HOSTILE)
    monkeypatch.setattr(cat.controls["POL-01"], "title", HOSTILE)
    c = _auditor(env)
    page = c.get("/auditor/framework/soc2-2017").text
    assert_escaped(page)


# ------------------------------------------------------------------ auditor: evidence
def test_evidence_page_lists_entries_in_a_stacked_table(env):
    _clock(env)
    _evidence(env)
    c = _auditor(env)
    page = c.get("/auditor/evidence").text
    assert h1(page) == "Two evidence entries are open to you."
    assert '<table class="tbl evl" role="table">' in page and page.count('<tr role="row">') == 3       # header + 2
    for label in ("Entry", "Collected", "Spec, check or dataset", "Result", "Download"):
        assert f'data-label="{label}"' in page
    sha = env.portal.ctx().store.entries()[0]["sha256"]
    assert sha[:12] in page and sha[:13] not in page
    assert 'href="/auditor/evidence/EV-000001/download"' in page and "POL-01.M1" in page
    assert "Download<span class=\"vh\"> EV-000001</span>" in page
    assert 'class="printhead"' in page and "not an audit opinion" in page
    for secret in ("dave@example.com", "erin@example.com", "free note", "typed by", "policy.txt"):
        assert secret not in page
    no_emails(page)


def test_evidence_page_empty_state(env):
    _clock(env)
    c = _auditor(env)
    page = c.get("/auditor/evidence").text
    assert h1(page) == "No evidence has been collected yet."
    assert 'class="empty"' in page and "<table" not in page


# ------------------------------------------------------------------ auditor: audit requests
def test_audits_page_engagements_and_requests(env):
    _clock(env)
    ctx = env.portal.ctx()
    c = _auditor(env)
    empty = c.get("/auditor/audits").text
    assert h1(empty) == "No audit engagements are recorded." and 'class="empty"' in empty
    audits.create_audit(ctx, "SOC2-2027", "soc2-2017", "soc2-type1", "Example Audit LLP")
    audits.add_request(ctx, "SOC2-2027", "Provide the approved <i>policy</i> set", date(2026, 12, 18), ["POL-01"])
    audits.add_request(ctx, "SOC2-2027", "Provide the access review", date(2026, 12, 1), ["IAM-04"])
    page = c.get("/auditor/audits").text
    assert h1(page) == "SOC2-2027: 0 of 2 requests provided."
    assert "PBC-001" in page and "PBC-002" in page and "&lt;i&gt;policy&lt;/i&gt;" in page and "<i>policy</i>" not in page
    assert '<table class="tbl pbc" role="table">' in page and 'class="status open"' in page
    body = text(page)
    assert "Due soon" in body and "Overdue by 15 days" in body and "18 Dec 2026" in body
    assert "Example Audit LLP" in body and "SOC 2 type 1" in body


# ------------------------------------------------------------------ vendor: list and form
def _invite(env, admin, vendor, email):
    env.post(admin, "/admin/vendors", {"vendor": vendor, "email": email, "questionnaire": QID}, page="/admin/vendors")
    return env.portal.db.one("SELECT id FROM vendor_invites ORDER BY id DESC LIMIT 1")["id"]


def _admin(env):
    env.add("root@example.com", "admin")
    return env.login("root@example.com")


def _q():
    return tk_content.load_questionnaires()[QID]


def test_vendor_list_empty_state(env):
    env.add("lonely@vendor.example.com", "vendor", vendor_name="Lonely Ltd")
    page = env.login("lonely@vendor.example.com").get("/vendor").text
    assert h1(page) == "No questionnaires have been sent to you."
    assert 'class="empty"' in page and "<table" not in page


def test_vendor_list_rows_progress_and_isolation(env):
    a = _admin(env)
    one = _invite(env, a, "One Hosting", "one@vendor.example.com")
    two = _invite(env, a, "Two Analytics", "two@vendor.example.com")
    q = _q()
    v1 = env.login("one@vendor.example.com")
    first = q.all_questions()[0]
    v1.post(f"/vendor/{one}", data={"csrf": env.csrf(v1, f"/vendor/{one}"), "action": "save", f"a_{first.id}": "yes"})
    page = v1.get("/vendor").text
    total = len(q.all_questions())
    assert h1(page) == "One questionnaire is waiting for your answers."
    assert f'href="/vendor/{one}"' in page and f'href="/vendor/{two}"' not in page
    assert "One Hosting" in page and "Two Analytics" not in page
    assert f"1 of {total} answered" in text(page)
    v2 = env.login("two@vendor.example.com")
    other = v2.get(f"/vendor/{one}")
    assert other.status_code == 404 and "One Hosting" not in other.text and q.title not in other.text
    mine = v2.get("/vendor").text
    assert "One Hosting" not in mine and f'href="/vendor/{one}"' not in mine and f"0 of {total} answered" in text(mine)
    no_emails(page)


def test_vendor_form_labels_fieldsets_and_progress(env):
    a = _admin(env)
    iid = _invite(env, a, "Acme Hosting", "contact@vendor.example.com")
    q = _q()
    v = env.login("contact@vendor.example.com")
    text_q = next(x for x in q.all_questions() if x.type == "text")
    v.post(f"/vendor/{iid}", data={"csrf": env.csrf(v, f"/vendor/{iid}"), "action": "save", f"a_{text_q.id}": HOSTILE})
    page = v.get(f"/vendor/{iid}").text
    total = len(q.all_questions())
    assert h1(page) == f"You have answered 1 of {total} questions."
    assert page.count("<fieldset") == len(q.sections) and page.count("<legend") == len(q.sections)
    for x in q.all_questions():                                                  # every question has its own label
        assert f'<label for="q-{x.id}">' in page and f'id="q-{x.id}" name="a_{x.id}"' in page, x.id
    assert f'aria-describedby="q-{text_q.id}-help"' in page and "Up to 4,000 characters." in page
    assert f"1 of {total} answered" in text(page)
    assert re.search(r'<form method="post" action="/vendor/%d"' % iid, page)
    assert 'name="action" value="save"' in page and 'name="action" value="submit"' in page
    assert_escaped(page)
    assert '<nav class="index" aria-label="On this page">' in page
    no_emails(page)


def test_vendor_form_locked_after_submit_is_read_only(env):
    _clock(env)
    a = _admin(env)
    iid = _invite(env, a, HOSTILE, "contact@vendor.example.com")
    q = _q()
    v = env.login("contact@vendor.example.com")
    data = {f"a_{x.id}": ("yes" if x.type == "yesno" else x.options[0] if x.type == "choice" else HOSTILE)
            for x in q.all_questions()}
    r = v.post(f"/vendor/{iid}", data={"csrf": env.csrf(v, f"/vendor/{iid}"), "action": "submit", **data})
    assert r.status_code == 303
    page = v.get(f"/vendor/{iid}").text
    assert h1(page) == "You submitted this questionnaire on 16 Dec 2026."
    assert "Your answers are locked" in text(page)
    assert f'action="/vendor/{iid}"' not in page and "<textarea" not in page and "<select" not in page
    assert '<dl class="qa">' in page and "Yes" in page
    assert_escaped(page)
    listing = v.get("/vendor").text
    assert_escaped(listing)
    assert h1(listing) == "Your questionnaire is submitted." and 'class="status submitted"' in listing
