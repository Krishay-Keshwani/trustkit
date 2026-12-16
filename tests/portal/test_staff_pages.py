"""Dossier pages for staff: policies, policy reader, training, module quiz, My controls. Markup and states only;
behaviour (acknowledging, scoring, uploading) is covered in test_portal_features.py. Synthetic users only."""
import re
from datetime import datetime, timezone

import yaml

from trustkit import content as tk_content
from trustkit import policies as kit_policies

PID = "POL-103"
MOD = "security-awareness"


def _text(html: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


def _clock(env, y=2026, m=12, d=15, h=9):
    env.portal._clock = lambda: datetime(y, m, d, h, 0, tzinfo=timezone.utc)


def _staff(env, email="alice@example.com"):
    env.add(email, "employee")
    return env.login(email)


def _ack(env, c, version):
    return c.post(f"/policies/{PID}/ack", data={"csrf": env.csrf(c, f"/policies/{PID}"), "version": version})


# ------------------------------------------------------------------ policies
def test_policy_page_shows_form_then_acknowledged_state(env):
    _clock(env)
    ver = env.approve_policy(PID, by="CEO").meta.version
    f = kit_policies.find_policy(env.dir, PID).path                                    # a hand-edited approver email
    f.write_text(kit_policies.set_front_matter(f.read_text(encoding="utf-8"), {"approved_by": '"boss@example.com"'}),
                 encoding="utf-8", newline="")
    c = _staff(env)
    html = c.get(f"/policies/{PID}").text
    form = re.search(rf'<form method="post" action="/policies/{PID}/ack">(.*?)</form>', html, re.S)
    assert form, "acknowledge form missing before acknowledging"
    assert 'name="csrf"' in form.group(1) and f'name="version" value="{ver}"' in form.group(1)
    assert "I have read and acknowledge this policy" in form.group(1) and "btn-primary" in form.group(1)
    assert html.count(f'action="/policies/{PID}/ack"') == 1                           # one form, one button
    assert "boss@example.com" not in html                                              # an approver's email is never shown
    assert f"Version {ver}" in _text(html) and "Owner role" in html and "Review due" in html
    assert "approved 15 Dec 2026" in _text(html)

    assert _ack(env, c, ver).status_code == 303
    html = c.get(f"/policies/{PID}").text
    assert f'action="/policies/{PID}/ack"' not in html and "I have read and acknowledge" not in html
    assert "Acknowledged on 15 Dec 2026" in _text(html) and 'class="status pass"' in html


def test_policy_body_is_markdown_but_never_raw_html(env):
    _clock(env)
    env.approve_policy(PID)
    f = kit_policies.find_policy(env.dir, PID).path
    f.write_text(f.read_text(encoding="utf-8") + "\n\nSee [the wiki](https://example.com/x) <script>alert(1)</script> <b>raw</b>\n",
                 encoding="utf-8", newline="")
    html = _staff(env).get(f"/policies/{PID}").text
    assert "<script>alert(1)" not in html and "<b>raw</b>" not in html and "&lt;script&gt;" in html
    assert re.search(r'<div class="prose">.*<h[1-6]', html, re.S)                      # the body is rendered markdown in the reading column


def test_policies_list_rows_headline_and_states(env):
    _clock(env)
    ver = env.approve_policy(PID).meta.version
    c = _staff(env)
    html = c.get("/policies").text
    assert re.search(r"<h1>\s*You have acknowledged 0 of 1 policy\.\s*</h1>", html)
    row = re.search(r'<li class="row[^"]*">(.*?)</li>', html, re.S).group(1)
    assert f'href="/policies/{PID}"' in row and f"Version {ver}" in _text(row) and "Approved 15 Dec 2026" in _text(row)
    assert "Due 14 Jan" in _text(row) and "Read and acknowledge" in _text(row)
    assert "Access Control Policy" not in html                                           # unapproved policies are not listed
    _ack(env, c, ver)
    html = c.get("/policies").text
    assert re.search(r"<h1>\s*The policy is acknowledged\.\s*</h1>", html)
    row = re.search(r'<li class="row[^"]*">(.*?)</li>', html, re.S).group(1)
    assert "Acknowledged 15 Dec" in _text(row) and 'class="status pass"' in row


def test_policies_list_empty_state(env):
    html = _staff(env).get("/policies").text
    assert 'class="empty"' in html and "No policies to acknowledge yet." in html
    assert "<ul class=\"rows\"" not in html


def test_overdue_policy_row_is_marked_overdue(env):
    _clock(env, 2026, 10, 1)
    env.approve_policy(PID)
    _clock(env)
    html = _staff(env, "late@example.com").get("/policies").text           # joined after approval: full window, not overdue
    assert "Overdue since" not in html
    env.portal.db.run("UPDATE users SET created_at='2026-09-01T00:00:00+00:00' WHERE email='late@example.com'")
    html = env.login("late@example.com").get("/policies").text
    assert "Overdue since 31 Oct" in _text(html)


# ------------------------------------------------------------------ training
def _questions(c, mid=MOD):
    html = c.get(f"/training/{mid}").text
    return html, tk_content.load_training()[mid]


def test_training_module_has_fieldset_and_legend_per_question_and_radio_names(env):
    c = _staff(env)
    html, m = _questions(c)
    n = len(m.questions)
    form = re.search(rf'<form method="post" action="/training/{MOD}">(.*?)</form>', html, re.S).group(1)
    assert form.count("<fieldset") == n and form.count("<legend") == n
    assert 'name="csrf"' in form and form.count('type="submit"') == 1
    names = re.findall(r'<input type="radio" name="(q\d+)"', form)
    assert sorted(set(names)) == sorted(f"q{i}" for i in range(n))
    for i, q in enumerate(m.questions):
        assert names.count(f"q{i}") == len(q.options)
    labels = re.findall(r"<label[^>]*>(.*?)</label>", form, re.S)
    assert len(labels) == sum(len(q.options) for q in m.questions)                   # every radio sits in a label
    assert all(re.search(r'<input type="radio"', x) and _text(x) for x in labels)
    assert f"Pass mark {m.pass_score}%" in _text(html)
    assert not re.search(r"<input[^>]*\bchecked\b", form)                             # nothing pre-selected, so no answers leaked


def test_training_module_shows_completed_state_and_keeps_the_quiz_for_retakes(env):
    _clock(env)
    c = _staff(env)
    m = tk_content.load_training()[MOD]
    right = {f"q{i}": str(q.answer) for i, q in enumerate(m.questions)}
    r = c.post(f"/training/{MOD}", data={"csrf": env.csrf(c, f"/training/{MOD}"), **right})
    assert r.status_code == 303 and r.headers["location"] == "/training"
    flash = c.get("/training").text
    assert f"Passed {m.title} with 100%." in flash                                     # the route's own flash is shown
    assert re.search(r"<h1>\s*You have completed 1 of \d+ courses\.\s*</h1>", flash)
    assert "Completed 15 Dec" in _text(flash) and "100%" in _text(flash) and 'class="status pass"' in flash
    page = c.get(f"/training/{MOD}").text
    assert "Completed 15 Dec 2026 with 100%" in _text(page) and "retake" in page.lower()
    assert page.count("<fieldset") == len(m.questions)


def test_training_list_rows_and_due_labels(env):
    _clock(env)
    c = _staff(env)
    html = c.get("/training").text
    mods = tk_content.load_training()
    assert re.search(rf"<h1>\s*You have completed 0 of {len(mods)} courses\.\s*</h1>", html)
    row = re.search(rf'<li class="row[^"]*">((?:(?!</li>).)*?/training/{MOD}.*?)</li>', html, re.S).group(1)
    t = _text(row)
    assert f'href="/training/{MOD}"' in row and f"{mods[MOD].minutes} minutes" in t and f"Pass mark {mods[MOD].pass_score}%" in t
    assert "Due 13 Feb" in t                                                            # 60 days from joining (15 Dec 2026)


def test_training_module_title_and_questions_are_escaped(env):
    base = tk_content.load_training()[MOD].model_dump()
    base["questions"][0]["q"] = "Which is <b>bold</b>?"
    (env.dir / "training").mkdir()
    (env.dir / "training" / "hostile.yaml").write_text(
        yaml.safe_dump({**base, "id": "hostile", "title": "<i>Hostile</i> course"}), encoding="utf-8")
    c = _staff(env)
    for path in ("/training", "/training/hostile"):
        html = c.get(path).text
        assert "<i>Hostile</i>" not in html and "&lt;i&gt;Hostile&lt;/i&gt;" in html
    assert "<b>bold</b>" not in c.get("/training/hostile").text


# ------------------------------------------------------------------ My controls
def test_owner_without_controls_sees_empty_state(env):
    env.add("none@example.com", "owner", owner_roles=["No Such Role"])
    html = env.login("none@example.com").get("/owner").text
    assert 'class="empty"' in html and "No controls are assigned to your owner roles." in html
    assert re.search(r"<h1>\s*No controls are assigned to you\.\s*</h1>", html)
    assert "/owner/upload" not in html and 'class="finding' not in html


def test_owner_rows_render_as_findings_with_upload_form(env):
    env.add("olivia@example.com", "owner", owner_roles=["People Lead"])
    html = env.login("olivia@example.com").get("/owner").text
    assert re.search(r"<h1>[^<]*needs? attention\.\s*</h1>", html)
    first = re.search(r'<article class="finding[^"]*" id="([A-Z]+-\d+)"[^>]*>', html)
    c = env.portal.ctx()
    mine = sorted(x.id for x in c.catalog.controls_for(c.program.frameworks) if x.owner_role == "People Lead")
    assert first and first.group(1) == mine[0]                                            # nothing passes yet: by id
    art = re.search(r'<article class="finding[^"]*" id="HR-01"[^>]*>(.*?)</article>', html, re.S).group(1)
    t = _text(art)
    assert "HR-01" in t and "Owner role People Lead" in t and "annual" in t.lower()
    assert 'class="status no-evidence"' in art and "Needs evidence" in t
    assert "HR-01.M1" in t and "HR-01.A1" in t
    form = re.search(r'<form[^>]*action="/owner/upload"[^>]*>(.*?)</form>', art, re.S).group(1)
    assert 'enctype="multipart/form-data"' in art and 'name="csrf"' in form and 'name="file"' in form and 'name="note"' in form
    assert 'name="spec"' in form and "HR-01.M1" in form and "HR-01.A1" not in form    # only manual specs take uploads
    for name in ("file", "note"):                                                          # every field has its label
        fid = re.search(rf'<input[^>]*name="{name}"[^>]*id="([^"]+)"|<input[^>]*id="([^"]+)"[^>]*name="{name}"', form)
        fid = next(g for g in fid.groups() if g)
        assert f'for="{fid}"' in form
    assert ".pdf" not in t and "Up to" in t                                               # the list is in the margin, once
    assert "<style" not in html and ' style="' not in html


def test_owner_page_shows_failing_since_and_last_evidence(env):
    from datetime import timedelta
    now = env.portal.now()
    store = env.portal.ctx().store
    store.add_bytes(b"{}", name="devices.jsonl", now=now - timedelta(days=5), meta={"source": "portal", "dataset": "devices"})
    for days in (4, 2):
        store.add_bytes(b"{}", name="c.json", now=now - timedelta(days=days),
                        meta={"source": "sql", "check": "sql.devices.unencrypted", "result": "fail"})
    env.add("it@example.com", "owner", owner_roles=["Head of IT"])
    html = env.login("it@example.com").get("/owner").text
    since = now - timedelta(days=4)
    art = re.search(r'<article class="finding[^"]*" id="END-01"[^>]*>(.*?)</article>', html, re.S).group(1)
    t = _text(art)
    assert f"Failing since {since.day} {since:%b}" in t
    last = now - timedelta(days=2)
    assert f"Last evidence EV-000003 on {last.day} {last:%b}" in t
    assert 'class="finding st-fail"' in html and "Failing" in t


def test_owner_margin_ledger_counts_by_status(env):
    env.add("olivia@example.com", "owner", owner_roles=["People Lead"])
    html = env.login("olivia@example.com").get("/owner").text
    margin = re.search(r'<aside class="margin"[^>]*>(.*?)</aside>', html, re.S).group(1)
    n = len(re.findall(r'<article class="finding', html))
    assert re.search(r"Your controls", margin) and "Your owner roles" in margin and "People Lead" in margin
    ledger = re.search(r'<ul class="ledger">(.*?)</ul>', margin, re.S).group(1)
    assert re.search(rf'<li><span class="status no-evidence"><i class="mk need" aria-hidden="true"></i>Needs evidence</span><span>{n}</span></li>', ledger), ledger


def _owner_html(env, roles=("People Lead",), email="olivia@example.com"):
    env.add(email, "owner", owner_roles=list(roles))
    return env.login(email)


def test_owner_findings_have_accessible_names_and_one_list_of_file_types(env):
    c = _owner_html(env)
    html = c.get("/owner").text
    arts = re.findall(r'<article class="finding[^"]*" id="([A-Z]+-\d+)" aria-labelledby="([^"]+)">', html)
    assert arts and all(lab == f"{cid}-h" and f'<h3 id="{cid}-h">' in html for cid, lab in arts)
    assert len(arts) == html.count("<article")
    sums = re.findall(r'<summary class="btn btn-plain">(.*?)</summary>', html, re.S)
    assert sums and all(re.fullmatch(r'Add evidence<span class="vh"> for [A-Z]+-\d+</span>', x) for x in sums)
    # the accepted types are listed once, in a margin note the file inputs refer to
    assert re.sub(r'accept="[^"]*"', "", html).count(".docx") == 1 and html.count('id="accepted-types"') == 1
    note = re.search(r'<div class="mnote" id="accepted-types">(.*?)</div>', html, re.S).group(1)
    assert ".pdf" in note and ".docx" in note and "Accepted file types" in note
    inputs = re.findall(r'<input[^>]*type="file"[^>]*>', html)
    assert inputs and all("accepted-types" in re.search(r'aria-describedby="([^"]+)"', i).group(1) for i in inputs)
    assert all(i.count("aria-describedby=") == 1 for i in inputs)
    assert all(re.search(r'accept="[^"]*\.pdf', i) for i in inputs)                      # the picker is still filtered


def test_owner_flash_sits_at_the_top_of_the_controls_and_only_once(env):
    c = _owner_html(env)
    r = c.post("/owner/upload", data={"csrf": env.csrf(c, "/owner"), "spec": "HR-01.M1"})
    assert r.status_code == 303 and r.headers["location"] == "/owner"
    html = c.get("/owner").text
    msg = "Choose a file to upload."
    assert html.count(msg) == 1 and html.count('role="status"') == 1
    assert html.index('id="controls-h"') < html.index(msg) < html.index("<article")
    assert html.index(msg) > html.index("<main")
    assert msg not in c.get("/owner").text                                                # shown once, then gone


def test_failed_quiz_flash_sits_between_the_quiz_heading_and_the_form(env):
    _clock(env)
    c = _staff(env)
    m = tk_content.load_training()[MOD]
    r = c.post(f"/training/{MOD}", data={"csrf": env.csrf(c, f"/training/{MOD}")})
    assert r.status_code == 303 and r.headers["location"] == f"/training/{MOD}"
    html = c.get(f"/training/{MOD}").text
    msg = f"Score 0%; {m.pass_score}% is needed to pass. Try again."
    assert html.count(msg) == 1 and html.count('role="status"') == 1
    form = html.index(f'<form method="post" action="/training/{MOD}">')
    assert html.index('id="quiz-h"') < html.index(msg) < form
    assert html.index(msg) > html.index('id="quiz"')
    assert "<main" in html and html.index("<h1>") < html.index(msg)                       # not above the page heading
    assert msg not in c.get(f"/training/{MOD}").text


def test_other_pages_keep_the_flash_at_the_top_of_main(env):
    _clock(env)
    ver = env.approve_policy(PID).meta.version
    c = _staff(env)
    _ack(env, c, ver)
    html = c.get("/policies").text
    assert html.index("<main") < html.index('role="status"') < html.index("<h1>")


def test_policy_list_later_due_mark_is_not_a_radio_and_keeps_word(env):
    _clock(env)
    env.approve_policy(PID)
    html = _staff(env).get("/policies").text
    row = re.search(r'<li class="row[^"]*">(.*?)</li>', html, re.S).group(1)
    assert '<i class="mk hollow" aria-hidden="true"></i>Due 14 Jan' in row


def test_owner_excluded_control_is_a_quiet_card_without_upload_form(env):
    f = env.dir / "program.yaml"
    data = yaml.safe_load(f.read_text(encoding="utf-8"))
    data["exclusions"] = [{"control": "DAT-12", "reason": "No such systems exist here."}]
    f.write_text(yaml.safe_dump(data), encoding="utf-8")
    c = _owner_html(env, ("Head of IT",), "it@example.com")
    html = c.get("/owner").text
    art = re.search(r'<article class="finding st-excluded quiet"[^>]* id="DAT-12"[^>]*>(.*?)</article>', html, re.S)
    assert art, "excluded card missing"
    t = _text(art.group(1))
    assert "Excluded" in t and "/owner/upload" not in art.group(1) and "<form" not in art.group(1)
    assert "DAT-12.M1" not in art.group(1)
    other = re.search(r'<article class="finding st-no-evidence" id="AST-10"[^>]*>(.*?)</article>', html, re.S).group(1)
    assert "/owner/upload" in other
    ledger = re.search(r'<ul class="ledger">(.*?)</ul>', html, re.S).group(1)
    counts = [int(x) for x in re.findall(r"<span>(\d+)</span></li>", ledger)]
    assert sum(counts) == html.count("<article") and "Excluded" in ledger                  # the counts add up


def test_owner_cards_are_ordered_failing_first(env):
    from datetime import timedelta
    now = env.portal.now()
    store = env.portal.ctx().store
    store.add_bytes(b"{}", name="devices.jsonl", now=now - timedelta(days=5), meta={"source": "portal", "dataset": "devices"})
    store.add_bytes(b"{}", name="c.json", now=now - timedelta(days=2),
                    meta={"source": "sql", "check": "sql.devices.unencrypted", "result": "fail"})
    c = _owner_html(env, ("Head of IT",), "it@example.com")
    html = c.get("/owner").text
    ids = re.findall(r'<article class="finding[^"]*" id="([A-Z]+-\d+)"', html)
    assert ids[0] == "END-01" and "Failing first, longest-failing at the top, then by status" in html
