"""Admin and reviewer pages in the Dossier style: people, policy approvals, access reviews, vendors, trust requests.
Headline sentences, designed empty states, the confirmation step in front of destructive forms, progress counts,
and no email address anywhere it is not shown today (the people list and the requests list)."""
import hashlib
import html as htmllib
import re
from types import SimpleNamespace

import pytest

from trustkit import accessreview as ar
from trustportal import content, views

QID = "vendor-security-lite"
EMAIL = re.compile(r"[\w.+-]{2,}@[\w-]+(?:\.[\w-]+)+")           # a masked address ("a***@example.com") does not match


def h1(page: str) -> str:
    m = re.search(r"<h1>(.*?)</h1>", page, re.S)
    assert m, "no h1"
    return " ".join(htmllib.unescape(re.sub(r"<[^>]+>", "", m.group(1))).split())


def text(page: str) -> str:
    return " ".join(htmllib.unescape(re.sub(r"<[^>]+>", " ", page)).split())


def _admin(env):
    env.add("root@example.com", "admin", name="Rosa Root")
    return env.login("root@example.com")


def _signed_in_staff(env, email, role="employee", name=""):
    env.add(email, role, name=name)
    env.login(email)


def forms(page: str) -> list[tuple[str, str]]:
    """[(action, inner html)] of every POST form."""
    return re.findall(r'<form method="post" action="([^"]+)"[^>]*>(.*?)</form>', page, re.S)


def no_new_emails(page: str):
    found = EMAIL.findall(page)
    assert not found, f"unexpected addresses on the page: {found}"


# ------------------------------------------------------------------ headline helpers (pure)
def test_headline_sentences_are_built_from_counts():
    assert views.people_headline(12, 2) == "12 people have access. Two invitations are pending."     # spelled to nine, digits after
    assert views.people_headline(3, 0) == "Three people have access."
    assert views.people_headline(2, 1) == "Two people have access. One invitation is pending."
    assert views.people_headline(1, 0) == "You are the only person with access."
    assert views.approvals_headline(0, 0) == "No policies have been added yet."
    assert views.approvals_headline(5, 2) == "Two policies are waiting for approval."
    assert views.approvals_headline(5, 1) == "One policy is waiting for approval."
    assert views.approvals_headline(5, 0) == "All 5 policies are approved."
    assert views.approvals_headline(1, 0) == "The policy is approved."
    assert views.campaigns_headline([]) == "No access reviews have been started."
    assert views.requests_headline(0, 0) == "No one has asked for documents yet."
    assert views.requests_headline(4, 3) == "Three requests are waiting for a decision."
    assert views.requests_headline(4, 1) == "One request is waiting for a decision."
    assert views.requests_headline(4, 0) == "No requests are waiting for a decision."
    assert views.vendors_headline(0, 0) == "No vendor questionnaires have been sent."
    assert views.vendors_headline(3, 2) == "Two questionnaires are waiting for a vendor to submit."
    assert views.vendors_headline(2, 0) == "All 2 questionnaires are submitted."
    assert views.vendors_headline(1, 0) == "The questionnaire has been submitted."


# ------------------------------------------------------------------ people
def test_people_headline_counts_active_and_pending_invitations(env):
    c = _admin(env)
    _signed_in_staff(env, "seen@example.com")
    env.add("new1@example.com", "employee")
    env.add("new2@example.com", "owner", owner_roles=["Head of IT"])
    env.add("gone@example.com", "employee")
    env.portal.revoke_user("gone@example.com")
    page = c.get("/admin/users").text
    assert h1(page) == "Four people have access. Two invitations are pending."
    t = text(page)
    assert "Revoked" in t and "Invited" in t and "Active" in t


def test_people_only_you_has_designed_empty_state(env):
    page = _admin(env).get("/admin/users").text
    assert h1(page) == "You are the only person with access."
    assert 'class="empty"' in page and "Nobody else has been given access yet." in text(page)
    assert "Revoke" not in text(re.search(r"<main.*?</main>", page, re.S).group(0))       # nothing to revoke but yourself


def test_people_revoke_is_a_disclosure_holding_the_original_form(env):
    c = _admin(env)
    env.add("pat@example.com", "employee", name="Pat Person")
    uid = env.portal.user_by_email("pat@example.com")["id"]
    root = env.portal.user_by_email("root@example.com")["id"]
    page = c.get("/admin/users").text
    m = re.search(r'<details class="confirm">(.*?)</details>', page, re.S)
    assert m, "no confirmation disclosure"
    body = m.group(1)
    assert "<summary>" in body and "Revoke access" in body.split("</summary>")[0]
    assert f'<form method="post" action="/admin/users/{uid}/revoke">' in body       # the route's own POST form, inside the disclosure
    assert 'name="csrf"' in body and "Revoke Pat Person&#39;s access" in body
    assert "straight away" in body                                                  # the consequence is stated
    assert page.count('<details class="confirm">') == 1                             # none for yourself or for nobody
    assert f"/admin/users/{root}/revoke" not in page
    # the disclosure's form still works exactly as before
    r = env.post(c, f"/admin/users/{uid}/revoke", page="/admin/users")
    assert r.status_code == 303 and env.portal.user_by_email("pat@example.com")["revoked_at"]
    assert "Access revoked." in c.get("/admin/users").text


