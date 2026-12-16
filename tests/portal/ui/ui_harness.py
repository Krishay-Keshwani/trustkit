"""Browser proof harness for the portal UI: a real `trust portal serve` process on a free loopback port, a
synthetic client (example.com users for every role) and Playwright helpers.

Never prints or logs sign-in codes or TOTP secrets: they are read, used and dropped.
"""
from __future__ import annotations

import glob
import os
import re
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pyotp
import pytest

from trustkit.cli import main

HERE = Path(__file__).resolve().parent
SHOTS = HERE / "_shots"
AXE = HERE / "axe.min.js"
CLIENT_NAME = "Demo <b>Co</b>"            # proves escaping of client-supplied text in every page
LONG_TITLE = "Acceptable Use Policy for Company Devices, Accounts and Data"
assert len(LONG_TITLE) == 60
PASSWORDLESS_ROLES = ("employee", "owner", "admin", "auditor", "vendor", "guest")
EMAILS = {role: f"{role}@example.com" for role in PASSWORDLESS_ROLES}
NAMES = {"employee": "Priya Nair", "owner": "Omar Haddad", "admin": "Alice Admin", "auditor": "Ada Auditor",
         "vendor": "Vera Vendor", "guest": "Gus Guest"}


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


_CHROMIUM: list[bool] = []          # the launch probe takes seconds: run it once per process


def chromium_available() -> bool:
    if not _CHROMIUM:
        try:
            from playwright.sync_api import sync_playwright
            with sync_playwright() as p:
                p.chromium.launch(headless=True).close()
            _CHROMIUM.append(True)
        except Exception:       # missing package, missing browser binary, no sandbox
            _CHROMIUM.append(False)
    return _CHROMIUM[0]


def ui_required() -> bool:
    """TRUST_UI_REQUIRED=1 (CI): a missing Chromium is a failure, not a skip."""
    return os.environ.get("TRUST_UI_REQUIRED") == "1"


def skip_ui() -> bool:
    """True where the UI tests should be skipped (Chromium cannot launch and it is not required)."""
    return not chromium_available() and not ui_required()


class UiServer:
    """Handle on the running portal: base URL, seeded users, and a code/TOTP cache. Secrets stay private."""

    def __init__(self, base: str, client_dir: Path, tail=None):
        self.base, self.client_dir = base, client_dir
        self.emails = dict(EMAILS)
        self._totp: dict[str, str] = {}      # private to this process: kept so a later sign-in as the same admin can answer the check page
        self._steps: dict[str, int] = {}
        self._cookies: dict[str, list[dict]] = {}
        self._old_mail: set[str] = set()
        self._tail = tail

    def log_tail(self) -> str:
        """The last 40 lines the server wrote (requests and server errors; never sign-in codes)."""
        return self._tail() if self._tail else "(no log)"

    def db_path(self) -> Path:
        return self.client_dir / "portal" / "app.db"

    def add_user(self, email: str, role: str, name: str = "") -> None:
        """Seed one more synthetic user into the running portal's database (a fresh person for a flow that needs one)."""
        from trustportal.core import Portal
        Portal(self.client_dir, self.client_dir.name).add_user(email, role, name=name)

    def _outbox(self) -> list[str]:
        return glob.glob(str(self.client_dir / "portal" / "outbox" / "*.eml"))

    def mark_outbox(self) -> None:
        """Call just before requesting a sign-in code: mail already in the outbox is never mistaken for the new one."""
        self._old_mail = {os.path.basename(f) for f in self._outbox()}

    def emailed_code(self, email: str) -> str:
        for _ in range(60):
            for f in sorted((f for f in self._outbox() if os.path.basename(f) not in self._old_mail),
                            key=os.path.getmtime, reverse=True):
                text = Path(f).read_text(encoding="utf-8", errors="ignore")
                m = re.search(r"(?<!\d)(\d{6})(?!\d)", text.split("\n\n", 1)[-1]) if email in text else None
                if m:
                    return m.group(1)
            time.sleep(0.25)
        raise AssertionError("no sign-in code was mailed")


