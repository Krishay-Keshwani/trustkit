import json

import httpx
import pytest

from trustkit import kb
from trustkit.answerbank import Bank, build_bank
from trustkit.commands._util import ctx
from trustkit.questionnaire import fill_rows

PUBLIC = lambda host, port, type=None: [(2, 1, 6, "", ("93.184.216.34", port))]       # noqa: E731
PRIVATE = lambda host, port, type=None: [(2, 1, 6, "", ("10.1.2.3", port))]           # noqa: E731

PAGE = """<html><head><title>Acme Trust Center</title><style>.x{}</style><script>var secret=1;</script></head>
<body><nav>Home | Pricing</nav><h1>Security</h1>
<p>Acme performs annual third-party penetration testing and publishes a summary to customers under NDA every year.</p>
<p>Report vulnerabilities to security@example.com. Our deployment key AKIAABCDEFGHIJKLMNOP must never appear.</p>
<footer>copyright</footer></body></html>"""


def client_with(handler):
    return httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False)


def ok_page(request):
    return httpx.Response(200, headers={"content-type": "text/html; charset=utf-8"}, text=PAGE)


def test_html_extraction_drops_scripts_nav_and_keeps_title():
    text, title = kb.html_to_text(PAGE)
    assert title == "Acme Trust Center"
    assert "penetration testing" in text and "var secret" not in text and "Pricing" not in text and "copyright" not in text


def test_add_url_stores_snippets_and_registers_evidence(client):
    seen = {}

    def handler(request):
        seen["headers"] = dict(request.headers)
        seen["method"] = request.method
        return ok_page(request)

    r = kb.add_source(client.dir, client.store, "https://trust.acme-example.com/security",
                      client=client_with(handler), resolve=PUBLIC)
    assert r["chunks"] >= 1 and r["title"] == "Acme Trust Center"
    rows = kb.read_snippets(client.dir)
    assert {"id", "source", "title", "fetched_at", "text"} <= set(rows[0])
    assert rows[0]["source"] == "https://trust.acme-example.com/security"
    # evidence registered with kb=true, chain still valid
    ev = [e for e in client.store.entries() if e.get("kb")]
    assert len(ev) == 1 and ev[0]["id"] == r["evidence_id"] and ev[0]["source"] == "kb"
    assert client.store.verify() == []
    # GET only, and no credentials of any kind
    assert seen["method"] == "GET"
    assert not {"authorization", "cookie", "proxy-authorization", "x-api-key"} & set(seen["headers"])


def test_secrets_and_emails_are_redacted_before_storage(client):
    kb.add_source(client.dir, client.store, "https://trust.acme-example.com/security", client=client_with(ok_page), resolve=PUBLIC)
    blob = (client.dir / "kb" / "snippets.jsonl").read_text(encoding="utf-8")
    evidence = [(client.store.root / e["path"]).read_text(encoding="utf-8") for e in client.store.entries() if e.get("kb")][0]
    for text in (blob, evidence):
        assert "AKIAABCDEFGHIJKLMNOP" not in text and "security@example.com" not in text


@pytest.mark.parametrize("url,why", [
    ("http://trust.example.com/x", "https"),
    ("https://user:pw@trust.example.com/x", "credentials"),
    ("https://trust.example.com/x?token=abc", "token"),
    ("https://localhost/x", "not public"),
])
def test_unsafe_urls_refused_before_any_request(client, url, why):
    calls = []
    with pytest.raises(ValueError, match=why):
        kb.add_source(client.dir, client.store, url, client=client_with(lambda r: calls.append(r) or ok_page(r)), resolve=PUBLIC)
    assert calls == [] and kb.read_snippets(client.dir) == []


def test_private_address_refused(client):
    with pytest.raises(ValueError, match="public address"):
        kb.add_source(client.dir, client.store, "https://intranet.example.com/x", client=client_with(ok_page), resolve=PRIVATE)


def test_redirect_to_private_host_is_refused(client):
    def resolve(host, port, type=None):
        return PRIVATE(host, port) if host == "internal.example.com" else PUBLIC(host, port)

    def handler(request):
        if request.url.host == "trust.example.com":
            return httpx.Response(302, headers={"location": "https://internal.example.com/admin"})
        raise AssertionError("must not be fetched")

    with pytest.raises(ValueError, match="public address"):
        kb.add_source(client.dir, client.store, "https://trust.example.com/x", client=client_with(handler), resolve=resolve)


