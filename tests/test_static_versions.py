"""CSS and JS addresses carry a content version, and HTML is always revalidated."""

from __future__ import annotations

import hashlib
import re
import shutil
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

import pytest
from fastapi.testclient import TestClient

from ghostmark.web import static_versions
from ghostmark.web.app import create_app
from ghostmark.web.config import WebConfig

HTML = {"accept": "text/html"}


class _NoStripe:
    pass


def _config(tmp_path, base_path="/") -> WebConfig:
    return WebConfig(
        mode="hosted", base_path=base_path, public_url="https://markmyass.test", session_ttl_seconds=600,
        rate_limit_per_minute=5000, max_concurrent_jobs=4, processing_timeout_seconds=30, max_upload_mb=10,
        stats_db_path=str(tmp_path / "s.db"), batch_enabled=True, commerce_db_path=str(tmp_path / "c.db"),
    )


def _pages(app) -> list[str]:
    """Every HTML route the app declares, so a new page is covered on its own.

    /batch is added by hand: recent FastAPI versions do not list the routes of
    an included router in ``app.routes``.
    """

    paths = [r.path for r in app.routes if "text/html" in str(getattr(getattr(r, "response_class", None), "media_type", ""))]
    lab = [f"/lab/{slug}" for slug in re.findall(r"/lab/([\w-]+)</loc>", TestClient(app).get("/sitemap.xml").text)]
    return sorted({"/batch", *lab, *(p for p in paths if "{" not in p)})


class _Assets(HTMLParser):
    """Local addresses the browser loads as CSS or JS."""

    def __init__(self) -> None:
        super().__init__()
        self.found: list[str] = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        url = attrs.get("src") if tag == "script" else attrs.get("href") if tag == "link" else None
        is_asset = tag == "script" or urlsplit(url or "").path.endswith((".css", ".js"))
        if url and is_asset and not urlsplit(url).netloc:
            self.found.append(url)


def _assets(html: str) -> list[str]:
    parser = _Assets()
    parser.feed(html)
    return parser.found


@pytest.mark.parametrize("base_path", ["/", "/ghostmark/"])
def test_no_page_serves_a_local_css_or_js_without_its_version(tmp_path, base_path):
    app = create_app(_config(tmp_path, base_path), batch_gateway=_NoStripe())
    client = TestClient(app)
    pages = _pages(app)
    assert {"/", "/fr", "/batch", "/legal", "/privacy", "/skill", "/lab", "/benchmarks"} <= set(pages) and len(pages) > 20
    for path in [*pages, "/no-such-page"]:
        response = client.get(path, headers=HTML)
        assert response.status_code == (404 if path == "/no-such-page" else 200), path
        assert response.headers["cache-control"] == "no-cache", path
        assets = _assets(response.text)
        assert any("style.css" in a for a in assets), path
        for url in assets:
            parts = urlsplit(url)
            assert re.fullmatch(r"v=[0-9a-f]{12}", parts.query), f"{path}: {url}"
            served = client.get(urljoin("/", url))
            assert served.status_code == 200, url
            assert parts.query == "v=" + hashlib.sha256(served.content).hexdigest()[:12], url


def test_the_address_changes_only_when_the_file_changes(tmp_path, monkeypatch):
    copy = tmp_path / "static"
    shutil.copytree(static_versions.STATIC_DIR, copy)
    monkeypatch.setattr(static_versions, "STATIC_DIR", copy)

    def addresses(run: str) -> dict[str, str]:
        (tmp_path / run).mkdir()
        client = TestClient(create_app(_config(tmp_path / run), batch_gateway=_NoStripe()))
        return {urlsplit(a).path: a for page in ("/", "/fr", "/lab") for a in _assets(client.get(page).text)}

    before = addresses("a")
    assert addresses("b") == before  # a restart alone changes nothing
    for name in ("style.css", "i18n-fr.js"):
        with (copy / name).open("a", encoding="utf-8") as f:
            f.write("\n/* new release */\n")
    after = addresses("c")
    assert {p for p in before if before[p] != after[p]} == {"static/style.css", "static/i18n-fr.js"}


def test_only_local_css_and_js_are_touched(tmp_path):
    (tmp_path / "a.js").write_text("1", encoding="utf-8")
    kept = '<img src="static/x.png"><link href="static/favicon.ico"><script src="https://x.test/static/a.js"></script>'
    assert static_versions.version_assets(kept, tmp_path) == kept
    with pytest.raises(FileNotFoundError):
        static_versions.version_assets('<script src="static/missing.js">', tmp_path)


def test_other_responses_keep_their_cache_headers(tmp_path):
    client = TestClient(create_app(_config(tmp_path), batch_gateway=_NoStripe()))
    for path in ("/static/style.css", "/sitemap.xml", "/api/config"):
        assert "cache-control" not in client.get(path).headers, path