@pytest.fixture(scope="session")
def ui_server(tmp_path_factory):
    home = tmp_path_factory.mktemp("ui-home")
    slug = "demo-ui"
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("TRUST_HOME", str(home))
        mp.delenv("TRUST_CONTENT", raising=False)
        assert main(["--no-git", "client", "init", slug, "--name", CLIENT_NAME, "--frameworks", "soc2-2017"]) == 0
        assert main(["--no-git", "policy", "init", slug]) == 0
        cdir = home / "clients" / slug
        pol = cdir / "policies" / "acceptable-use.md"
        pol.write_text(pol.read_text(encoding="utf-8").replace('title: "Acceptable Use Policy"',
                                                              f'title: "{LONG_TITLE}"', 1), encoding="utf-8")
        assert main(["--no-git", "policy", "approve", slug, "POL-103", "--by", "CEO"]) == 0
        from trustportal.core import Portal
        p = Portal(cdir, slug)
        for role in ("employee", "owner", "admin", "auditor", "vendor", "guest"):
            p.add_user(EMAILS[role], role, name=NAMES[role],
                       owner_roles=["Head of IT"] if role == "owner" else None,
                       expires_at="2099-12-31" if role in ("auditor", "guest") else None,
                       vendor_name="Example Vendor Ltd" if role == "vendor" else None)
    env = {**os.environ, "TRUST_HOME": str(home), "PYTHONUNBUFFERED": "1"}
    env.pop("TRUST_CONTENT", None)
    logfile = tmp_path_factory.mktemp("ui-log") / "portal.log"

    def tail() -> str:
        try:
            return "\n".join(logfile.read_text(encoding="utf-8", errors="replace").splitlines()[-40:])
        except OSError:
            return "(no log)"

    def start():
        port = _free_port()
        with open(logfile, "ab") as log:           # the server's own output (never sign-in codes: it only logs requests)
            proc = subprocess.Popen([sys.executable, "-m", "trustkit.cli", "portal", "serve", slug, "--port", str(port)],
                                    env=env, stdout=log, stderr=subprocess.STDOUT)
        return proc, f"http://127.0.0.1:{port}"

    def wait_ready(proc, base) -> str:
        for _ in range(160):
            try:
                if httpx.get(base + "/login", timeout=1).status_code == 200:
                    return "ok"
            except httpx.HTTPError:
                pass
            if proc.poll() is not None:
                return "exited"
            time.sleep(0.25)
        return "timeout"

    proc, base = start()
    state = wait_ready(proc, base)
    if state == "exited":                           # most often the free port was taken in between: retry once on a new one
        proc, base = start()
        state = wait_ready(proc, base)
    try:
        if state != "ok":
            pytest.fail(f"portal {'exited early' if state == 'exited' else 'did not start'}; last log lines:\n{tail()}")
        yield UiServer(base, cdir, tail)
    finally:
        proc.terminate()
        try:
            proc.wait(10)
        except subprocess.TimeoutExpired:
            proc.kill()


@pytest.fixture(scope="session")
def browser():
    if not chromium_available():
        pytest.fail("Chromium cannot launch here and TRUST_UI_REQUIRED=1") if ui_required() else pytest.skip("no Chromium")
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch(headless=True)
        yield b
        b.close()


class Probe:
    """What a page has reported so far: console problems, failed requests, last document status."""

    def __init__(self):
        self.console: list[str] = []
        self.failed: list[str] = []
        self.errors: list[str] = []
        self.status: int | None = None
        self.requests: list[str] = []           # every URL this document asked for (page.on('request'))


@pytest.fixture
def page(browser, ui_server):
    # reduced motion: the settle-in tweens never run, so measurements (contrast, positions) need no fixed sleeps
    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, base_url=ui_server.base, reduced_motion="reduce")
    ctx.add_init_script("""
        window.__csp = [];
        document.addEventListener('securitypolicyviolation', e =>
            window.__csp.push(e.violatedDirective + ' ' + (e.blockedURI || 'inline')));
    """)
    pg = ctx.new_page()
    probe = Probe()
    pg.probe = probe
    pg.on("console", lambda m: probe.console.append(
        f"{m.type}: {m.text[:200]} @ {m.location.get('url', '')}") if m.type in ("error", "warning") else None)
    pg.on("pageerror", lambda e: probe.errors.append(str(e)[:200]))
    pg.on("requestfailed", lambda r: probe.failed.append(f"{r.method} {r.url}"))

    def on_response(r):
        if r.request.is_navigation_request() and r.frame == pg.main_frame:
            probe.status = r.status              # the document itself (a deliberate 403/404 is not a failure)
        elif r.status >= 400:
            probe.failed.append(f"{r.status} {r.url}")

    def on_request(r):
        if r.is_navigation_request() and r.frame == pg.main_frame:     # a new document: start its report afresh
            probe.console.clear(), probe.failed.clear(), probe.errors.clear(), probe.requests.clear()
        probe.requests.append(r.url)

    pg.on("request", on_request)
    pg.on("response", on_response)
    pg.ui_server = ui_server
    yield pg
    ctx.close()


