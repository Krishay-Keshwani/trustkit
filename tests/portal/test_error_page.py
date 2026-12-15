"""error.html: fixed headlines per status, a way back, escaped text, nothing leaked; masthead helpers."""
from fastapi import HTTPException

from trustportal import views


def _boom(env, status):
    def route():
        raise HTTPException(status, "<script>alert(1)</script>")
    env.app.add_api_route(f"/boom{status}", route)


def test_error_headlines_and_way_back(env):
    env.add("emp@example.com", "employee")
    for s in (403, 500):
        _boom(env, s)
    anon = env.client()
    r = anon.get("/no-such-page")
    assert r.status_code == 404 and "Page not found." in r.text
    assert 'href="/login"' in r.text and "Sign in" in r.text            # signed out: back to sign-in
    assert "not an audit opinion" in r.text

    c = env.login("emp@example.com")
    r = c.get("/admin")
    assert r.status_code == 403 and "This page is not part of your role." in r.text
    assert 'class="btn btn-primary" href="/policies"' in r.text           # signed in: back to home_for(role)
    r = c.get("/boom500")
    assert r.status_code == 500 and "Something went wrong on our side." in r.text
    assert "<script>alert(1)</script>" not in r.text                      # detail is escaped, 404/500 never echo it


def test_error_page_masthead_has_role_links_and_logout(env):
    env.add("emp@example.com", "employee")
    c = env.login("emp@example.com")
    t = c.get("/admin").text
    assert 'href="/policies"' in t and 'href="/training"' in t and 'href="/tasks"' in t
    assert 'action="/logout"' in t and t.count('name="csrf"') >= 1
    assert 'href="/admin"' not in t and 'href="/admin/audit"' not in t


def test_nav_links_follow_require_rules():
    def labels(role):
        m, own = views.nav_links(role)
        return [x[1] for x in m], [x[1] for x in own]
    assert labels("employee") == (["Your tasks", "Policies", "Training"], [])
    assert labels("owner")[0][-2:] == ["My controls", "Access reviews"]
    admin, own = labels("admin")
    assert admin == ["Readiness", "People", "Policy approvals", "Reviews", "Vendors", "Requests", "Audit log"]
    assert own == ["Your tasks", "Policies", "Training", "My controls", "Access reviews"]
    assert labels("auditor")[0] == ["Overview", "Evidence", "Requests"]
    assert labels("vendor")[0] == ["Questionnaires"] and labels("guest")[0] == ["My downloads"]
    assert labels(None)[0] == ["Trust center", "Sign in"]