def test_people_form_fields_keep_names_and_are_labelled(env):
    page = _admin(env).get("/admin/users").text
    form = dict(forms(page))["/admin/users"]
    for name in ("email", "name", "role", "owner_roles", "expires", "csrf"):
        assert f'name="{name}"' in form, name
    for fid in ("f-email", "f-name", "f-role", "f-owner_roles", "f-expires"):
        assert f'<label for="{fid}">' in form and f'id="{fid}"' in form, fid
    assert 'aria-describedby="f-email-help"' in form and 'id="f-expires-help"' in form
    assert "<option>guest</option>" not in form and ">admin<" in form.lower()


def test_people_table_is_labelled_and_stacks(env):
    c = _admin(env)
    env.add("pat@example.com", "employee", name="Pat Person")
    page = c.get("/admin/users").text
    assert re.search(r'<table class="tbl" role="table">\s*<caption class="vh">People</caption>', page)       # named by its caption, nothing else
    assert page.count('<th scope="col" role="columnheader"') == 3 and 'data-label="Person"' in page and 'data-label="Role"' in page
    assert 'role="row"' in page and 'role="cell"' in page and 'role="rowgroup"' in page          # semantics survive display:block
    assert "pat@example.com" in page                                                # emails stay where they are today


def test_people_list_does_not_widen_who_sees_it(env):
    env.add("emp@example.com", "employee")
    assert env.login("emp@example.com").get("/admin/users").status_code == 403


# ------------------------------------------------------------------ policy approvals
def test_approvals_empty_when_the_client_has_no_policies(env):
    page = _admin(env).get("/admin/policies").text
    assert h1(page) == "No policies have been added yet."
    assert 'class="empty"' in page
    assert dict(forms(page)).keys() >= {"/admin/policies/record-acks", "/admin/policies/record-set"}
    no_new_emails(page)


def test_approvals_waiting_headline_and_empty_waiting_state(env):
    c = _admin(env)
    env.approve_policy("POL-103")
    pols = content.policies(env.portal)
    waiting = [x for x in pols.values() if not x["approved"]]
    assert len(waiting) >= 2
    n_wait = len(waiting)
    lead = f"{views._count_word(n_wait)} {'policy is' if n_wait == 1 else 'policies are'}"          # 19 policies are, in the shipped set
    page = c.get("/admin/policies").text
    assert h1(page) == f"{lead} waiting for approval."
    assert 'id="waiting"' in page and all(x["title"] in page for x in waiting)
    assert "Pending" in text(page) and "Approved" in text(page)
    for x in waiting:                                                                 # approve everything
        env.approve_policy(x["id"])
    page = c.get("/admin/policies").text
    n = len(content.policies(env.portal))
    assert h1(page) == f"All {n} policies are approved."
    assert "No policies are waiting for approval." in text(page) and 'class="empty"' in page


def test_approvals_acknowledgement_coverage_counts_active_staff_only(env):
    c = _admin(env)
    env.approve_policy("POL-103")
    env.add("emp@example.com", "employee")
    e = env.login("emp@example.com")
    env.post(e, "/policies/POL-103/ack", {"version": content.policies(env.portal)["POL-103"]["version"]}, page="/policies/POL-103")
    page = c.get("/admin/policies").text
    assert "1 of 2" in text(page)                                                    # root and emp are the staff
    env.portal.revoke_user("emp@example.com")
    assert "0 of 1" in text(c.get("/admin/policies").text)                           # a revoked person no longer counts


def test_approvals_record_forms_keep_routes_and_say_what_they_write(env):
    env.approve_policy("POL-103")
    page = _admin(env).get("/admin/policies").text
    f = dict(forms(page))
    assert "Record acknowledgements (POL-01.M2)" in f["/admin/policies/record-acks"]
    assert "Record approved policy set (POL-01.M1)" in f["/admin/policies/record-set"]
    assert "never email addresses" in text(page)
    assert re.search(r'<table class="tbl" role="table">\s*<caption class="vh">Approved policies and how many staff have acknowledged each</caption>', page)


