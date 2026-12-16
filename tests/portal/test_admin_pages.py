"""The admin readiness brief (/admin) and the audit log (/admin/audit), rendered through the real app."""
import json
import re
import subprocess
from datetime import datetime, timedelta, timezone

import pytest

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
    assert [re.sub(r"<[^>]+>", "", h) for h in heads] == ["Time (UTC)", "Actor", "Action", "Object"]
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


# ------------------------------------------------------------------ review fixes: notes, audit table, damaged store, trend cache
def test_brief_evidence_notes_use_catalog_titles_and_never_entry_free_text(env):
    store = env.portal.ctx().store
    now = datetime.now(timezone.utc)
    store.add_bytes(b"{}", name="devices.jsonl", now=now - timedelta(days=6), meta={"source": "portal", "dataset": "devices"})
    store.add_bytes(b'{"exception_count": 1}', name="x.json", now=now - timedelta(days=1),
                    meta={"source": "sql", "check": DEVICES, "result": "fail", "method": "export for bob@example.com",
                          "note": "ask carol@example.com about token=abc123"})
    html = _admin(env).get("/admin").text
    assert "All devices have disk encryption" in html.split('id="evidence"', 1)[1]          # the catalog's title of the check
    for secret in ("bob@example.com", "carol@example.com", "abc123", "export for"):
        assert secret not in html


def test_brief_framework_rows_have_a_closed_readings_list_when_there_is_history(env, tmp_path):
    now = datetime.now(timezone.utc)
    d = env.dir
    for args in (["init", "-q"], ["config", "user.email", "t@example.com"], ["config", "user.name", "t"]):
        subprocess.run(["git", "-C", str(d), *args], check=True)
    (d / "status").mkdir(exist_ok=True)
    for days, pct in ((12, 12.0), (3, 18.0)):
        (d / "status" / "latest.json").write_text(json.dumps(
            {"generated_at": (now - timedelta(days=days)).isoformat(), "frameworks": {"soc2-2017": {"readiness": pct}}}))
        env.portal.commit(f"status {days}")
    html = _admin(env).get("/admin").text
    assert html.count('<details class="readings"><summary>Readings (2)</summary>') == 1          # soc2 only; iso27001 has none
    assert '<details class="readings" open' not in html and "<details open" not in html
    block = html.split('<details class="readings">', 1)[1].split("</details>", 1)[0]
    assert re.findall(r"<th scope=\"col\">(.*?)</th>", block) == ["Date (UTC)", "Readiness", '<span class="vh">Position</span>']
    rows = re.findall(r"<tr><td><time datetime=\"[^\"]+\">(.*?)</time></td><td[^>]*>(.*?)</td><td>(.*?)</td></tr>", block)
    assert [(r[1], r[2]) for r in rows] == [("12%", "Oldest"), ("18%", "Newest")]
    assert rows[0][0] == f"{(now - timedelta(days=12)).day} {(now - timedelta(days=12)):%b}, {(now - timedelta(days=12)):%H:%M}"
    assert "<caption" in block and "readiness readings" in block


def test_audit_time_column_names_the_zone_once_and_empty_objects_read_none(env):
    c = _admin(env)
    env.portal.audit(None, "system.nothing", "")
    html = c.get("/admin/audit").text
    table = html.split("<table", 1)[1].split("</table>", 1)[0]
    heads = [re.sub(r"<[^>]+>", "", h) for h in re.findall(r"<th[^>]*>(.*?)</th>", table)]
    assert heads == ["Time (UTC)", "Actor", "Action", "Object"]
    assert "UTC" not in re.sub(r"<[^>]+>", "", table.split("</thead>", 1)[1])                       # not repeated on every row
    assert 'data-label="Time (UTC)"' in table and 'data-label="Time"' not in table              # the stacked label is right
    assert re.search(r'<td role="cell" data-label="Object"><span aria-hidden="true">&mdash;</span><span class="vh">none</span></td>', table)
    assert '<td data-label="Object"></td>' not in table


def test_brief_reports_a_damaged_manifest_line_instead_of_failing(env):
    _seed_failing(env)
    manifest = env.portal.ctx().store.manifest
    lines = manifest.read_text(encoding="utf-8").splitlines()
    manifest.write_text("\n".join([lines[0], "{not json", *lines[1:]]) + "\n", encoding="utf-8", newline="\n")
    c = _admin(env)
    n = env.portal.db.one("SELECT COUNT(*) FROM audit_log WHERE action='admin.view_dashboard'")[0]
    r = c.get("/admin")
    assert r.status_code == 200
    html = r.text
    assert "The evidence store could not be read: line 2 is damaged." in html
    assert 'class="stamp bad"' in html and "is <b>intact</b>" not in html and "every" not in html.split("</h1>")[0]
    assert "<h1>The evidence store for Demo Portal Co could not be read.</h1>" in html
    assert env.portal.db.one("SELECT COUNT(*) FROM audit_log WHERE action='admin.view_dashboard'")[0] == n + 1
    idx = re.search(r'<nav class="index".*?</nav>', html, re.S).group(0)
    for target in re.findall(r'href="#([\w-]+)"', idx):
        assert f'id="{target}"' in html, target


