"""Browser proof for the Dossier foundation: console/CSP/failed requests, overflow at five widths, fonts, axe-core
(WCAG 2.2 AA + best practice) and screenshots. Skipped as a whole where Chromium cannot launch."""
import re

import pytest
from ui_harness import CLIENT_NAME, SHOTS, check_page, chromium_available, signed_in

pytestmark = [pytest.mark.ui,
              pytest.mark.skipif(not chromium_available(), reason="Playwright Chromium cannot launch here")]

NAV = 'header.mast nav[aria-label="Portal"]'


def nav_links(page) -> dict[str, dict]:
    """Masthead links on a wide screen: label -> {href, current}. Count badges are stripped from the label."""
    out = {}
    for a in page.locator(f"{NAV} a").all():
        label = re.sub(r"\s+\d+\s+open\s*$", "", a.inner_text().strip().replace("\n", " "))
        out[label] = {"href": a.get_attribute("href"), "current": a.get_attribute("aria-current")}
    return out


def test_error_pages_and_signin(page):
    page.goto("/login")
    assert page.locator("h1").count() == 1
    check_page(page, "login")

    page.goto("/this-page-does-not-exist")
    assert page.locator("h1").inner_text().strip() == "Page not found."
    assert page.locator("main a[href='/login']").count() == 1
    check_page(page, "error-404", status=404)

    signed_in(page, "employee")
    page.goto("/admin")
    assert page.locator("h1").inner_text().strip() == "This page is not part of your role."
    assert page.locator("main a[href='/policies']").count() == 1          # a way back: home_for(employee)
    check_page(page, "error-403", status=403)


def test_masthead_by_role(page):
    signed_in(page, "employee")
    page.goto("/policies")
    links = nav_links(page)
    assert {"Your tasks", "Policies", "Training"} <= set(links)
    assert "Readiness" not in links and "Audit log" not in links and "My controls" not in links
    assert links["Policies"]["current"] == "page" and links["Your tasks"]["current"] is None
    assert links["Your tasks"]["href"] == "/tasks"
    assert page.locator("header.mast form[action='/logout'] input[name='csrf']").count() >= 1
    # the client's display name is text, never markup
    mark = page.locator("header.mast .mark")
    assert mark.inner_text().replace("\n", "") .startswith(CLIENT_NAME) and mark.locator("b").count() == 0
    assert "security portal" in mark.inner_text()

    # below 1100 px the links collapse into the Menu disclosure (works without JavaScript)
    page.set_viewport_size({"width": 390, "height": 844})
    menu = page.locator("header.mast details.menu")
    assert menu.is_visible() and not page.locator(NAV).is_visible()
    menu.locator("summary").click()
    assert menu.get_attribute("open") is not None
    sheet = [a.get_attribute("href") for a in menu.locator(".sheet a").all()]
    assert "/policies" in sheet and "/training" in sheet and "/tasks" in sheet
    assert menu.locator(".sheet form[action='/logout'] button").is_visible()
    page.keyboard.press("Escape")
    assert menu.get_attribute("open") is None                            # portal.js: Escape closes the sheet
    page.set_viewport_size({"width": 1440, "height": 900})
    assert not page.locator("header.mast details.menu").is_visible()

    page.context.clear_cookies()
    signed_in(page, "admin")
    page.goto("/admin/users")
    links = nav_links(page)
    assert {"Readiness", "People", "Policy approvals", "Reviews", "Vendors", "Requests", "Audit log"} <= set(links)
    assert links["People"]["current"] == "page" and links["Readiness"]["current"] is None
    assert "Policies" not in links and "Your tasks" not in links         # admin's own staff links live in the name menu
    own = [a.get_attribute("href") for a in page.locator("header.mast .who details a").all()]
    assert "/tasks" in own and "/policies" in own and "/training" in own and "/owner" in own and "/reviews" in own
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    assert page.locator(NAV).is_visible() and not page.locator("header.mast details.menu").is_visible()
    SHOTS.mkdir(exist_ok=True)
    page.screenshot(path=str(SHOTS / "masthead-admin-1440.png"), clip={"x": 0, "y": 0, "width": 1440, "height": 200})
    page.locator("header.mast details.acct summary").click()
    assert page.locator("header.mast .acct-sheet").is_visible()
    page.keyboard.press("Escape")
    assert not page.locator("header.mast .acct-sheet").is_visible()
    page.set_viewport_size({"width": 1200, "height": 800})                # admin masthead collapses at 1200 px and below
    assert page.locator("header.mast details.menu").is_visible() and not page.locator(NAV).is_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    page.set_viewport_size({"width": 1440, "height": 900})

    page.context.clear_cookies()
    signed_in(page, "auditor")
    page.goto("/auditor")
    assert {"Overview", "Evidence", "Requests"} <= set(nav_links(page))

    page.context.clear_cookies()
    page.goto("/")
    links = nav_links(page)
    assert set(links) == {"Trust center", "Sign in"} and links["Trust center"]["current"] == "page"
    assert page.locator("header.mast form[action='/logout']").count() == 0


def test_harness_is_not_vacuous(page):
    """check_page must actually fail on an inaccessible, overflowing page (guards against a silently-passing suite)."""
    page.goto("/login")
    page.evaluate("""() => {
        const m = document.querySelector('main');
        m.insertAdjacentHTML('beforeend', '<button></button><div style="height:4px"></div>');   // CSP blocks the style attribute
        const w = document.createElement('div'); w.style.width = '2400px'; w.style.height = '4px'; m.append(w);
    }""")
    with pytest.raises(AssertionError) as e:
        check_page(page, "harness-selfcheck")
    msg = str(e.value)
    assert "axe[1440/light] button-name (critical" in msg and "horizontal overflow at 320px" in msg
    assert "first: " in msg and "CSP violation" in msg                   # the inline style above is reported too