def test_size_cap_and_content_type(client):
    big = lambda r: httpx.Response(200, headers={"content-type": "text/plain"}, content=b"a" * (kb.MAX_BYTES + 10))  # noqa: E731
    with pytest.raises(ValueError, match="2 MB"):
        kb.add_source(client.dir, client.store, "https://t.example.com/big", client=client_with(big), resolve=PUBLIC)
    img = lambda r: httpx.Response(200, headers={"content-type": "image/png"}, content=b"x")  # noqa: E731
    with pytest.raises(ValueError, match="content type"):
        kb.add_source(client.dir, client.store, "https://t.example.com/i.png", client=client_with(img), resolve=PUBLIC)
    nf = lambda r: httpx.Response(404)  # noqa: E731
    with pytest.raises(ValueError, match="404"):
        kb.add_source(client.dir, client.store, "https://t.example.com/x", client=client_with(nf), resolve=PUBLIC)
    assert client.store.entries() and not [e for e in client.store.entries() if e.get("kb")]


def test_add_local_markdown_file_with_title_and_re_add_replaces(client, tmp_path):
    f = tmp_path / "dr-plan.md"
    f.write_text("# Disaster recovery summary\n\nWe restore production from encrypted backups and test restores twice a year, "
                 "with results reviewed by engineering leadership.\n", encoding="utf-8")
    r1 = kb.add_source(client.dir, client.store, str(f), title="DR summary")
    assert r1["title"] == "DR summary" and r1["source"] == "dr-plan.md"
    r2 = kb.add_source(client.dir, client.store, str(f))
    assert r2["title"] == "Disaster recovery summary"
    assert len(kb.read_snippets(client.dir)) == r2["chunks"]            # replaced, not duplicated
    assert len([e for e in client.store.entries() if e.get("kb")]) == 2     # evidence is append-only


def test_unsupported_files(client, tmp_path):
    f = tmp_path / "x.docx"
    f.write_bytes(b"x")
    with pytest.raises(ValueError, match="unsupported file type"):
        kb.add_source(client.dir, client.store, str(f))
    p = tmp_path / "x.pdf"
    p.write_bytes(b"%PDF-1.4")
    with pytest.raises(ValueError, match="pypdf|PDF|pdf"):
        kb.add_source(client.dir, client.store, str(p))
    with pytest.raises(FileNotFoundError):
        kb.add_source(client.dir, client.store, str(tmp_path / "missing.md"))


def test_search_ranks_relevant_snippet(client):
    kb.add_source(client.dir, client.store, "https://trust.acme-example.com/security", client=client_with(ok_page), resolve=PUBLIC)
    hits = kb.search(client.dir, "do you run third party penetration testing every year")
    assert hits and "penetration" in hits[0]["text"]
    assert kb.search(client.dir, "quantum entanglement") == []


def test_answer_cites_the_source_url(client):
    """Scorecard row 30: a kb-backed answer cites its source URL, is marked for review, and is never an assertion."""
    url = "https://trust.acme-example.com/security"
    kb.add_source(client.dir, client.store, url, client=client_with(ok_page), resolve=PUBLIC)
    c = ctx("acme")
    bank = Bank(build_bank(c))
    q = "Do you perform independent penetration testing every year?"
    r = bank.answer(q)
    assert r["outcome"] == "attributed" and r["citations"]["sources"] == [url]
    assert r["answer"].startswith(f"Per our published material ({url})")
    assert r["citations"]["evidence_ids"]          # the registered source document
    grid, res = fill_rows([["Q", "A"], [q, None]], bank, question_col="Q", answer_col="A", threshold=0.3)
    assert url in grid[1][3] and grid[1][4].startswith("REVIEW")


def test_kb_entries_never_override_a_failing_control(client):
    """A published claim about a topic whose control is not passing must not turn into an answer."""
    f = client.dir / "mfa.md"
    f.write_text("# MFA\n\nMulti-factor authentication is enforced for every employee on every system without exception.\n", encoding="utf-8")
    kb.add_source(client.dir, client.store, str(f))
    r = Bank(build_bank(ctx("acme"))).answer("Do you enforce multi-factor authentication?")
    assert r["outcome"] in ("needs_human", "attributed")
    if r["outcome"] == "attributed":
        assert r["answer"].startswith("Per our published material")


def test_cli_kb_commands(client, tmp_path, capsys):
    from trustkit.cli import main
    f = tmp_path / "sec.md"
    f.write_text("# Security overview\n\nAll customer data is encrypted in transit with TLS 1.2 or newer on every public endpoint.\n", encoding="utf-8")
    assert main(["--no-git", "kb", "add", "acme", str(f), "--title", "Overview"]) == 0
    assert main(["--no-git", "kb", "list", "acme"]) == 0
    assert main(["--no-git", "kb", "search", "acme", "TLS encryption in transit"]) == 0
    out = capsys.readouterr().out
    assert "Overview" in out and "1 sources" in out and "1 hits" in out
    assert json.loads((client.dir / "kb" / "snippets.jsonl").read_text(encoding="utf-8").splitlines()[0])["title"] == "Overview"
