"""Knowledge hub: ingest a client's own public security pages and documents as cited snippets.

- Sources: a local file (md/txt/html, pdf only if `pypdf` is installed) or a PUBLIC https URL.
- URL fetches are GET-only, https-only, never carry credentials (no auth headers, no cookies, no
  netrc/proxy env, no userinfo or token-like query keys), refuse non-public addresses (SSRF) on every
  redirect hop, and stop reading at 2 MB.
- Text is redacted (secrets always, emails always) *before* it is stored or chunked, then the source
  document is registered as evidence (meta kb=true) and chunks go to `<client>/kb/snippets.jsonl`.
"""
from __future__ import annotations

import hashlib
import ipaddress
import json
import re
import socket
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qs, urljoin, urlsplit

import httpx

from .evidence import EvidenceStore
from .readonly import _TOKENISH
from .redact import redact
from .retrieval import Index

MAX_BYTES = 2 * 1024 * 1024
TIMEOUT_S = 10.0
MAX_REDIRECTS = 3
CHUNK_CHARS = 700
MIN_CHUNK_CHARS = 40
MAX_CHUNKS = 400
TEXT_TYPES = ("text/html", "application/xhtml+xml", "text/plain", "text/markdown")
LOCAL_SUFFIXES = {".md", ".markdown", ".txt", ".html", ".htm", ".pdf"}


def kb_dir(client_dir: Path) -> Path:
    return Path(client_dir) / "kb"


def snippets_path(client_dir: Path) -> Path:
    return kb_dir(client_dir) / "snippets.jsonl"


# ---------------------------------------------------------------------------------- fetching
def _public_ip(addr: str) -> bool:
    ip = ipaddress.ip_address(addr.split("%")[0])
    return ip.is_global and not ip.is_multicast