# ------------------------------------------------------------------ access reviews
def _accounts(env):
    env.portal.write_dataset("accounts", "okta", [
        {"system": "okta", "email": "alice@example.com", "username": "alice@example.com", "status": "active", "is_admin": False},
        {"system": "okta", "email": "mallory@example.com", "username": "mallory", "status": "active", "is_admin": True},
        {"system": "okta", "email": "olivia@example.com", "username": "olivia", "status": "active"},
        {"system": "github", "email": "x@example.com", "username": "xgh", "status": "active"}])


def test_campaigns_empty_states(env):
    c = _admin(env)
    page = c.get("/admin/campaigns").text
    assert h1(page) == "No access reviews have been started."
    assert 'class="empty"' in page and "accounts" in text(page)
    assert '<form method="post" action="/admin/campaigns"' not in page              # no accounts: nothing to start from
    _accounts(env)
    page = c.get("/admin/campaigns").text
    form = dict(forms(page))["/admin/campaigns"]
    for name in ("system", "reviewer_role", "csrf"):
        assert f'name="{name}"' in form
    assert '<label for="f-system">' in form and '<label for="f-reviewer_role">' in form
    assert ">okta<" in form and ">github<" in form
    assert 'aria-describedby="f-reviewer_role-help"' in form and "Head of Engineering" in form
    no_new_emails(page)


def test_campaigns_headline_and_table(env):
    _accounts(env)
    c = _admin(env)
    env.add("olivia@example.com", "owner", owner_roles=["Head of Engineering"])
    env.post(c, "/admin/campaigns", {"system": "okta"}, page="/admin/campaigns")
    cid = ar.list_campaigns(env.portal.ctx())[0].id
    page = c.get("/admin/campaigns").text
    assert h1(page) == "Access review of okta: 0 of 3 decisions made."
    assert f'href="/reviews/{cid}"' in page and "0 of 3" in text(page) and "Open" in text(page)
    assert '<th scope="col"' in page and 'data-label="Progress"' in page and '<caption class="vh">Access review campaigns</caption>' in page
    ar.decide(env.portal.ctx(), cid, 1, "keep")
    assert h1(c.get("/admin/campaigns").text) == "Access review of okta: 1 of 3 decisions made."
    no_new_emails(page)


def _two_reviews(env):
    _accounts(env)
    env.add("root@example.com", "admin")
    env.add("olivia@example.com", "owner", owner_roles=["Head of Engineering"], name="Olivia Owner")
    a = env.login("root@example.com")
    env.post(a, "/admin/campaigns", {"system": "okta"}, page="/admin/campaigns")
    return a, env.login("olivia@example.com"), ar.list_campaigns(env.portal.ctx())[0].id


def test_reviews_list_and_empty_state(env):
    env.add("olivia@example.com", "owner", owner_roles=["Head of Engineering"])
    o = env.login("olivia@example.com")
    page = o.get("/reviews").text
    assert h1(page) == "No access reviews are assigned to you." and 'class="empty"' in page
    _accounts(env)
    env.add("root@example.com", "admin")
    a = env.login("root@example.com")
    env.post(a, "/admin/campaigns", {"system": "okta"}, page="/admin/campaigns")
    page = o.get("/reviews").text
    assert h1(page) == "Two accounts are waiting for your decision."                  # olivia's own account is not hers to decide
    assert 'id="sys-okta"' in page and "0 of 3 decided" in text(page)                # grouped by system with progress
    no_new_emails(page)


def test_review_page_progress_decisions_and_form_fields(env):
    a, o, cid = _two_reviews(env)
    camp = ar.load_campaign(env.portal.ctx(), cid)
    page = o.get(f"/reviews/{cid}").text
    assert h1(page) == "Access review of okta: 0 of 3 decisions made."
    assert "0 of 3 decided" in text(page)
    f = dict(forms(page))
    save = f[f"/reviews/{cid}/save"]
    for i in camp.items:
        if i.username == "olivia":                                                    # the reviewer's own account: no decision
            assert f'name="d_{i.n}"' not in save and "your own access" in save
            continue
        assert f'name="d_{i.n}" value="keep"' in save and f'name="d_{i.n}" value="revoke"' in save
        assert f'name="n_{i.n}"' in save and f'<label class="vh" for="note-{i.n}">' in save
    assert 'name="csrf"' in save and f"/reviews/{cid}/complete" in f
    assert "<fieldset" in save and "<legend class=\"vh\">Decision for" in save
    assert "does not change" in text(page)                                            # revoke is only a record, said plainly
    # save one decision: the count and the headline move
    data = {"csrf": env.csrf(o, f"/reviews/{cid}"), "d_1": "keep"}
    assert o.post(f"/reviews/{cid}/save", data=data).status_code == 303
    page = o.get(f"/reviews/{cid}").text
    assert h1(page) == "Access review of okta: 1 of 3 decisions made." and "1 of 3 decided" in text(page)
    assert re.search(r'name="d_1" value="keep"[^>]*checked', page)
    assert "Saved 1 decisions." in text(page)
    no_new_emails(page)


