"""The four bilingual landing pages: complete, consistent, and launched."""

from __future__ import annotations

import json
import re
from pathlib import Path
from urllib.parse import urljoin

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from ghostmark.web import landing
from ghostmark.web.app import INDEXABLE_PAGES, create_app
from ghostmark.web.batch import CHECKOUT_SOURCES
from ghostmark.web.config import WebConfig
from ghostmark.web.landing import LANDING_PAGE_META, LASTMOD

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
    assert [e["item"] for e in crumbs["itemListElement"]] == [SITE + ("/fr" if lang == "fr" else ""), SITE + meta.path]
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
    home = "fr" if lang == "fr" else r"\."
    assert len(re.findall(rf'<a class="btn primary" href="{home}#input-section">', html)) >= 2
    assert re.search(r'<script src="static/checkout\.js\?v=\w+"></script>', html) and "<script>" not in html
    assert "<!--" not in html and "CAPTURE" not in html and "[[" not in html and "SCREENSHOT" not in html and "{." not in html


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
            assert CHECKOUT_SOURCES[f"{other}_{lang}"] in seen and {"/legal", "/privacy", "/fr" if lang == "fr" else "/"} <= seen


def test_pages_are_launched(client):
    sitemap, llms = client.get("/sitemap.xml").text, client.get("/llms.txt").text
    for meta in LANDING_PAGE_META.values():
        resp = client.get(meta.path)
        assert '<meta name="robots" content="index, follow" />' in resp.text and "x-robots-tag" not in resp.headers
        assert meta.path in INDEXABLE_PAGES
        assert f"<loc>{SITE}{meta.path}</loc><lastmod>{LASTMOD}</lastmod>" in sitemap
        assert SITE + meta.path in llms


def _paths(lang):
    return [CHECKOUT_SOURCES[f"{topic}_{lang}"].lstrip("/") for topic in ("instagram", "shopify")]


def test_footers_link_to_the_pages_in_the_readers_language(client):
    # Fixed-language pages: only the links of that language.
    for path in (p for p in INDEXABLE_PAGES if p != "/"):
        footer = client.get(path).text.split("<footer>")[1]
        mine, other = ("fr", "en") if path.startswith("/fr") else ("en", "fr")
        assert all(f'href="{p}"' in footer for p in _paths(mine)), path
        assert not any(f'href="{p}"' in footer for p in _paths(other)), path
    # Translated pages: English source, label and target both swapped to French.
    fr = dict(re.findall(r'"(footer\.link\.[\w.]+)": "([^"]+)"', (STATIC / "i18n-fr.js").read_text(encoding="utf-8")))
    for name in ("index.html", "batch.html", "legal.html", "privacy.html"):
        footer = (STATIC / name).read_text(encoding="utf-8").split("<footer>")[1]
        for topic, english, french in zip(("instagram", "shopify"), _paths("en"), _paths("fr"), strict=True):
            key = f"footer.link.{topic}"
            assert f'<a href="{english}" data-i18n="{key}" data-i18n-attr="href:{key}.href">' in footer, name
            assert fr[f"{key}.href"] == french and "étiquetée" in fr[key]


@pytest.mark.parametrize("key", KEYS)
def test_our_test_section_is_honest(client, key):
    html = client.get(LANDING_PAGE_META[key].path).text
    fr = key.endswith("_fr")
    section = html.split(">Notre test</h2>" if fr else ">Our test</h2>")[1].split("<h2")[0]
    expected = (
        ("28 décembre 2026", "un marqueur IPTC « retouchée par IA » et une signature C2PA", "exprès pour le test", "Nous ne savons pas lequel des deux signaux", "un seul essai, pas une garantie")
        if fr
        else ("December 28, 2026", "marker and a C2PA signature", "on purpose for this test", "We do not know which of the two signals", "a single trial, not a guarantee")
    )
    assert all(text in section for text in (*expected, "Content in this post may have been modified with AI"))
    assert ("dans le menu de la publication, et non sous le nom du compte" if fr else "in the post's menu, not under the account name") in html


def test_screenshots_appear_only_once_both_files_exist(tmp_path, monkeypatch):
    monkeypatch.setattr(landing, "CAPTURES_DIR", tmp_path)
    names = list(landing.CAPTURES)
    Image.new("RGB", (30, 60)).save(tmp_path / names[0])
    assert "[[" not in landing._body_html("instagram_fr", "fr") and "<figure" not in landing._body_html("instagram_fr", "fr")
    Image.new("RGB", (30, 50)).save(tmp_path / names[1])
    for key in KEYS:
        html = landing._body_html(key, key.split("_")[1])
        assert re.findall(r'<img src="static/art/([\w.-]+)" alt="[^"]+" width="30" height="(\d+)"', html) == [(names[0], "60"), (names[1], "50")]


@pytest.mark.parametrize("key", KEYS)
def test_header_links_to_the_tool(client, key):
    header = client.get(LANDING_PAGE_META[key].path).text.split("<header")[1].split("</header>")[0]
    home, label = ("fr", "Nettoyer une photo") if key.endswith("_fr") else (".", "Clean a photo")
    assert f'<a class="tool-link" href="{home}#input-section">{label}</a>' in header
    assert f'<a href="{home}" class="brand-link">' in header


def test_other_article_pages_are_unchanged(client):
    html = client.get("/c2pa-remover").text
    assert '<html lang="en">' in html and 'content="index, follow"' in html
    assert "hreflang" not in html and "checkout.js" not in html and "tool-link" not in html
