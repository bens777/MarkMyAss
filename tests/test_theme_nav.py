"""Theme default/toggle + responsive header: server-rendered guarantees.

Dark is the canonical MarkMyAss identity: a fresh visitor gets dark
regardless of prefers-color-scheme; light is an explicit, persisted
choice (localStorage "markmyass-theme") applied before first paint by
static/theme-init.js. The mobile header keeps the PixaCash CTA and the
theme toggle OUTSIDE the hamburger.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ghostmark.web.app import create_app
from ghostmark.web.config import WebConfig

STATIC = Path(__file__).parent.parent / "src" / "ghostmark" / "web" / "static"


def _config(**overrides) -> WebConfig:
    base = dict(
        mode="hosted",
        base_path="/",
        public_url="https://markmyass.com",
        session_ttl_seconds=480,
        rate_limit_per_minute=1000,
        max_concurrent_jobs=4,
        processing_timeout_seconds=30,
        max_upload_mb=10,
    )
    base.update(overrides)
    return WebConfig(**base)


@pytest.fixture(scope="module")
def client():
    return TestClient(create_app(_config()))


# --- Theme selection ---------------------------------------------------------------------


def test_css_dark_is_default_and_light_is_explicit_opt_in():
    css = (STATIC / "style.css").read_text(encoding="utf-8")
    # Strip comments so prose explaining the policy can't trip the check.
    css_rules = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    # Light palette only via the data-theme attribute, never via system pref.
    assert ':root[data-theme="light"]' in css_rules
    assert "prefers-color-scheme" not in css_rules
    # Reduced-motion handling must survive the theme rework.
    assert "prefers-reduced-motion" in css_rules
    # Dark tokens are the :root default.
    root_block = css.split(":root {", 1)[1].split("}", 1)[0]
    assert "--bg: #0e1b33" in root_block


def test_theme_init_runs_before_stylesheet_on_homepage_and_articles(client):
    for path in ("/", "/lab", "/skill", "/claude-watermark-remover"):
        html = client.get(path).text
        init = html.find("static/theme-init.js")
        css = html.find("static/style.css")
        assert 0 < init < css, f"{path}: theme-init.js must load before the stylesheet"


def test_theme_init_defaults_dark_and_uses_storage_key():
    js = (STATIC / "theme-init.js").read_text(encoding="utf-8")
    js_code = re.sub(r"^\s*//.*$", "", js, flags=re.M)  # strip comment prose
    assert "markmyass-theme" in js_code
    assert '"dark"' in js_code
    # Only an explicit "light" choice selects light; never matchMedia.
    assert "matchMedia" not in js_code and "prefers-color-scheme" not in js_code


def test_toggle_button_present_with_accessible_labels(client):
    html = client.get("/").text
    assert 'id="theme-toggle"' in html
    assert 'aria-label="Switch to light mode"' in html  # dark is the default state
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    assert '"Switch to light mode"' in js and '"Switch to dark mode"' in js
    assert 'localStorage.setItem("markmyass-theme"' in js


# --- Responsive header -------------------------------------------------------------------


def test_secondary_nav_grouped_with_cta_and_toggle_outside(client):
    html = client.get("/").text
    nav_links = re.search(r'<div id="nav-links" class="nav-links">(.*?)</div>', html, re.S)
    assert nav_links, "secondary nav group missing"
    inner = nav_links.group(1)
    assert re.findall(r'href="([^"]+)"', inner) == [
        "#input-section",
        "real-photo-labeled-ai-instagram",
        "shopify-product-photos-ai-label",
        "batch",
        "lab",
        "https://github.com/bens777/MarkMyAss",
    ]
    assert '<a href="batch" class="batch-only hidden"' in inner  # shown by app.js only when payments are on
    # Moved out of the menu: exactly one link each, in the footer.
    footer = html.split("<footer>", 1)[1]
    for href in ("skill", "benchmarks", "run-ai-locally"):
        assert f'href="{href}"' not in inner and footer.count(f'href="{href}"') == 1
        assert client.get(f"/{href}").status_code == 200
    # CTA and theme toggle live OUTSIDE the collapsible group.
    assert "pixacash.com" not in inner
    assert "theme-toggle" not in inner
    assert "nav-burger" not in inner


def test_menu_labels_and_targets_follow_the_language(client):
    html = client.get("/").text
    fr = dict(re.findall(r'"([\w.]+)": "(.*)",', (STATIC / "i18n-fr.js").read_text(encoding="utf-8")))
    assert ">Instagram photos</span></a>" in html and ">Shopify photos</span></a>" in html
    assert fr["nav.instagram"] == "Photos Instagram" and fr["nav.shopify"] == "Photos Shopify"
    for topic in ("instagram", "shopify"):
        link = re.search(rf'<a href="[^"]+" data-i18n-attr="href:footer.link.{topic}.href">(.*?)</a>', html.split('id="nav-links"')[1]).group(1)
        # The icon sits outside the translated span, so French keeps it.
        icon, label = link.split("</svg>")
        assert icon.startswith('<svg class="nav-icon" aria-hidden="true"') and 'stroke="currentColor"' in icon
        assert label.startswith(f'<span data-i18n="nav.{topic}">') and "data-i18n" not in icon
        assert client.get("/" + fr[f"footer.link.{topic}.href"]).status_code == 200


def test_our_test_line_points_to_the_section_in_each_language(client):
    html = client.get("/").text
    fr = (STATIC / "i18n-fr.js").read_text(encoding="utf-8")
    card = html.split('id="input-section"')[1].split("</section>")[0]
    en_href = re.search(r'data-i18n="tool.ourtest">[^<]*<a href="([^"]+)">See our test\.</a>', card).group(1)
    fr_href = re.search(r"\"tool.ourtest\": \"[^<]*<a href='([^']+)'>Voyez notre test\.</a>", fr).group(1)
    # Below the main button, so that the button does not move down.
    assert card.index('id="btn-inspect"') < card.index("tool.ourtest")
    for href, lang in ((en_href, "en"), (fr_href, "fr")):
        path, anchor = href.split("#")
        page = client.get("/" + path).text
        assert f'<html lang="{lang}">' in page and f'<h2 id="{anchor}">' in page


def test_config_gives_the_menu_its_number_and_price():
    cfg = TestClient(create_app(_config(batch_price_cents=349, batch_max_files=7))).get("/api/config").json()
    assert (cfg["batch_max_files"], cfg["batch_price_cents"], cfg["batch_enabled"]) == (7, 349, False)


def test_burger_button_aria_wiring(client):
    html = client.get("/").text
    assert 'id="nav-burger"' in html
    assert 'aria-expanded="false"' in html
    assert 'aria-controls="nav-links"' in html
    assert 'aria-label="Open navigation"' in html
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    assert '"Close navigation"' in js and '"Open navigation"' in js


def test_pixacash_cta_url_and_label(client):
    html = client.get("/").text
    assert 'class="nav-cta" href="https://pixacash.com"' in html
    # Short visible label on narrow screens, full accessible name always.
    m = re.search(r'<a class="nav-cta"[^>]*aria-label="([^"]*)"', html)
    assert m and m.group(1) == "Try PixaCash"
    assert "nav-cta-short" in html and "PixaCash →" in html and ">Try PixaCash<" in html