def test_review_own_account_and_completed_state_keep_their_words(env):
    a, o, cid = _two_reviews(env)
    assert "your own access" in o.get(f"/reviews/{cid}").text
    data = {"csrf": env.csrf(o, f"/reviews/{cid}")}
    for i in ar.load_campaign(env.portal.ctx(), cid).items:
        if i.username != "olivia":
            data[f"d_{i.n}"] = "revoke" if i.username == "mallory" else "keep"
    o.post(f"/reviews/{cid}/save", data=data)
    # olivia's own row cannot be decided by her: an admin decides it
    own = [i for i in ar.load_campaign(env.portal.ctx(), cid).items if i.username == "olivia"][0]
    ar.decide(env.portal.ctx(), cid, own.n, "keep")
    o.post(f"/reviews/{cid}/complete", data={"csrf": env.csrf(o, f"/reviews/{cid}")})
    page = o.get(f"/reviews/{cid}").text
    assert h1(page) == "Access review of okta is complete: 3 decisions, 1 to revoke."
    t = text(page)
    assert "Accounts the client must revoke" in t and "mallory" in t and "never changes any system" in t
    assert "3 of 3 decided" in t and "Completed" in t
    assert f"/reviews/{cid}/save" not in page and f"/reviews/{cid}/complete" not in page
    no_new_emails(page)


# ------------------------------------------------------------------ vendors
def test_vendors_empty_state_and_invite_form(env):
    c = _admin(env)
    page = c.get("/admin/vendors").text
    assert h1(page) == "No vendor questionnaires have been sent."
    assert 'class="empty"' in page
    form = dict(forms(page))["/admin/vendors"]
    for name in ("vendor", "email", "questionnaire", "expires", "csrf"):
        assert f'name="{name}"' in form, name
    for fid in ("f-vendor", "f-email", "f-questionnaire", "f-expires"):
        assert f'<label for="{fid}">' in form, fid
    assert 'aria-describedby="f-expires-help"' in form
    no_new_emails(page)


def test_vendors_headline_table_and_detail(env):
    from trustkit import content as tk_content
    q = tk_content.load_questionnaires()[QID]
    first = q.all_questions()[0]
    c = _admin(env)
    for vendor, mail in (("Acme Hosting", "contact@vendor.example.com"), ("Beta Cloud", "b@vendor.example.com")):
        env.post(c, "/admin/vendors", {"vendor": vendor, "email": mail, "questionnaire": QID}, page="/admin/vendors")
    page = c.get("/admin/vendors").text
    assert h1(page) == "Two questionnaires are waiting for a vendor to submit."
    assert 'href="/admin/vendors/1"' in page and "Acme Hosting" in page and q.title in page and "Not submitted" in text(page)
    assert '<th scope="col"' in page and "<caption" in page
    no_new_emails(page)                                                                # contact addresses stay out of the page
    v = env.login("contact@vendor.example.com")
    v.post("/vendor/1", data={"csrf": env.csrf(v, "/vendor/1"), "action": "save", f"a_{first.id}": "yes"})
    d = c.get("/admin/vendors/1").text
    n = len(q.all_questions())
    assert h1(d) == f"Acme Hosting: 1 of {n} questions answered."
    assert first.text in d and "No answer yet." in d and 'href="/admin/vendors"' in d
    assert "nav class=\"index\"" in d and 'id="s1"' in d
    no_new_emails(d)


def test_vendor_detail_when_questionnaire_is_gone(env):
    c = _admin(env)
    env.post(c, "/admin/vendors", {"vendor": "Acme Hosting", "email": "contact@vendor.example.com", "questionnaire": QID}, page="/admin/vendors")
    env.portal.db.run("UPDATE vendor_invites SET questionnaire_id='retired-one'")
    page = c.get("/admin/vendors/1").text
    assert h1(page).startswith("Acme Hosting") and 'class="empty"' in page and "retired-one" in page
    assert c.get("/admin/vendors/99").status_code == 404


# ------------------------------------------------------------------ trust requests
def _docs(env):
    d = env.dir / "trustcenter" / "docs"
    d.mkdir(parents=True)
    (d / "pen-test-summary.txt").write_bytes(b"secret pen test content")
    return hashlib.sha256(b"pen-test-summary.txt").hexdigest()[:12]


def _ask(env, gated, name="Pat Prospect", company="Prospect Inc", mail="pat@prospect.example.com"):
    c = env.client()
    tok = env.csrf(c, f"/request-access?doc={gated}")
    assert c.post("/request-access", data={"csrf": tok, "doc": gated, "name": name, "company": company, "email": mail,
                                           "accept": "on"}).status_code == 200