def signed_in(page, role: str):
    """Sign in as the seeded user for `role` through the real forms. The first sign-in per role goes through the
    email-code (and, for admin, authenticator) pages; later calls re-use that session's cookie because an
    authenticator code can only be used once."""
    srv: UiServer = page.ui_server
    email = srv.emails[role]
    if role in srv._cookies:
        page.context.add_cookies(srv._cookies[role])
        return page
    page.goto("/login")
    page.fill('form[action="/login/email"] input[name="email"]', email)
    srv.mark_outbox()
    page.click('form[action="/login/email"] button[type="submit"], form[action="/login/email"] button:not([type])')
    page.wait_for_url("**/login/code")
    page.fill('input[name="code"]', srv.emailed_code(email))
    page.click('form[action="/login/code"] button[type="submit"], form[action="/login/code"] button:not([type])')
    if role == "admin":
        page.wait_for_url("**/login/totp")
        m = re.search(r"Key: <code>([A-Z2-7]+)</code>", page.content())
        if m:                                           # first sign-in: the enrolment page shows the key once
            srv._totp[email] = m.group(1)
        assert email in srv._totp, "authenticator enrolment page has no key and none was kept from an earlier sign-in"
        # a code is accepted once per 30-second step: take the first step after the last one this server saw
        code, step = totp_after(srv._totp[email], srv._steps.get(email, 0))
        srv._steps[email] = step
        page.fill('input[name="code"]', code)
        page.click('form[action="/login/totp"] button[type="submit"], form[action="/login/totp"] button:not([type])')
        del code
    page.wait_for_load_state("networkidle")
    assert "/login" not in page.url, f"sign-in as {role} did not complete (at {page.url.split('?')[0]})"
    srv._cookies[role] = [c for c in page.context.cookies() if c["name"].endswith("session")]
    return page


