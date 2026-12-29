"""No sideways scrolling and no overlapping header, whatever the phone width or language."""

from __future__ import annotations

import socket
import threading
import time

import pytest

from ghostmark.web.app import create_app
from ghostmark.web.config import WebConfig
from ghostmark.web.landing import LANDING_PAGE_META


@pytest.fixture(scope="module")
def site():
    uvicorn = pytest.importorskip("uvicorn")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    config = WebConfig(
        mode="local", base_path="/", public_url=f"http://127.0.0.1:{port}", session_ttl_seconds=600,
        rate_limit_per_minute=5000, max_concurrent_jobs=4, processing_timeout_seconds=30, max_upload_mb=10,
    )
    server = uvicorn.Server(uvicorn.Config(create_app(config), host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.time() + 20
    while not server.started and time.time() < deadline:
        time.sleep(0.05)
    yield config.public_url
    server.should_exit = True
    thread.join(timeout=10)


@pytest.mark.parametrize(("path", "locale"), [("/", "fr-FR"), ("/", "en-US"), ("/fr", "en-US")])
def test_homepage_never_overflows(site, path, locale):
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as p:
        try:
            browser = p.chromium.launch()  # isolated, project-owned
        except sync_api.Error as exc:
            pytest.skip(f"Playwright Chromium unavailable: {exc}")
        page = browser.new_page(locale=locale)
        page.goto(site + path)
        for width in (320, 360, 375, 390, 414, 430, 440, 480, 520, 521, 600, 768, 861, 1280):
            page.set_viewport_size({"width": width, "height": 800})
            assert page.evaluate("document.documentElement.scrollWidth - innerWidth") <= 0, width
            if width <= 520:
                for selector in (".top-nav .nav-cta", "#theme-toggle", "#nav-burger", ".top-nav .brand-link"):
                    box = page.locator(selector).bounding_box()
                    assert box and box["x"] >= 0 and box["x"] + box["width"] <= width, (width, selector)
        page.set_viewport_size({"width": 320, "height": 800})
        page.click("#nav-burger")
        menu = page.locator("#nav-links").bounding_box()
        assert menu["x"] >= 0 and menu["x"] + menu["width"] <= 320
        browser.close()


def test_landing_headers_never_overflow_or_overlap(site):
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as p:
        try:
            browser = p.chromium.launch()  # isolated, project-owned
        except sync_api.Error as exc:
            pytest.skip(f"Playwright Chromium unavailable: {exc}")
        page = browser.new_page()
        for meta in LANDING_PAGE_META.values():
            page.goto(site + meta.path)
            for width in (320, 360, 375, 390, 400, 401, 414, 430, 431, 480, 768, 1280):
                page.set_viewport_size({"width": width, "height": 800})
                assert page.evaluate("document.documentElement.scrollWidth - innerWidth") <= 0, (meta.path, width)
                brand, tool, lang = (
                    page.locator(f".article-header {s}").bounding_box() for s in (".brand-link", ".tool-link", ".lang-switch")
                )
                assert brand["x"] + brand["width"] < lang["x"], (meta.path, width)
                assert lang["x"] + lang["width"] <= width, (meta.path, width)
                if width > 400:  # one line: brand, link, languages
                    assert brand["x"] + brand["width"] < tool["x"], (meta.path, width)
                    assert tool["x"] + tool["width"] < lang["x"], (meta.path, width)
                else:  # the link sits on its own line
                    assert tool["y"] >= brand["y"] + brand["height"] - 1, (meta.path, width)
        browser.close()