def test_requests_empty_state(env):
    page = _admin(env).get("/admin/requests").text
    assert h1(page) == "No one has asked for documents yet." and 'class="empty"' in page


def test_requests_pending_deny_is_a_disclosure_and_approve_keeps_fields(env):
    gated = _docs(env)
    _ask(env, gated)
    _ask(env, gated, name="Quinn Query", mail="quinn@prospect.example.com")
    c = _admin(env)
    page = c.get("/admin/requests").text
    assert h1(page) == "Two requests are waiting for a decision."
    t = text(page)
    assert "Pat Prospect" in t and "Prospect Inc" in t and "Pen Test Summary" in t
    assert "pat@prospect.example.com" in page                                          # shown today, so shown here
    approve = [b for a, b in forms(page) if a == "/admin/requests/1/approve"][0]
    assert 'name="days"' in approve and 'name="csrf"' in approve and re.search(r'name="days"[^>]*value="\d+"', approve)
    assert '<label for="days-1">' in approve
    m = re.search(r'<details class="confirm">(?:(?!</details>).)*?/admin/requests/1/deny.*?</details>', page, re.S)
    assert m, "deny is not behind a disclosure"
    assert 'name="csrf"' in m.group(0) and "Deny Pat Prospect&#39;s request" in m.group(0)
    assert page.count('<details class="confirm">') == 2
    env.post(c, "/admin/requests/1/deny", page="/admin/requests")
    env.post(c, "/admin/requests/2/approve", {"days": "3"}, page="/admin/requests")
    page = c.get("/admin/requests").text
    assert h1(page) == "No requests are waiting for a decision."
    t = text(page)
    assert "Denied" in t and "Approved" in t and 'id="decided"' in page and "No requests are waiting" in t
    assert '<th scope="col"' in page and '<caption class="vh">Requests that have been decided</caption>' in page


def test_requests_expired_grant_is_called_expired(env):
    gated = _docs(env)
    _ask(env, gated)
    c = _admin(env)
    env.post(c, "/admin/requests/1/approve", {"days": "3"}, page="/admin/requests")
    env.portal.db.run("UPDATE access_requests SET expires_at='2020-01-01T00:00:00+00:00'")
    assert "Expired" in text(c.get("/admin/requests").text)


@pytest.mark.parametrize("path", ["/admin/users", "/admin/policies", "/admin/campaigns", "/admin/vendors", "/admin/requests",
                                  "/reviews"])
def test_pages_have_one_h1_a_dateline_and_no_inline_styles(env, path):
    page = _admin(env).get(path).text
    assert page.count("<h1>") == 1 and 'class="dateline"' in page
    assert " style=" not in page and "<style" not in page and "onclick=" not in page


def test_admin_view_models_do_not_write(env):
    """The page models only read: no audit entry, no evidence, no row changes."""
    _accounts(env)
    a = _admin(env)
    env.add("olivia@example.com", "owner", owner_roles=["Head of Engineering"])
    env.post(a, "/admin/campaigns", {"system": "okta"}, page="/admin/campaigns")
    env.post(a, "/admin/vendors", {"vendor": "Acme", "email": "c@vendor.example.com", "questionnaire": QID}, page="/admin/vendors")
    env.approve_policy("POL-103")

    def snapshot():
        tables = ("users", "policy_acks", "vendor_invites", "vendor_answers", "access_requests")
        rows = {t: [tuple(r) for r in env.portal.db.q(f"SELECT * FROM {t}")] for t in tables}
        manifest = env.portal.ctx().store.manifest
        return (env.portal.db.one("SELECT COUNT(*) FROM audit_log")[0], rows, manifest.read_bytes() if manifest.exists() else b"",
                [f.read_bytes() for f in sorted((env.dir / "campaigns").glob("*.yaml"))])

    before = snapshot()
    camps = ar.list_campaigns(env.portal.ctx())
    views.people_page(env.portal, 1)
    views.approvals_page(env.portal)
    views.vendors_page(env.portal)
    views.requests_page(env.portal)
    rows = views.campaign_rows(camps)
    views.by_system(rows)
    views.review_page(camps[0], "someone")
    inv = dict(env.portal.db.one("SELECT * FROM vendor_invites"))
    views.vendor_detail(inv, content.questionnaires(env.portal).get(QID), {})
    assert snapshot() == before


# ------------------------------------------------------------------ Task 7b review: true headlines, open-campaign progress, unique names, hostile text
def _camp(cid, system, status, n_items, n_decided, mine=0):
    """A campaign-shaped stand-in for the pure view helpers: n_items accounts, the first n_decided decided, the last `mine` the viewer's own."""
    items = [SimpleNamespace(n=k, decision="keep" if k <= n_decided else None,
                             person_id="me" if k > n_items - mine else f"p{k}") for k in range(1, n_items + 1)]
    return SimpleNamespace(id=cid, system=system, status=status, reviewer_role="Head of IT", items=items, evidence_id=None,
                           created_at="2026-12-01T00:00:00+00:00")