def totp_after(secret: str, last_step: int) -> tuple[str, int]:
    """(code, step) for the first 30-second step after `last_step` that the server will accept (it allows one step
    either side of now and refuses a step it has already seen). Waits for the clock when that step is still ahead."""
    while True:
        now_step = int(time.time() // 30)
        step = max(last_step + 1, now_step)
        if step <= now_step + 1:
            return pyotp.TOTP(secret).at(step * 30), step
        time.sleep(1)


WIDTHS = (320, 390, 768, 1024, 1440)
SHOT_LIGHT = (1440, 1024, 768, 390)
SHOT_DARK = (1440, 390)
AXE_TAGS = ["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa", "best-practice"]
_AXE_JS: list[str] = []


PLACEHOLDER_CONTRAST_JS = """(sel) => {
    const px = (css) => {          // any CSS colour -> [r, g, b] through a 1x1 canvas
        const c = document.createElement('canvas'); c.width = c.height = 1;
        const x = c.getContext('2d', {willReadFrequently: true}); x.fillStyle = '#fff'; x.fillRect(0, 0, 1, 1);
        x.fillStyle = css; x.fillRect(0, 0, 1, 1); return [...x.getImageData(0, 0, 1, 1).data].slice(0, 3);
    };
    const lum = ([r, g, b]) => { const f = v => { v /= 255; return v <= .03928 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4; };
                                 return .2126 * f(r) + .7152 * f(g) + .0722 * f(b); };
    const el = document.querySelector(sel);
    const ph = getComputedStyle(el, '::placeholder');
    const fg = px(ph.color), bg = px(getComputedStyle(el).backgroundColor);
    const [hi, lo] = [lum(fg), lum(bg)].sort((a, b) => b - a);
    return {ratio: (hi + .05) / (lo + .05), opacity: ph.opacity, fg, bg};
}"""


def placeholder_contrast(page, selector: str) -> dict:
    """Contrast of an input's ::placeholder text against its own background (axe does not check placeholders)."""
    return page.evaluate(PLACEHOLDER_CONTRAST_JS, selector)


def _axe(page) -> list[dict]:
    if not _AXE_JS:
        _AXE_JS.append(AXE.read_text(encoding="utf-8"))
    if not page.evaluate("typeof axe !== 'undefined'"):
        page.evaluate(_AXE_JS[0])      # CDP evaluate is not subject to the page's CSP (no inline script needed)
    return page.evaluate(
        "axe.run(document, {runOnly: {type: 'tag', values: %s}}).then(r => r.violations.map(v => "
        "({id: v.id, impact: v.impact, n: v.nodes.length, first: v.nodes[0].target.join(' ')})))" % AXE_TAGS)


def off_origin(url: str, base: str) -> bool:
    """True for a request that leaves the portal's loopback origin (data: URLs never touch the network)."""
    return not (url == base or url.startswith(base + "/") or url.startswith("data:"))


def settle(page) -> None:
    """Fonts loaded and one frame painted: the state measurements need (no fixed sleeps)."""
    page.evaluate("document.fonts.ready.then(() => new Promise(r => requestAnimationFrame(() => r(true))))")


FOOT_EDGE_JS = """() => {
    const m = document.querySelector('main'), f = document.querySelector('footer.foot p');
    return f ? [m.getBoundingClientRect().left, f.getBoundingClientRect().left] : null;
}"""


DISCLAIMER = "Readiness information, not an audit opinion."
SAID_JS = "(d) => document.body.innerText.split(d).length - 1"     # innerText: only rendered text (not display:none)


def disclaimer_in_print(page) -> list[str]:
    """A page that shows the disclaimer on screen still says it exactly once on paper, in either scheme, whichever of
    the printed header line, the colophon or the footer carries it."""
    if page.evaluate(SAID_JS, DISCLAIMER) == 0:
        return []
    problems = []
    try:
        for scheme in ("light", "dark"):
            page.emulate_media(media="print", color_scheme=scheme)
            settle(page)
            said = page.evaluate(SAID_JS, DISCLAIMER)
            if said != 1:
                problems.append(f"disclaimer said {said} times in print ({scheme}), expected once")
    finally:
        page.emulate_media(media="screen", color_scheme="light")
    return problems


def check_page(page, name: str, status: int = 200):
    """Everything the portal promises about one rendered page. Collects all problems, then fails once."""
    probe: Probe = page.probe
    problems: list[str] = []
    page.emulate_media(reduced_motion="reduce")
    page.wait_for_load_state("networkidle")
    settle(page)
    if probe.status != status:
        problems.append(f"status {probe.status}, expected {status}")
    doc = page.url
    for c in probe.console:
        if "Failed to load resource" in c and f"@ {doc}" in c and status >= 400:
            continue                    # the browser's own note about the (intended) error document
        problems.append("console " + c)
    problems += [f"page error {e}" for e in probe.errors]
    problems += [f"failed request {f}" for f in probe.failed]
    srv = getattr(page, "ui_server", None)
    if srv:                                     # nothing leaves the portal's own loopback origin (fonts, scripts, images)
        problems += [f"off-origin request {u[:120]}" for u in probe.requests if off_origin(u, srv.base)]
    csp = page.evaluate("window.__csp || []")
    problems += [f"CSP violation {v}" for v in csp]

    for fam in ("Newsreader", "Instrument Sans"):
        ok = page.evaluate("""async (fam) => {
            try { await document.fonts.load('16px "' + fam + '"'); } catch (e) { return false; }
            return [...document.fonts].some(f => f.family.replace(/"/g, '') === fam && f.status === 'loaded')
                   && document.fonts.check('16px "' + fam + '"');
        }""", fam)
        if not ok:
            problems.append(f"font not loaded: {fam}")

    for w in WIDTHS:
        page.set_viewport_size({"width": w, "height": 900})
        settle(page)
        edges = page.evaluate(FOOT_EDGE_JS) if w <= 1024 else None     # no footer: the page's colophon says the disclaimer
        if edges:                        # no index column here: the footer text starts exactly where the reading column does
            main_left, foot_left = edges
            if abs(main_left - foot_left) > 1:
                problems.append(f"footer edge {foot_left:.1f}px != main edge {main_left:.1f}px at {w}px")
        sw, iw = page.evaluate("[document.documentElement.scrollWidth, window.innerWidth]")
        if sw > iw:
            wide = page.evaluate("""(iw) => [...document.querySelectorAll('body *')]
                .filter(e => e.getBoundingClientRect().right > iw + 1).slice(0, 3)
                .map(e => e.tagName.toLowerCase() + (e.className ? '.' + String(e.className).split(' ')[0] : ''))""", iw)
            problems.append(f"horizontal overflow at {w}px: scrollWidth {sw} > {iw} (e.g. {', '.join(wide)})")

    SHOTS.mkdir(exist_ok=True)

    def shoot(w, scheme):
        page.set_viewport_size({"width": w, "height": 900})
        settle(page)
        page.screenshot(path=str(SHOTS / f"{name}-{w}-{scheme}.png"), full_page=True)

    page.emulate_media(color_scheme="light")
    for w in SHOT_LIGHT:
        shoot(w, "light")
    for scheme in ("light", "dark"):                # axe at every width in both schemes (the screenshots stay a subset)
        page.emulate_media(color_scheme=scheme)
        for w in WIDTHS:
            page.set_viewport_size({"width": w, "height": 900})
            settle(page)
            for v in _axe(page):
                problems.append(f"axe[{w}/{scheme}] {v['id']} ({v['impact']}, {v['n']} nodes) first: {v['first']}")
    page.emulate_media(color_scheme="dark")
    for w in SHOT_DARK:
        shoot(w, "dark")
    page.emulate_media(color_scheme="light")
    page.set_viewport_size({"width": 1440, "height": 900})
    problems += disclaimer_in_print(page)
    if problems:
        srv = getattr(page, "ui_server", None)
        log = srv.log_tail() if srv else "(no log)"
        raise AssertionError(f"{name}: " + "; ".join(problems) + "\n--- server log (last 40 lines) ---\n" + log)