def assert_public_url(url: str, resolve: Callable = socket.getaddrinfo) -> None:
    parts = urlsplit(url)
    host = parts.hostname or ""
    if parts.scheme != "https":
        raise ValueError("kb: only public https URLs are accepted")
    if parts.username or parts.password:
        raise ValueError("kb: credentials in the URL are not allowed")
    if _TOKENISH & {k.lower() for k in parse_qs(parts.query)}:
        raise ValueError("kb: token-like query parameters are not allowed in URLs")
    if not host or host == "localhost" or host.endswith((".local", ".internal", ".localhost")):
        raise ValueError(f"kb: host {host!r} is not public")
    try:
        infos = resolve(host, parts.port or 443, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise ValueError(f"kb: cannot resolve host {host!r}") from exc
    addrs = {i[4][0] for i in infos}
    if not addrs or not all(_public_ip(a) for a in addrs):
        raise ValueError(f"kb: host {host!r} does not resolve to a public address")


def fetch_url(url: str, *, client: httpx.Client | None = None, resolve: Callable = socket.getaddrinfo) -> tuple[bytes, str]:
    """GET a public https URL; returns (body bytes, content-type). No auth is ever attached."""
    own = client is None
    http = client or httpx.Client(timeout=TIMEOUT_S, trust_env=False, follow_redirects=False)
    try:
        current = url
        for _ in range(MAX_REDIRECTS + 1):
            assert_public_url(current, resolve)
            with http.stream("GET", current, headers={"User-Agent": "trustkit-kb/0.1", "Accept": "text/html,text/plain,text/markdown"}) as r:
                if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("location"):
                    current = urljoin(current, r.headers["location"])
                    continue
                if r.status_code != 200:
                    raise ValueError(f"kb: fetch failed with status {r.status_code}")
                ctype = r.headers.get("content-type", "").split(";")[0].strip().lower()
                if ctype not in TEXT_TYPES:
                    raise ValueError(f"kb: unsupported content type {ctype or 'unknown'!r} (html, md and txt only)")
                if int(r.headers.get("content-length", "0") or 0) > MAX_BYTES:
                    raise ValueError("kb: document larger than 2 MB")
                buf = bytearray()
                for chunk in r.iter_bytes():
                    buf += chunk
                    if len(buf) > MAX_BYTES:
                        raise ValueError("kb: document larger than 2 MB")
                return bytes(buf), ctype
        raise ValueError("kb: too many redirects")
    finally:
        if own:
            http.close()


# ---------------------------------------------------------------------------------- extraction
class _Text(HTMLParser):
    SKIP = {"script", "style", "noscript", "svg", "template", "head", "nav", "footer", "form"}
    BLOCK = {"p", "div", "section", "article", "li", "ul", "ol", "br", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "table", "main"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.title = ""
        self._skip = 0
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        if tag == "title":
            self._in_title = True
        if tag in self.SKIP:
            self._skip += 1
        if tag in self.BLOCK:
            self.parts.append("\n\n" if tag.startswith("h") or tag in ("p", "div", "section", "article") else "\n")

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        if tag in self.SKIP and self._skip:
            self._skip -= 1
        if tag in self.BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        elif not self._skip:
            self.parts.append(data)


def html_to_text(html: str) -> tuple[str, str]:
    p = _Text()
    p.feed(html)
    text = "".join(p.parts)
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r"\n[ \t]+", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text, re.sub(r"\s+", " ", p.title).strip()


def extract_text(data: bytes, name: str, ctype: str = "") -> tuple[str, str]:
    """Return (plain text, detected title)."""
    suffix = Path(name).suffix.lower()
    if suffix == ".pdf" or ctype == "application/pdf":
        try:
            import io

            from pypdf import PdfReader  # optional; not a core dependency
        except ImportError as exc:
            raise ValueError("kb: pdf support needs pypdf, which is not installed (use md, txt or html)") from exc
        text = "\n\n".join((pg.extract_text() or "") for pg in PdfReader(io.BytesIO(data)).pages)
        return text.strip(), ""
    raw = data.decode("utf-8", errors="replace")
    if suffix in (".html", ".htm") or ctype in ("text/html", "application/xhtml+xml"):
        return html_to_text(raw)
    title = ""
    m = re.match(r"\s*#\s+(.+)", raw)
    if m:
        title = m.group(1).strip()
    return raw.strip(), title


def chunk_text(text: str, size: int = CHUNK_CHARS) -> list[str]:
    paras = [re.sub(r"\s+", " ", p).strip() for p in re.split(r"\n\s*\n", text)]
    chunks: list[str] = []
    cur = ""
    for p in paras:
        if not p:
            continue
        while len(p) > size:                                  # split very long paragraphs on sentence ends
            cut = max(p.rfind(". ", 0, size), p.rfind("; ", 0, size))
            cut = cut + 1 if cut > size // 3 else size
            piece, p = p[:cut].strip(), p[cut:].strip()
            if cur:
                chunks.append(cur)
                cur = ""
            chunks.append(piece)
        if cur and len(cur) + len(p) + 1 > size:
            chunks.append(cur)
            cur = p
        else:
            cur = f"{cur} {p}".strip()
    if cur:
        chunks.append(cur)
    return [c for c in chunks if len(c) >= MIN_CHUNK_CHARS][:MAX_CHUNKS]


# ---------------------------------------------------------------------------------- storage
def read_snippets(client_dir: Path) -> list[dict]:
    f = snippets_path(client_dir)
    if not f.exists():
        return []
    return [json.loads(line) for line in f.read_text(encoding="utf-8").splitlines() if line.strip()]


def _write_snippets(client_dir: Path, rows: list[dict]) -> None:
    f = snippets_path(client_dir)
    f.parent.mkdir(parents=True, exist_ok=True)
    with f.open("w", encoding="utf-8", newline="\n") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n")


def add_source(client_dir: Path, store: EvidenceStore, source: str, *, title: str | None = None,
               mask_emails: bool = True, now: datetime | None = None,
               client: httpx.Client | None = None, resolve: Callable = socket.getaddrinfo) -> dict:
    """Ingest a URL or file. Returns {source, title, chunks, evidence_id}."""
    now = now or datetime.now(timezone.utc)
    if re.match(r"^[a-z][a-z0-9+.-]*://", source, re.I):
        data, ctype = fetch_url(source, client=client, resolve=resolve)
        name = Path(urlsplit(source).path).name or urlsplit(source).hostname or "page"
        if ctype in ("text/html", "application/xhtml+xml") and not name.lower().endswith((".html", ".htm")):
            name += ".html"
        label = source
        method = "fetched https GET (no auth)"
    else:
        p = Path(source)
        if not p.is_file():
            raise FileNotFoundError(f"no such file: {source}")
        if p.suffix.lower() not in LOCAL_SUFFIXES:
            raise ValueError(f"kb: unsupported file type {p.suffix!r} (md, txt, html; pdf needs pypdf)")
        if p.stat().st_size > MAX_BYTES:
            raise ValueError("kb: document larger than 2 MB")
        data, ctype, name, label, method = p.read_bytes(), "", p.name, p.name, f"added file {p.name}"
    text, detected = extract_text(data, name, ctype)
    text = redact(text, mask_emails)
    if not text.strip():
        raise ValueError("kb: no extractable text")
    chunks = chunk_text(text)
    if not chunks:
        raise ValueError("kb: no usable text chunks (too short)")
    title = (title or detected or name).strip()
    stored = redact(data.decode("utf-8", errors="replace"), mask_emails).encode("utf-8") if not name.lower().endswith(".pdf") else data
    ev = store.add_bytes(stored, name=name, now=now,
                         meta={"source": "kb", "kb": True, "method": method, "note": title[:120]})
    key = hashlib.sha1(label.encode("utf-8")).hexdigest()[:6]
    rows = [r for r in read_snippets(client_dir) if r["source"] != label]
    rows += [{"id": f"KB-{key}-{i:03d}", "source": label, "title": title, "fetched_at": now.isoformat(timespec="seconds"),
              "text": c, "evidence_id": ev["id"]} for i, c in enumerate(chunks, start=1)]
    _write_snippets(client_dir, rows)
    return {"source": label, "title": title, "chunks": len(chunks), "evidence_id": ev["id"]}


def sources(client_dir: Path) -> list[dict]:
    out: dict[str, dict] = {}
    for r in read_snippets(client_dir):
        s = out.setdefault(r["source"], {"source": r["source"], "title": r["title"], "fetched_at": r["fetched_at"],
                                         "chunks": 0, "evidence_id": r.get("evidence_id")})
        s["chunks"] += 1
    return list(out.values())


def search(client_dir: Path, query: str, k: int = 5) -> list[dict]:
    rows = read_snippets(client_dir)
    if not rows:
        return []
    idx = Index([[(r["title"], 2.0), (r["text"], 1.0)] for r in rows])
    return [{**rows[i], "score": round(s, 3)} for i, s, _ in idx.search(query, k)]