def test_reviews_headline_counts_only_what_the_viewer_can_decide():
    rows = views.campaign_rows([_camp("AR-1", "okta", "open", 5, 0, mine=1)], "me")
    assert rows[0]["yours"] == 4 and rows[0]["elsewhere"] == 1 and rows[0]["left"] == 5
    assert views.reviews_headline(rows) == "Four accounts are waiting for your decision."
    # only the reviewer's own account is left: nothing is waiting for them
    rows = views.campaign_rows([_camp("AR-1", "okta", "open", 3, 2, mine=1)], "me")
    assert views.reviews_headline(rows) == "Nothing is waiting for you. One account is decided by someone else."
    rows = views.campaign_rows([_camp("AR-1", "okta", "open", 4, 2, mine=2), _camp("AR-2", "github", "open", 2, 1, mine=1)], "me")
    assert views.reviews_headline(rows) == "Nothing is waiting for you. Three accounts are decided by someone else."
    # all decided: ready to complete; someone with no own account is counted as before; no viewer: everything counts
    assert views.reviews_headline(views.campaign_rows([_camp("AR-1", "okta", "open", 2, 2)], "me")) == "One access review is ready to complete."
    assert views.reviews_headline(views.campaign_rows([_camp("AR-1", "okta", "open", 3, 0, mine=1)])) == "Three accounts are waiting for your decision."


def test_reviewer_with_only_their_own_account_left_is_told_so(env):
    a, o, cid = _two_reviews(env)
    data = {"csrf": env.csrf(o, f"/reviews/{cid}")}
    for i in ar.load_campaign(env.portal.ctx(), cid).items:
        if i.username != "olivia":
            data[f"d_{i.n}"] = "keep"
    assert o.post(f"/reviews/{cid}/save", data=data).status_code == 303
    page = o.get("/reviews").text
    assert h1(page) == "Nothing is waiting for you. One account is decided by someone else."
    assert "waiting for your decision" not in text(page)
    assert "2 of 3 decided" in text(page)                                                       # the progress is still the campaign's


def test_by_system_sums_open_campaigns_only():
    rows = views.campaign_rows([_camp("AR-1", "okta", "completed", 50, 50), _camp("AR-2", "okta", "open", 50, 0),
                                _camp("AR-3", "github", "completed", 4, 4)])
    groups = {g["system"]: g for g in views.by_system(rows)}
    assert (groups["okta"]["decided"], groups["okta"]["total"], groups["okta"]["open"], groups["okta"]["closed"]) == (0, 50, True, 1)
    assert (groups["github"]["decided"], groups["github"]["total"], groups["github"]["open"]) == (0, 0, False)


def test_reviews_page_scopes_the_system_count_to_open_reviews(env):
    _accounts(env)
    a = _admin(env)
    env.post(a, "/admin/campaigns", {"system": "okta"}, page="/admin/campaigns")
    first = ar.list_campaigns(env.portal.ctx())[0].id
    for i in ar.load_campaign(env.portal.ctx(), first).items:
        ar.decide(env.portal.ctx(), first, i.n, "keep")
    ar.complete(env.portal.ctx(), first, by="test")
    env.post(a, "/admin/campaigns", {"system": "okta"}, page="/admin/campaigns")
    t = text(a.get("/reviews").text)
    assert "0 of 3 decided in open reviews" in t and "3 of 3 decided in" not in t and "6 of" not in t
    assert views.by_system(views.campaign_rows(ar.list_campaigns(env.portal.ctx())))[0]["total"] == 3


def test_complete_review_is_a_disclosure_holding_the_original_form(env):
    a, o, cid = _two_reviews(env)
    page = o.get(f"/reviews/{cid}").text
    fin = page.split('id="finish"', 1)[1]
    assert "<details" not in fin and "disabled" in fin and "still need a decision" in fin       # not ready: a disabled button, no disclosure
    for i in ar.load_campaign(env.portal.ctx(), cid).items:
        ar.decide(env.portal.ctx(), cid, i.n, "keep")
    page = o.get(f"/reviews/{cid}").text
    m = re.search(r'<details class="confirm plain">(.*?)</details>', page, re.S)
    assert m, "complete is not behind a disclosure"
    assert f'<form method="post" action="/reviews/{cid}/complete">' in m.group(1) and 'name="csrf"' in m.group(1)
    assert "final" in m.group(1) and "Complete review" in m.group(1).split("</summary>")[0] and "disabled" not in m.group(1)
    assert o.post(f"/reviews/{cid}/complete", data={"csrf": env.csrf(o, f"/reviews/{cid}")}).status_code == 303
    assert ar.load_campaign(env.portal.ctx(), cid).status == "completed"


