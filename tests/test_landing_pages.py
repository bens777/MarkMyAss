"""The four bilingual landing pages: complete, consistent, and still hidden."""

from __future__ import annotations

import json
import re
from pathlib import Path
from urllib.parse import urljoin

import pytest
from fastapi.testclient import TestClient

from ghostmark.web.app import INDEXABLE_PAGES, create_app
from ghostmark.web.batch import CHECKOUT_SOURCES
from ghostmark.web.config import WebConfig
from ghostmark.web.landing import LANDING_PAGE_META

SITE = "https://markmyass.test"
STATIC = Path(__file__).resolve().parents[1] / "src" / "ghostmark" / "web" / "static"
KEYS = list(LANDING_PAGE_META)


def _client(base_path="/", public_url=SITE):
    return TestClient(create_app(WebConfig(
        mode="local", base_path=base_path, public_url=public_url, session_ttl_seconds=600, rate_limit_per_minute=1000,
        max_concurrent_jobs=4, processing_timeout_seconds=30, max_upload_mb=10,
    )))


@pytest.fixture(scope="module")
def client():
    with _client() as c:
        yield c


def test_the_four_pages_are_purchase_sources():
    assert set(KEYS) == set(CHECKOUT_SOURCES) - {"batch"}
    assert {k: m.path for k, m in LANDING_PAGE_META.items()} == {k: CHECKOUT_SOURCES[k] for k in KEYS}


@pytest.mark.parametrize("key", KEYS)
def test_head_is_complete_in_the_right_language(client, key):
    meta, (topic, lang) = LANDING_PAGE_META[key], key.split("_")
    resp = client.get(meta.path)
    html = resp.text
    assert resp.status_code == 200 and f'<html lang="{lang}">' in html
    assert f"<title>{meta.title}</title>" in html and html.count("<h1") == 1
    assert f'<meta name="description" content="{meta.description}" />' in html
    assert f'<link rel="canonical" href="{SITE}{meta.path}" />' in html
    fr, en = (SITE + CHECKOUT_SOURCES[f"{topic}_{x}"] for x in ("fr", "en"))
    assert re.findall(r'hreflang="([\w-]+)" href="(https[^"]+)"', html) == [("fr", fr), ("en", en), ("x-default", en)]
    for tag in ("og:title", "og:description", "og:url", "og:image", "og:locale", "twitter:card", "twitter:title", "twitter:image"):
        assert f'"{tag}"' in html, tag
    crumbs = json.loads(re.search(r'<script type="application/ld\+json">(.*?)</script>', html).group(1))
    assert crumbs["@type"] == "BreadcrumbList"
    assert [e["item"] for e in crumbs["itemListElement"]] == [SITE, SITE + meta.path]
    if lang == "fr":
        assert "Skip to main content" not in html and "Mentions légales" in html and "Accueil" in html


@pytest.mark.parametrize("key", KEYS)
def test_buttons_and_no_placeholder(client, key):
    html = client.get(LANDING_PAGE_META[key].path).text
    lang = key.split("_")[1]
    pay = re.findall(r"<a [^>]*data-checkout-src[^>]*>", html)
    assert len(pay) == 1 and f'data-checkout-src="{key}"' in pay[0] and f'data-checkout-locale="{lang}"' in pay[0]
    assert 'href="batch"' in pay[0] and 'class="btn primary"' in pay[0]
    terms = "Conditions générales de vente" if lang == "fr" else "Terms of sale"
    assert re.search(rf'data-checkout-src[^>]*>[^<]*1[.,]99[^<]*</a></p>\s*<p class="checkout-terms"><a href="legal">{terms}</a></p>', html)
    assert len(re.findall(r'<a class="btn primary" href="\.#input-section">', html)) >= 2
    assert '<script src="static/checkout.js"></script>' in html and "<script>" not in html
    assert "<!--" not in html and "CAPTURE" not in html and "SCREENSHOT" not in html and "{." not in html


@pytest.mark.parametrize(("base_path", "public_url"), [("/", SITE), ("/ghostmark/", f"{SITE}/ghostmark")])
def test_every_internal_link_works_with_the_base_tag(base_path, public_url):
    """Resolve each href like a browser does, then request it."""

    with _client(base_path, public_url) as c:
        for key, meta in LANDING_PAGE_META.items():
            html = c.get(meta.path).text
            base = urljoin(public_url + meta.path, re.search(r'<base href="([^"]+)"', html).group(1))
            assert base == public_url.rstrip("/") + "/"
            seen = set()
            for href in re.findall(r'<(?:a|link|script|img)[^>]*?\s(?:href|src)="([^"]+)"', html):
                url = urljoin(base, href)
                if not url.startswith(base):
                    continue
                path, _, fragment = url[len(base) - 1:].partition("#")
                if path == "/batch":  # mounted only when the paid lot is configured
                    continue
                page = c.get(path)
                assert page.status_code == 200, (key, href)
                assert not fragment or f'id="{fragment}"' in page.text, (key, href)
                seen.add(path)
            topic, lang = key.split("_")
            other = "shopify" if topic == "instagram" else "instagram"
            assert CHECKOUT_SOURCES[f"{other}_{lang}"] in seen and {"/legal", "/privacy", "/"} <= seen


def test_pages_stay_hidden_until_launch(client):
    paths = [m.path for m in LANDING_PAGE_META.values()]
    for path in paths:
        assert '<meta name="robots" content="noindex" />' in client.get(path).text
    public = [client.get(p).text for p in (*INDEXABLE_PAGES, "/legal", "/privacy", "/sitemap.xml", "/llms.txt", "/robots.txt")]
    public += [(STATIC / n).read_text(encoding="utf-8") for n in ("batch.html", "batch.js", "app.js", "i18n-fr.js")]
    assert not [p for p in paths if any(p.lstrip("/") in text for text in public)]


def test_other_article_pages_are_unchanged(client):
    html = client.get("/c2pa-remover").text
    assert '<html lang="en">' in html and 'content="index, follow"' in html
    assert "hreflang" not in html and "checkout.js" not in html
