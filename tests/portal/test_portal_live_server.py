"""End-to-end against the real `trust portal serve` process over real HTTP (no in-process TestClient).

Cookies are handled by hand like a browser on http://127.0.0.1 (Chrome and Firefox treat loopback as a secure
context, so the default `Secure` session cookie is sent; Python's cookiejar would not send it over http).
"""
import glob
import os
import re
import socket
import subprocess
import sys
import time
from http.cookies import SimpleCookie

import httpx
import pytest

from trustkit.cli import main


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Browser:
    def __init__(self, base):
        self.http = httpx.Client(base_url=base, follow_redirects=False, timeout=15)
        self.jar: dict[str, str] = {}
        self.set_cookie_headers: list[str] = []

    def _send(self, method, path, **kw):
        headers = kw.pop("headers", {})
        if self.jar:
            headers["Cookie"] = "; ".join(f"{k}={v}" for k, v in self.jar.items())
        r = self.http.request(method, path, headers=headers, **kw)
        for h in r.headers.get_list("set-cookie"):
            self.set_cookie_headers.append(h)
            for name, morsel in SimpleCookie(h).items():
                if morsel["max-age"] == "0" or not morsel.value:
                    self.jar.pop(name, None)
                else:
                    self.jar[name] = morsel.value
        return r

    def get(self, path, **kw):
        return self._send("GET", path, **kw)

    def post(self, path, **kw):
        return self._send("POST", path, **kw)

    def csrf(self, path):
        return re.search(r'name="csrf" value="([^"]+)"', self.get(path).text).group(1)


@pytest.fixture
def live(trust_home):
    assert main(["client", "init", "live", "--name", "Live Co", "--frameworks", "soc2-2017"]) == 0
    assert main(["policy", "init", "live"]) == 0
    assert main(["policy", "approve", "live", "POL-103", "--by", "CEO"]) == 0
    assert main(["portal", "user", "add", "live", "emp@example.com", "--role", "employee"]) == 0
    port = free_port()
    env = {**os.environ, "TRUST_HOME": str(trust_home), "PYTHONUNBUFFERED": "1"}
    proc = subprocess.Popen([sys.executable, "-m", "trustkit.cli", "portal", "serve", "live", "--port", str(port)],
                            env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    base = f"http://127.0.0.1:{port}"
    for _ in range(120):
        try:
            if httpx.get(base + "/", timeout=1).status_code == 200:
                break
        except httpx.HTTPError:
            pass
        if proc.poll() is not None:
            pytest.fail("portal exited early: " + proc.stdout.read().decode(errors="replace")[-1500:])
        time.sleep(0.25)
    else:
        proc.kill()
        pytest.fail("portal did not start")
    yield base, trust_home / "clients" / "live"
    proc.terminate()
    try:
        proc.wait(10)
    except subprocess.TimeoutExpired:
        proc.kill()


def emailed_code(client_dir, email):
    for _ in range(40):
        for f in sorted(glob.glob(str(client_dir / "portal" / "outbox" / "*.eml")), key=os.path.getmtime, reverse=True):
            text = open(f, encoding="utf-8", errors="ignore").read()
            if email in text:
                return re.search(r"(?<!\d)(\d{6})(?!\d)", text.split("\n\n", 1)[-1]).group(1)
        time.sleep(0.25)
    raise AssertionError("no code mailed")


def test_real_server_employee_journey(live):
    base, cdir = live
    b = Browser(base)
    home = b.get("/")
    assert home.status_code == 200 and "Live Co" in home.text and "not an audit opinion" in home.text
    for h in ("content-security-policy", "x-frame-options", "x-content-type-options", "referrer-policy"):
        assert h in home.headers
    r = b.post("/login/email", data={"email": "emp@example.com", "csrf": b.csrf("/login")})
    assert r.status_code == 303 and "code" not in r.headers["location"].split("?")[-1].lower().replace("/login/code", "")
    r = b.post("/login/code", data={"code": emailed_code(cdir, "emp@example.com"), "csrf": b.csrf("/login/code")})
    assert r.status_code == 303 and r.headers["location"] == "/tasks"
    session = [h for h in b.set_cookie_headers if h.startswith("__Host-tp_session=")][-1].lower()
    assert "httponly" in session and "secure" in session and "samesite=lax" in session and "path=/" in session
    page = b.get("/policies")
    assert page.status_code == 200 and "Acceptable Use Policy" in page.text and "Read and acknowledge" in page.text and "Due " in page.text
    r = b.post("/policies/POL-103/ack", data={"csrf": b.csrf("/policies/POL-103"), "version": "1.0"})
    assert r.status_code == 303
    assert "acknowledged" in b.get("/policies").text
    assert b.post("/policies/POL-103/ack", data={"csrf": "forged", "version": "1.0"}).status_code in (400, 403)
    assert b.post("/logout", data={"csrf": b.csrf("/policies")}).status_code == 303
    after = b.get("/policies")
    assert after.status_code == 303 and after.headers["location"].startswith("/login")
    assert "@" not in (cdir / "evidence" / "manifest.jsonl").read_text(encoding="utf-8")