def test_review_page_has_no_status_line_above_the_radios(env):
    a, o, cid = _two_reviews(env)
    page = o.get(f"/reviews/{cid}").text
    first_cell = re.search(r'<td role="cell" data-label="Account">(.*?)</td>', page, re.S).group(1)
    assert "status" not in first_cell and "Needs a decision" not in page


def test_progress_meter_is_decoration_the_words_carry_the_number(env):
    env.approve_policy("POL-103")
    page = _admin(env).get("/admin/policies").text
    assert '<div class="meter" aria-hidden="true">' in page and 'role="img"' not in page
    assert re.search(r'<span class="prog">\d+ of \d+ acknowledged</span>', page)


# ------------------------------------------------------------------ people: least privilege, empty states, names
def test_new_person_role_defaults_to_employee(env):
    form = dict(forms(_admin(env).get("/admin/users").text))["/admin/users"]
    select = re.search(r'<select id="f-role".*?</select>', form, re.S).group(0)
    selected = re.findall(r'<option value="(\w+)"( selected)?>', select)
    assert [v for v, s in selected if s] == ["employee"]                                       # employee is the only preselected role
    assert re.search(r'<option value="employee" selected>Employee</option>', select) and "guest" not in select


def test_nobody_else_has_access_when_the_others_are_revoked(env):
    c = _admin(env)
    env.add("gone@example.com", "employee")
    env.portal.revoke_user("gone@example.com")
    page = c.get("/admin/users").text
    assert "Nobody else has access." in text(page) and "given access yet" not in text(page)
    assert h1(page) == "You are the only person with access."


def test_people_list_shows_name_with_address_and_user_number(env):
    c = _admin(env)
    env.add("pat@example.com", "employee", name="Pat Person")
    page = c.get("/admin/users").text
    uid = env.portal.user_by_email("pat@example.com")["id"]
    assert '<span class="name">Pat Person</span><span class="sub">pat@example.com</span>' in page
    assert f'<span class="sub">User number {uid}</span>' in page


def test_names_of_revoke_and_deny_controls_are_unique(env):
    c = _admin(env)
    env.add("pat1@example.com", "employee", name="Pat Person")
    env.add("pat2@example.com", "employee", name="Pat Person")                                  # the same name twice
    page = c.get("/admin/users").text
    summaries = [text(s) for s in re.findall(r"<summary>(Revoke.*?)</summary>", page, re.S)]
    buttons = [text(b) for b in re.findall(r'<button class="btn btn-danger"[^>]*>(.*?)</button>', page, re.S)]
    assert len(summaries) == len(buttons) == 2 and len(set(summaries)) == 2 and len(set(buttons)) == 2
    uid = env.portal.user_by_email("pat1@example.com")["id"]
    assert any(f"user {uid}" in s for s in summaries) and any(f"user {uid}" in b for b in buttons)


def test_names_of_request_buttons_are_unique(env):
    gated = _docs(env)
    _ask(env, gated)
    _ask(env, gated, mail="pat2@prospect.example.com")                                          # the same name twice
    page = _admin(env).get("/admin/requests").text
    approves = [text(b) for b in re.findall(r'<button class="btn btn-primary"[^>]*>(.*?)</button>', page, re.S)]
    denies = [text(b) for b in re.findall(r'<button class="btn btn-danger"[^>]*>(.*?)</button>', page, re.S)]
    assert len(approves) == len(denies) == 2 and len(set(approves)) == 2 and len(set(denies)) == 2
    assert any("request 1" in x for x in approves) and any("request 2" in x for x in denies)


# ------------------------------------------------------------------ navigation: the page, its section, the sign-in steps
def test_nav_current_marks_the_page_or_its_section():
    assert views.nav_current("admin", "/admin/campaigns") == ("/admin/campaigns", True)
    assert views.nav_current("admin", "/admin/vendors/3") == ("/admin/vendors", False)
    assert views.nav_current("admin", "/reviews/AR-okta-1") == ("/admin/campaigns", False)       # an admin's review belongs to Reviews
    assert views.nav_current("admin", "/reviews") == ("/reviews", True)
    assert views.nav_current("owner", "/reviews/AR-okta-1") == ("/reviews", False)
    assert views.nav_current(None, "/login") == ("/login", True)
    assert views.nav_current(None, "/") == ("/", True) and views.nav_current(None, "/trust/x") == ("", False)     # "/" is never a section
    assert views.nav_current(None, "/login/code") == ("", False)                                 # the step indicator says where you are
    assert views.nav_current(None, "/login/totp") == ("", False)
    assert views.nav_current("employee", "/policies/POL-103") == ("/policies", False)


