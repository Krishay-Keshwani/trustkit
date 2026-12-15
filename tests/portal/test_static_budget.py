"""Byte budgets for what every portal page downloads (not a browser test: plain file sizes)."""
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
    assert CSS.stat().st_size <= 40 * 1024
    assert (STATIC / "portal.js").stat().st_size <= 5 * 1024