@pytest.mark.parametrize("bad", ["[1]", "5", '"text"', "null", "{}", '{"id": "EV-000009", "seq": 9}',
                                 '{"id": "EV-000009", "seq": 9, "path": 7, "sha256": "x", "collected_at": "x"}'])
def test_any_damaged_manifest_line_gets_the_failure_page(env, bad):
    _seed_failing(env)
    manifest = env.portal.ctx().store.manifest
    lines = manifest.read_text(encoding="utf-8").splitlines()
    manifest.write_text("\n".join([lines[0], bad, *lines[1:]]) + "\n", encoding="utf-8", newline="\n")
    c = _admin(env)
    n = env.portal.db.one("SELECT COUNT(*) FROM audit_log WHERE action='admin.view_dashboard'")[0]
    r = c.get("/admin")
    assert r.status_code == 200
    html = r.text
    assert "The evidence store could not be read: line 2 is damaged." in html
    assert "intact" not in html and "Evidence notes" not in html
    assert 'id="evidence"' in html                                                  # the index link still has its target
    assert env.portal.db.one("SELECT COUNT(*) FROM audit_log WHERE action='admin.view_dashboard'")[0] == n + 1


# ---- admin.readiness_trend: one git call when the repository has not moved
def _trend_repo(tmp_path, readings):
    d = tmp_path / "client"
    d.mkdir()
    for args in (["init", "-q"], ["config", "user.email", "t@example.com"], ["config", "user.name", "t"]):
        subprocess.run(["git", "-C", str(d), *args], check=True)
    (d / "status").mkdir()
    for at, pct in readings:
        _commit_reading(d, at, pct)
    return d


def _commit_reading(d, at, pct):
    (d / "status" / "latest.json").write_text(json.dumps({"generated_at": at, "frameworks": {"soc2-2017": {"readiness": pct}}}))
    subprocess.run(["git", "-C", str(d), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(d), "commit", "-q", "-m", at], check=True)


def _count_git(monkeypatch):
    from trustportal import admin
    calls, real = [], subprocess.run

    def counting(cmd, *a, **k):
        calls.append(cmd[3] if cmd[:3] == ["git", "-C", cmd[2]] else cmd)
        return real(cmd, *a, **k)
    monkeypatch.setattr(admin.subprocess, "run", counting)
    return calls


def test_trend_is_cached_on_the_head_commit(tmp_path, monkeypatch):
    from trustportal import admin
    d = _trend_repo(tmp_path, [("2026-12-01T02:00:00+00:00", 10.0), ("2026-12-05T02:00:00+00:00", 20.0), ("2026-12-09T02:00:00+00:00", 30.0)])
    calls = _count_git(monkeypatch)
    first = admin.readiness_trend(d)
    assert [p["readiness"]["soc2-2017"] for p in first] == [10.0, 20.0, 30.0]
    assert calls == ["rev-parse", "log", "show", "show", "show"]
    calls.clear()
    second = admin.readiness_trend(d)
    assert second == first and calls == ["rev-parse"]                       # one call, no log, no show
    second.append({"at": "x"})                                              # callers cannot damage the cache
    assert admin.readiness_trend(d) == first
    calls.clear()
    _commit_reading(d, "2026-12-12T02:00:00+00:00", 40.0)                   # a new commit moves HEAD
    third = admin.readiness_trend(d)
    assert [p["readiness"]["soc2-2017"] for p in third] == [10.0, 20.0, 30.0, 40.0] and "log" in calls
    calls.clear()
    assert admin.readiness_trend(d) == third and calls == ["rev-parse"]
    calls.clear()
    admin.readiness_trend(d, limit=2)                                       # another window is another entry
    assert "log" in calls
    assert len(admin._TREND_CACHE) == 2


def test_trend_without_history_or_commits_is_empty_and_cheap(tmp_path, monkeypatch):
    from trustportal import admin
    repo = tmp_path / "empty"
    repo.mkdir()
    subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
    calls = _count_git(monkeypatch)
    plain = tmp_path / "plain"
    plain.mkdir()
    assert admin.readiness_trend(plain) == [] and calls == []               # not a repository: no git call at all
    assert admin.readiness_trend(repo) == [] and calls == ["rev-parse"]     # no commits yet
    assert not admin._TREND_CACHE


def test_trend_cache_is_bounded(tmp_path, monkeypatch):
    from trustportal import admin
    d = _trend_repo(tmp_path, [("2026-12-01T02:00:00+00:00", 10.0)])
    for limit in range(1, admin._TREND_CACHE_MAX + 6):
        admin.readiness_trend(d, limit=limit)
    assert len(admin._TREND_CACHE) <= admin._TREND_CACHE_MAX
