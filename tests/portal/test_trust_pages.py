"""The public trust center in the Dossier system: what is offered, framework status in words (only the neutral labels the
route already exposes), one primary action, the disclaimer once, hostile text kept as text, and field-level errors on
the access-request form (the route already re-renders it on a bad submission: spec section 12, decision 3)."""
import hashlib
import re

import yaml

from trustportal.config import PortalConfig, TrustCenterConfig

HOSTILE_CLIENT = "Demo <b>Portal</b> Co"
HOSTILE_TITLE = "Pen test <script>alert(1)</script> summary"
DISCLAIMER = "Readiness information, not an audit opinion."
SUMMARY = "Please complete every field and accept the confidentiality terms."


def _did(name: str) -> str:
    return hashlib.sha256(name.encode()).hexdigest()[:12]


def _docs(env, gated_title: str = "Pen Test Summary") -> str:
    d = env.dir / "trustcenter" / "docs"
    d.mkdir(parents=True, exist_ok=True)
    (d / "security-whitepaper.pdf").write_bytes(b"%PDF-1.4 whitepaper")
    (d / "pen-test-summary.txt").write_bytes(b"secret pen test content")
    (d / "index.yaml").write_text(yaml.safe_dump([
        {"file": "security-whitepaper.pdf", "title": "Security whitepaper", "gated": False},
        {"file": "pen-test-summary.txt", "title": gated_title, "gated": True}]), encoding="utf-8")
    return _did("pen-test-summary.txt")


def _rename_client(env, name: str) -> None:
    f = env.dir / "program.yaml"
    prog = yaml.safe_load(f.read_text(encoding="utf-8"))
    prog["name"] = name
    f.write_text(yaml.safe_dump(prog, sort_keys=False), encoding="utf-8")


def _main(html: str) -> str:
    return html.split('<main', 1)[1].split("</main>", 1)[0]


def test_trust_home_offers_documents_and_states_status_in_words(env):
    gated = _docs(env)
    env.rebuild(PortalConfig(trustcenter=TrustCenterConfig(report_available=["soc2-2017"])))
    r = env.client().get("/")
    assert r.status_code == 200
    t = r.text
    main = _main(t)
    assert len(re.findall(r"<h1[ >]", t)) == 1
    names = {fw: env.portal.ctx().catalog.frameworks[fw].name for fw in ("soc2-2017", "iso27001-2022")}
    # status in words, at the level the route already exposes: the framework's name and its neutral label, nothing else
    assert f"{names['soc2-2017']}: report available on request." in main
    assert f"{names['iso27001-2022']}: program in progress." in main
    assert "%" not in t and "of 61" not in t and "requirement" not in main.lower()
    for word in ("passing", "failing", "evidence", "compliant", "certified"):
        assert word not in main.lower(), word
    # what is offered: each document once, a public one downloads, a gated one leads to the request form
    assert main.count("<h3>Security whitepaper</h3>") == 1 and main.count("<h3>Pen Test Summary</h3>") == 1
    assert f'href="/docs/{_did("security-whitepaper.pdf")}"' in main
    assert f'href="/request-access?doc={gated}"' in main
    # one primary action, "Request access"; no photographs; the disclaimer exactly once
    prim = re.findall(r'class="btn btn-primary"[^>]*>([^<]+)<', t)
    assert prim == ["Request access"], prim
    assert "<img" not in t and "<picture" not in t
    assert t.count(DISCLAIMER) == 1


def test_trust_home_without_documents_has_a_designed_empty_state(env):
    r = env.client().get("/")
    assert r.status_code == 200
    main = _main(r.text)
    assert "No documents are published yet." in main
    assert "btn-primary" not in main                                      # nothing to request: no primary action
    assert r.text.count(DISCLAIMER) == 1


def test_trust_pages_keep_hostile_client_name_and_document_title_as_text(env):
    gated = _docs(env, gated_title=HOSTILE_TITLE)
    _rename_client(env, HOSTILE_CLIENT)
    env.rebuild(PortalConfig())
    c = env.client()
    escaped_title = "Pen test &lt;script&gt;alert(1)&lt;/script&gt; summary"
    for path in ("/", f"/request-access?doc={gated}"):
        t = c.get(path).text
        assert "<script>alert" not in t and "<b>Portal</b>" not in t, path
        assert "Demo &lt;b&gt;Portal&lt;/b&gt; Co" in t and escaped_title in t, path
    tok = env.csrf(c, f"/request-access?doc={gated}")
    bad = c.post("/request-access", data={"csrf": tok, "doc": gated, "name": "<i>x</i>", "company": "Acme",
                                          "email": "nope"})
    assert bad.status_code == 400
    assert "<i>x</i>" not in bad.text and 'value="&lt;i&gt;x&lt;/i&gt;"' in bad.text and escaped_title in bad.text
    sent = c.post("/request-access", data={"csrf": tok, "doc": gated, "name": "Pat", "company": "Acme",
                                           "email": "pat@prospect.example.com", "accept": "on"})
    assert sent.status_code == 200 and "<script>alert" not in sent.text and "<b>Portal</b>" not in sent.text


