"""Byte budgets for what every portal page downloads, and the /static-only compression that makes them true.

The CSS budget is a transfer budget: dossier.css is served gzip-compressed from /static. HTML is never compressed
(BREACH: every form carries a constant per-session CSRF token next to reflected text)."""
import gzip
import re
from pathlib import Path

STATIC = Path(__file__).resolve().parents[2] / "src" / "trustportal" / "static"
CSS = STATIC / "dossier.css"


def _font_files() -> dict[str, Path]:
    css = CSS.read_text(encoding="utf-8")
    urls = re.findall(r'url\("(fonts/[^"]+\.woff2)"\)', css)
    assert urls, "dossier.css references no woff2 files"
    return {u: STATIC / u for u in urls}


def test_fonts_every_page_loads_fit_the_budget():
    files = _font_files()
    assert all(p.is_file() for p in files.values()), files
    per_page = {u: p.stat().st_size for u, p in files.items() if "PlexMono" not in u}   # Plex Mono only loads where <code> appears
    assert set(per_page) == {"fonts/Newsreader.woff2", "fonts/Newsreader-Italic.woff2", "fonts/InstrumentSans.woff2"}
    total = sum(per_page.values())
    assert total <= 120 * 1024, f"{total} bytes: {per_page}"


def test_css_and_js_budgets():
    raw = CSS.read_bytes()
    assert len(raw) <= 64 * 1024, f"dossier.css is {len(raw)} bytes raw"
    zipped = len(gzip.compress(raw, 9))
    assert zipped <= 14 * 1024, f"dossier.css is {zipped} bytes gzip -9"
    assert (STATIC / "portal.js").stat().st_size <= 5 * 1024


def test_static_css_is_served_gzipped_and_matches_the_file(env):
    c = env.client()
    r = c.get("/static/dossier.css", headers={"Accept-Encoding": "gzip"})
    assert r.status_code == 200 and r.headers["content-encoding"] == "gzip"
    assert "accept-encoding" in r.headers["vary"].lower()
    assert r.content == CSS.read_bytes()                                  # httpx decodes: same bytes as on disk
    assert int(r.headers["content-length"]) < CSS.stat().st_size // 2    # and the wire size is the compressed one


def test_static_css_without_gzip_is_identity_with_the_same_headers(env):
    c = env.client()
    plain = c.get("/static/dossier.css", headers={"Accept-Encoding": "identity"})
    zipped = c.get("/static/dossier.css", headers={"Accept-Encoding": "gzip"})
    assert plain.status_code == 200 and "content-encoding" not in plain.headers
    assert plain.content == CSS.read_bytes() and int(plain.headers["content-length"]) == CSS.stat().st_size
    assert "accept-encoding" in plain.headers["vary"].lower()
    skip = {"content-length", "content-encoding", "date"}
    same = lambda r: {k: v for k, v in r.headers.items() if k not in skip}      # noqa: E731
    assert same(plain) == same(zipped)                                    # security, caching, ETag: identical
    for h in ("content-security-policy", "x-content-type-options", "x-frame-options", "referrer-policy"):
        assert h in zipped.headers, h
    assert "cache-control" not in zipped.headers or "no-store" not in zipped.headers["cache-control"]


def test_only_css_and_js_are_compressed_under_static(env):
    c = env.client()
    gz = {"Accept-Encoding": "gzip"}
    js = c.get("/static/vendor/gsap-3.15.1.min.js", headers=gz)
    assert js.status_code == 200 and js.headers.get("content-encoding") == "gzip"
    font = c.get("/static/fonts/Newsreader.woff2", headers=gz)
    assert font.status_code == 200 and "content-encoding" not in font.headers      # woff2 is already compressed
    assert int(font.headers["content-length"]) == (STATIC / "fonts" / "Newsreader.woff2").stat().st_size
    assert c.get("/static/nope.css", headers=gz).status_code == 404


def test_html_is_never_compressed(env):
    c = env.client()
    for path in ("/login", "/static-not-a-file", "/"):
        r = c.get(path, headers={"Accept-Encoding": "gzip, deflate, br"})
        assert "content-encoding" not in r.headers, (path, r.headers)
        assert "accept-encoding" not in r.headers.get("vary", "").lower(), path
    r = c.get("/login", headers={"Accept-Encoding": "gzip"})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")
    assert int(r.headers["content-length"]) == len(r.content)               # the bytes on the wire are the HTML
    assert r.headers["cache-control"] == "no-store"
