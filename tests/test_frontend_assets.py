"""Third-party browser code is pinned and verified, or served from the app itself."""

import base64
import hashlib
import re
from html.parser import HTMLParser
from pathlib import Path

import pytest

APP = Path(__file__).parent.parent / "app"
PAGES = sorted((APP / "templates").rglob("*.html"))


class _External(HTMLParser):
    """Scripts and stylesheets loaded from another host."""

    def __init__(self):
        super().__init__()
        self.assets = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        url = attrs.get("src") if tag == "script" else None
        if tag == "link" and attrs.get("rel") == "stylesheet":
            url = attrs.get("href")
        if url and re.match(r"(https?:)?//", url):
            self.assets.append((url, attrs))


def _external(page: Path) -> list:
    parser = _External()
    parser.feed(page.read_text(encoding="utf-8"))
    return parser.assets


@pytest.mark.parametrize("page", PAGES, ids=lambda p: p.name)
def test_external_assets_are_pinned_with_integrity(page):
    for url, attrs in _external(page):
        assert re.search(r"[@/]\d+\.\d+\.\d+/", url), f"{url} has no exact version"
        assert re.fullmatch(r"sha(384|512)-[A-Za-z0-9+/=]+", attrs.get("integrity") or ""), f"{url} has no integrity"
        assert attrs.get("crossorigin") == "anonymous", f"{url} needs crossorigin"


def test_the_check_sees_the_pinned_assets():
    urls = " ".join(url for url, _ in _external(APP / "templates" / "base.html"))
    for name in ("chart.js", "htmx.org", "alpinejs", "font-awesome"):
        assert name in urls


def test_vendored_tailwind_is_unmodified_and_served(client):
    data = client.get("/static/vendor/tailwind-3.4.17.js").content
    digest = "sha384-" + base64.b64encode(hashlib.sha384(data).digest()).decode()
    assert digest in (APP / "static" / "vendor" / "README.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("path", ["/pulse", "/profiles"])
def test_pages_load_the_local_tailwind(client, path):
    page = client.get(path).text
    assert "/static/vendor/tailwind-3.4.17.js?v=" in page
    assert "cdn.tailwindcss.com" not in page