def test_request_access_errors_sit_at_each_field_with_a_summary(env):
    gated = _docs(env)
    c = env.client()
    form = c.get(f"/request-access?doc={gated}")
    assert form.status_code == 200
    assert 'aria-invalid' not in form.text and SUMMARY not in form.text
    for name in ("name", "company", "email", "accept"):
        assert f'name="{name}"' in form.text and f'<label for="f-{name}"' in form.text, name
    tok = env.csrf(c, f"/request-access?doc={gated}")
    r = c.post("/request-access", data={"csrf": tok, "doc": gated, "name": "", "company": "Prospect Inc",
                                        "email": "not-an-address"})
    assert r.status_code == 400
    t = r.text
    assert SUMMARY in t                                                   # the route's own message, unchanged, as the summary
    summary = t.split(SUMMARY, 1)[1].split("</div>", 1)[0]
    assert [m for m in re.findall(r'href="#(f-[a-z]+)"', summary)] == ["f-name", "f-email", "f-accept"]

    def tag(name):
        return re.search(rf'<input[^>]*name="{name}"[^>]*>', t).group(0)

    for name in ("name", "email", "accept"):
        assert 'aria-invalid="true"' in tag(name), name
        assert f'aria-describedby="f-{name}-err' in tag(name) or f"f-{name}-err" in tag(name), name
        assert f'id="f-{name}-err"' in t, name
    assert "aria-invalid" not in tag("company") and 'value="Prospect Inc"' in tag("company")   # what was right stays
    assert 'value="not-an-address"' in tag("email")
    assert env.portal.db.one("SELECT COUNT(*) FROM access_requests")[0] == 0


def test_trust_headline_is_built_from_the_published_documents():
    from trustportal.views import trust_headline
    d = lambda gated: {"id": "x", "title": "t", "gated": gated}          # noqa: E731
    assert trust_headline("Demo Co", []) == "Demo Co has not published any security documents yet."
    assert trust_headline("Demo Co", [d(False)]) == "Demo Co shares one security document."
    assert trust_headline("Demo Co", [d(True)]) == "Demo Co shares one security document, available on request."
    assert trust_headline("Demo Co", [d(True), d(True)]) == "Demo Co shares two security documents, all on request."
    assert trust_headline("Demo Co", [d(True), d(False)]) == "Demo Co shares two security documents, one of them on request."
    assert trust_headline("Demo Co", [d(False)] * 12) == "Demo Co shares 12 security documents."


def test_terms_headings_sit_under_the_pages_own_heading(env):
    """The client's nda.md may start with '# NDA': on the form it becomes an <h3> under 'Confidentiality terms' (<h2>),
    so the page keeps one <h1>; raw HTML in it stays text."""
    from trustportal.views import terms_html
    html = str(terms_html("# NDA\n\n## Use\n\nKeep it <b>confidential</b>.\n\n###### Deep"))
    assert "<h3>NDA</h3>" in html and "<h4>Use</h4>" in html and "<h6>Deep</h6>" in html and "<h1" not in html
    assert "<b>" not in html and "&lt;b&gt;" in html
    gated = _docs(env)
    (env.dir / "trustcenter" / "nda.md").write_text("# NDA\nKeep it confidential. SENTINEL-NDA-TEXT", encoding="utf-8")
    t = env.client().get(f"/request-access?doc={gated}").text
    assert len(re.findall(r"<h1[ >]", t)) == 1 and "<h3>NDA</h3>" in t and "SENTINEL-NDA-TEXT" in t


def test_request_received_and_downloads_pages(env):
    gated = _docs(env)
    c = env.client()
    tok = env.csrf(c, f"/request-access?doc={gated}")
    r = c.post("/request-access", data={"csrf": tok, "doc": gated, "name": "Pat Prospect", "company": "Prospect Inc",
                                        "email": "pat@prospect.example.com", "accept": "on"})
    assert r.status_code == 200
    assert len(re.findall(r"<h1[ >]", r.text)) == 1 and "Request received" in r.text
    assert 'href="/"' in _main(r.text)                                   # a way back to the trust center
    env.add("gus@example.com", "guest", name="Gus Guest", expires_at="2099-12-31")
    g = env.login("gus@example.com")
    d = g.get("/trust/downloads")
    assert d.status_code == 200 and "My downloads" in d.text
    main = _main(d.text)
    assert "/trust/download/" not in main and 'class="empty"' in main and 'href="/"' in main     # what it means, the way on
    assert d.text.count(DISCLAIMER) == 1