def _current(page: str, label: str) -> str | None:
    m = re.search(rf'<a href="[^"]+"( aria-current="(\w+)")?>{re.escape(label)}[ <]', re.search(r'<nav aria-label="Portal">.*?</nav>', page, re.S).group(0))
    assert m, f"no {label} link"
    return m.group(2)


def test_nav_marks_exact_page_with_page_and_sub_pages_with_true(env):
    a, o, cid = _two_reviews(env)
    assert _current(a.get("/admin/campaigns").text, "Reviews") == "page"
    assert _current(a.get(f"/reviews/{cid}").text, "Reviews") == "true"                         # the admin's review: Reviews, as a section
    assert _current(a.get(f"/reviews/{cid}").text, "People") is None
    assert _current(o.get(f"/reviews/{cid}").text, "Access reviews") == "true"
    assert _current(o.get("/reviews").text, "Access reviews") == "page"
    env.post(a, "/admin/vendors", {"vendor": "Acme", "email": "c@vendor.example.com", "questionnaire": QID}, page="/admin/vendors")
    assert _current(a.get("/admin/vendors/1").text, "Vendors") == "true"


def test_signin_link_is_marked_on_the_sign_in_page_but_not_on_its_steps(env):
    env.add("emp@example.com", "employee")
    c = env.client()
    assert _current(c.get("/login").text, "Sign in") == "page"
    assert c.post("/login/email", data={"email": "emp@example.com", "csrf": env.csrf(c)}).status_code == 303
    step = c.get("/login/code")
    assert step.status_code == 200 and _current(step.text, "Sign in") is None
    assert 'aria-current="step"' in step.text                                                    # the step indicator is the marker there


# ------------------------------------------------------------------ hostile content stays text
HOSTILE = "<b>x</b><script>alert(1)</script>"
ESCAPED = "&lt;b&gt;x&lt;/b&gt;&lt;script&gt;alert(1)&lt;/script&gt;"


def assert_escaped(page: str):
    assert "<b>x</b>" not in page and "<script>alert" not in page, "raw hostile markup on the page"
    assert ESCAPED in page or HOSTILE.replace("<", "&lt;").replace(">", "&gt;") in page


def test_hostile_person_name_is_escaped(env):
    c = _admin(env)
    env.add("evil@example.com", "employee", name=HOSTILE)
    page = c.get("/admin/users").text
    assert_escaped(page)
    assert f"Revoke {ESCAPED}&#39;s access" in page                                              # the revoke button's name too


def test_hostile_vendor_name_is_escaped(env):
    c = _admin(env)
    env.post(c, "/admin/vendors", {"vendor": HOSTILE, "email": "c@vendor.example.com", "questionnaire": QID}, page="/admin/vendors")
    assert_escaped(c.get("/admin/vendors").text)
    assert_escaped(c.get("/admin/vendors/1").text)


def test_hostile_requester_is_escaped(env):
    gated = _docs(env)
    _ask(env, gated, name=HOSTILE, company="<i>co</i>")
    c = _admin(env)
    page = c.get("/admin/requests").text
    assert_escaped(page)
    assert "<i>co</i>" not in page and "&lt;i&gt;co&lt;/i&gt;" in page
    env.post(c, "/admin/requests/1/deny", page="/admin/requests")
    after = c.get("/admin/requests").text                                                        # the decided table too
    assert_escaped(after)
    assert "<i>co</i>" not in after and "&lt;i&gt;co&lt;/i&gt;" in after


def test_hostile_policy_title_is_escaped(env, monkeypatch):
    env.approve_policy("POL-103")
    real = content.policies

    def hostile(p):
        out = real(p)
        for x in out.values():
            x["title"] = HOSTILE
        return out

    monkeypatch.setattr(content, "policies", hostile)
    assert_escaped(_admin(env).get("/admin/policies").text)


def test_hostile_account_and_role_are_escaped_on_review_pages(env):
    env.portal.write_dataset("accounts", "okta", [{"system": "okta", "email": "a@example.com", "username": HOSTILE, "status": "active"}])
    env.add("root@example.com", "admin")
    a = env.login("root@example.com")
    env.post(a, "/admin/campaigns", {"system": "okta", "reviewer_role": "Head of <i>IT</i>"}, page="/admin/campaigns")
    cid = ar.list_campaigns(env.portal.ctx())[0].id
    for path in ("/admin/campaigns", "/reviews", f"/reviews/{cid}"):
        page = a.get(path).text
        assert "<i>IT</i>" not in page and "<b>x</b>" not in page and "<script>alert" not in page, path
    assert ESCAPED in a.get(f"/reviews/{cid}").text


def test_roles_come_from_the_database_module():
    from trustportal import db
    assert not hasattr(views, "ROLE_ORDER") and views.ROLES is db.ROLES
