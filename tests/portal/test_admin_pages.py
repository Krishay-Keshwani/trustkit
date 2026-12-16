"""The admin readiness brief (/admin) and the audit log (/admin/audit), rendered through the real app."""
import re
from datetime import datetime, timedelta, timezone

DEVICES = "sql.devices.unencrypted"           # END-01.A1, owned by Head of IT


def _seed_failing(env, days=(4, 1)):
    """A devices dataset snapshot, then the unencrypted-devices check failing on the given days ago (oldest first)."""
    store = env.portal.ctx().store
    now = datetime.now(timezone.utc)
    store.add_bytes(b"{}", name="devices.jsonl", now=now - timedelta(days=6), meta={"source": "portal", "dataset": "devices"})
    for d in days:
        store.add_bytes(b'{"exception_count": 1}', name="sql.devices.unencrypted.json", now=now - timedelta(days=d),
                        meta={"source": "sql", "check": DEVICES, "result": "fail"})


def _admin(env):
    env.add("root@example.com", "admin")
    return env.login("root@example.com")


def test_brief_page_content_and_footnotes(env):
    _seed_failing(env)
    html = _admin(env).get("/admin").text
    assert "<h1>Demo Portal Co is " in html and "SOC 2 Trust Services Criteria" in html.split("</h1>")[0]
    assert "Readiness brief, " in html and "UTC" in html.split("</h1>")[0]
    assert 'href="/owner#END-01"' in html and "Open END-01" in html
    # the footnotes link to notes that exist
    cited = set(re.findall(r'<sup><a href="#n(\d+)" aria-label="Evidence note \1">\1</a></sup>', html))
    notes = set(re.findall(r'<li id="n(\d+)"', html))
    assert cited and cited <= notes
    assert "Entry EV-00000" in html and "The evidence chain is <b>intact</b>" in html
    assert "Prepared from Demo Portal Co's evidence store, 3 entries, at " in html
    assert "Readiness information, not an audit opinion." in html
    # the index lists only the sections that are on the page, and every link has a target
    idx = re.search(r'<nav class="index".*?</nav>', html, re.S).group(0)
    for target in re.findall(r'href="#([\w-]+)"', idx):
        assert f'id="{target}"' in html, target
    assert "Summary" in idx and "Frameworks" in idx and "Findings" in idx and "Evidence" in idx
    assert "People" not in idx                                       # no policy has been approved: no people section
    # no inline styles anywhere on the page
    assert " style=" not in html and "<style" not in html


def test_brief_margin_notes_workload_and_no_invented_dates(env):
    _seed_failing(env)
    html = _admin(env).get("/admin").text
    margin = re.search(r'<aside class="margin".*?</aside>', html, re.S).group(0)
    assert "What readiness means" in margin and "Open work by owner" in margin
    assert "Head of Engineering" in margin and "Head of IT" in margin
    assert "Next scheduled" not in html                               # no schedule data: nothing is made up


def test_brief_fresh_client_shows_empty_state(env):
    r = _admin(env).get("/admin")
    assert r.status_code == 200
    assert "No evidence has been collected for Demo Portal Co yet." in r.text
    assert 'class="empty"' in r.text and "Evidence notes" not in r.text and "id=\"findings\"" not in r.text
    assert "need evidence" in r.text                                  # the framework rows still say where things stand
    assert "Head of Engineering" in r.text                            # owner workload


def test_brief_people_section_when_a_policy_is_approved(env):
    env.approve_policy("POL-103")
    html = _admin(env).get("/admin").text
    assert 'id="people"' in html and 'class="tally few"' in html and "staff have acknowledged every current policy" in html
    assert "People" in re.search(r'<nav class="index".*?</nav>', html, re.S).group(0)


def test_brief_still_writes_one_audit_entry_and_requires_admin(env):
    c = _admin(env)
    n = env.portal.db.one("SELECT COUNT(*) FROM audit_log WHERE action='admin.view_dashboard'")[0]
    assert c.get("/admin").status_code == 200
    assert env.portal.db.one("SELECT COUNT(*) FROM audit_log WHERE action='admin.view_dashboard'")[0] == n + 1
    env.add("emp@example.com", "employee")
    assert env.login("emp@example.com").get("/admin").status_code == 403


def test_brief_reports_a_broken_evidence_chain(env):
    _seed_failing(env)
    manifest = env.portal.ctx().store.manifest
    text = manifest.read_text(encoding="utf-8")
    assert DEVICES in text
    manifest.write_text(text.replace(DEVICES, DEVICES + "x", 1), encoding="utf-8", newline="\n")   # edited after sealing
    html = _admin(env).get("/admin").text
    assert "did not verify" in html and "The evidence chain is <b>intact</b>" not in html
    assert 'class="stamp bad"' in html


# ------------------------------------------------------------------ audit log
def test_audit_page_shows_chain_status_before_the_entries(env):
    c = _admin(env)
    html = c.get("/admin/audit").text
    status = html.index("The audit log is intact")
    assert status < html.index("<table") and html.index("<h1>") < html.rindex('class="stamp', 0, status)
    assert "<h1>" in html.split("<table", 1)[0] and "newest first" in html
    heads = re.findall(r"<th[^>]*>(.*?)</th>", html)
    assert [re.sub(r"<[^>]+>", "", h) for h in heads] == ["Time", "Actor", "Action", "Object"]
    assert "login.success" in html and "UTC" in html
    assert "<polyline" not in html and " style=" not in html


def test_audit_page_reports_a_broken_chain_first(env, monkeypatch):
    c = _admin(env)
    monkeypatch.setattr(env.portal, "audit_verify", lambda: ["audit row 3: chain broken", "audit row 4: chain broken"])
    html = c.get("/admin/audit").text
    assert "The audit log did not verify" in html and "2 problems" in html
    assert "The audit log is intact" not in html
    assert html.index("did not verify") < html.index("<table")


def test_audit_page_empty_state(env, monkeypatch):
    c = _admin(env)
    monkeypatch.setattr(env.portal, "audit_rows", lambda *a, **k: [])
    html = c.get("/admin/audit").text
    assert 'class="empty"' in html and "<table" not in html and "No entries yet" in html


def test_audit_page_keeps_actor_ids_and_masks_nothing_new(env):
    c = _admin(env)
    env.portal.audit(None, "system.test", "obj-1")
    html = c.get("/admin/audit").text
    assert "system" in html and "system.test" in html and "obj-1" in html
    assert "root@example.com" not in html and "r***@example.com" not in html     # actors are ids, never addresses
